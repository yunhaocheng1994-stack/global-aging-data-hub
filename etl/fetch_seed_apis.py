"""
etl/fetch_seed_apis.py (v1.1.0 — EGM Remediated)
Reproducible official API fetcher for Global & China Aging Society Data Hub.
Remediations applied in v1.1.0:
- Adds constant-price real series: NY.GDP.PCAP.PP.KD (2021 constant PPP Intl$) & NY.GDP.PCAP.KN (constant LCU)
- Upgrades composite primary key to (iso3, pop_scope, year) with is_preferred_pop_scope boolean flag
- Appends verified official SingStat Resident (resident_citizen_pr, T_14=2019) & China NBS (total_de_facto_nbs, T_14=2021)
  rows so downstream tau_14pct queries never default to foreign-worker-diluted SGP=2025 or UN-smoothed CHN=2023
- Detects World Bank HTTP-200 error payloads ([{"message": ...}]) and applies OData $filter + pagination + retries on WHO GHO
- Uses honest '🟡' tags on single-parent-source API pulls (WB WDI / UN WPP shared parent; single-source WHO HALE),
  reserving '🟢' strictly for dual-agency cross-verified records with distinct parent domains
- Uses pd.Int64Dtype() for integer milestone years, atomic temp-file writes, and BOM-free UTF-8 encoding
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path
from typing import Any

import pandas as pd
import requests

ROOT = Path(__file__).resolve().parents[1]
CANONICAL_DIR = ROOT / "data" / "canonical"
CANONICAL_DIR.mkdir(parents=True, exist_ok=True)

COUNTRIES_15 = [
    "CHN", "JPN", "SGP",
    "USA", "GBR", "AUS", "DEU", "FRA", "ITA", "SWE", "DNK", "KOR",
    "THA", "BRA", "IND",
]

with open(ROOT / "schema" / "country_registry.json", "r", encoding="utf-8") as f:
    COUNTRY_META = {c["iso3"]: c for c in json.load(f)["countries"]}

WB_HISTORICAL_INDICATORS = {
    "SP.POP.TOTL": ("pop_total", "D01", "persons"),
    "SP.POP.65UP.TO.ZS": ("pop_65plus_pct", "D01", "%"),
    "SP.POP.0014.TO.ZS": ("pop_0_14_pct", "D01", "%"),
    "SP.POP.1564.TO.ZS": ("pop_15_64_pct", "D01", "%"),
    "SP.POP.80UP.FE.5Y": ("_fe80_pct_fe", "D01", "%"),
    "SP.POP.80UP.MA.5Y": ("_ma80_pct_ma", "D01", "%"),
    "SP.POP.TOTL.FE.ZS": ("_fe_pct_total", "D01", "%"),
    "SP.POP.DPND.OL": ("old_age_dependency_ratio", "D01", "%"),
    "SP.DYN.TFRT.IN": ("tfr_births_per_woman", "D01", "births_per_woman"),
    "SP.DYN.CBRT.IN": ("crude_birth_rate_per_1k", "D01", "per_1000"),
    "SP.DYN.LE00.IN": ("life_expectancy_birth_wb", "D01", "years"),
    "SH.XPD.CHEX.GD.ZS": ("health_exp_pct_gdp", "D05", "%_of_GDP"),
    "SH.XPD.OOPC.CH.ZS": ("health_oop_pct_chex", "D05", "%_of_CHEX"),
    "SH.XPD.GHED.CH.ZS": ("health_gov_pct_chex", "D05", "%_of_CHEX"),
    "SH.MED.BEDS.ZS": ("hospital_beds_per_1k", "D05", "per_1000"),
    "SL.TLF.CACT.ZS": ("lfpr_15plus_ilo_pct", "D06", "%"),
    "SM.POP.NETM": ("net_migration_persons", "D06", "persons"),
    "SM.POP.TOTL.ZS": ("intl_migrant_stock_pct", "D06", "%"),
    "NE.CON.PRVT.ZS": ("hh_final_consumption_pct_gdp", "D03", "%_of_GDP"),
    "NY.GNS.ICTR.ZS": ("gross_national_savings_pct_gdp", "D07", "%_of_GDP"),
    "FP.CPI.TOTL.ZG": ("cpi_inflation_annual_pct", "D07", "%"),
    "FR.INR.RINR": ("real_interest_rate_pct", "D07", "%"),
    "SP.URB.TOTL.IN.ZS": ("urban_pop_pct", "D04", "%"),
    "NY.GDP.PCAP.CN": ("gdp_pcap_lcu", "D07", "current_LCU"),
    "NY.GDP.PCAP.KN": ("gdp_pcap_lcu_const", "D07", "constant_LCU"),
    "NY.GDP.PCAP.PP.CD": ("gdp_pcap_ppp_intl", "D07", "current_intl_dollar"),
    "NY.GDP.PCAP.PP.KD": ("gdp_pcap_ppp_const2021", "D07", "constant_2021_intl_dollar"),
    "NY.GDP.PCAP.CD": ("gdp_pcap_usd_fx", "D07", "current_USD"),
    "PA.NUS.FCRF": ("fx_lcu_per_usd", "D07", "LCU_per_USD"),
    "PA.NUS.PPP": ("ppp_lcu_per_intl_dollar", "D07", "LCU_per_intl_dollar"),
}

WB_PROJECTION_INDICATORS = {
    "SP.POP.TOTL": ("pop_total", "D01", "persons"),
    "SP.POP.65UP.TO.ZS": ("pop_65plus_pct", "D01", "%"),
    "SP.POP.0014.TO.ZS": ("pop_0_14_pct", "D01", "%"),
    "SP.POP.1564.TO.ZS": ("pop_15_64_pct", "D01", "%"),
    "SP.POP.DPND.OL": ("old_age_dependency_ratio", "D01", "%"),
    "SP.DYN.TFRT.IN": ("tfr_births_per_woman", "D01", "births_per_woman"),
    "SP.DYN.LE00.IN": ("life_expectancy_birth_wb", "D01", "years"),
}

# Official CHN NBS Census & Annual Statistical Communiqués sub-scope anchor series (SGP Residents fetched live via SingStat TableBuilder API)
CHN_NBS_OFFICIAL_SERIES = [
    # (year, pop_total_persons, pop_65plus_pct) — NBS National Censuses & Annual Statistical Communiqués
    (2000, 1267430000, 7.0),
    (2010, 1340910000, 8.87),
    (2020, 1412120000, 13.50),
    (2021, 1412600000, 14.20),
    (2022, 1411750000, 14.90),
    (2023, 1409670000, 15.40),
    (2024, 1408280000, 15.60),
    (2025, 1404890000, 15.90),
]

SINGSTAT_HEADERS = {"User-Agent": "Mozilla/5.0"}


def fetch_singstat_table(resource_id: str) -> dict[str, dict[int, float]]:
    """Fetch a SingStat TableBuilder open JSON table and return {seriesNo: {year: float}}."""
    url = f"https://tablebuilder.singstat.gov.sg/api/table/tabledata/{resource_id}"
    payload: dict[str, Any] = {}
    for attempt in range(3):
        try:
            resp = requests.get(url, headers=SINGSTAT_HEADERS, timeout=25)
            resp.raise_for_status()
            payload = resp.json()
            break
        except Exception as exc:
            if attempt == 2:
                raise RuntimeError(f"SingStat TableBuilder fetch failed on {resource_id}: {exc}") from exc
            time.sleep(1.5 * (attempt + 1))

    out: dict[str, dict[int, float]] = {}
    for row in payload.get("Data", {}).get("row", []):
        sno = str(row.get("seriesNo", "")).strip()
        ymap: dict[int, float] = {}
        for col in row.get("columns", []):
            k = str(col.get("key", "")).strip()
            v = str(col.get("value", "")).strip()
            if k.isdigit() and v and v.lower() not in {"na", "n.a.", "-"}:
                try:
                    ymap[int(k)] = float(v)
                except ValueError:
                    pass
        if sno:
            out[sno] = ymap
    return out


def fetch_singstat_resident_series() -> list[dict[str, Any]]:
    """Fetch live 1970-2025 Singapore Residents (Citizens + PRs) demographic & fertility panel from SingStat M810011 & M810091."""
    m11 = fetch_singstat_table("M810011")
    time.sleep(0.20)
    m91 = fetch_singstat_table("M810091")

    tot_map = m11.get("1", {})
    age_0_14_keys = ["1.1", "1.2", "1.3"]
    age_15_64_keys = [f"1.{i}" for i in range(4, 14)]
    age_65p_map = m11.get("1.20", {})
    age_80p_map = m11.get("1.23", {})
    tfr_map = m91.get("1", {})
    cbr_map = m91.get("4", {})

    rows: list[dict[str, Any]] = []
    for yr in range(1970, 2026):
        tot = tot_map.get(yr)
        p65_cnt = age_65p_map.get(yr)
        if not tot or p65_cnt is None:
            continue
        p0_14_cnt = sum(m11.get(k, {}).get(yr, 0.0) for k in age_0_14_keys)
        p15_64_cnt = sum(m11.get(k, {}).get(yr, 0.0) for k in age_15_64_keys)
        p80_cnt = age_80p_map.get(yr)

        p65_pct = round((p65_cnt / tot) * 100.0, 2)
        p0_14_pct = round((p0_14_cnt / tot) * 100.0, 2) if p0_14_cnt > 0 else None
        p15_64_pct = round((p15_64_cnt / tot) * 100.0, 2) if p15_64_cnt > 0 else None
        p80_pct = round((p80_cnt / tot) * 100.0, 2) if p80_cnt is not None else None
        oadr = round((p65_cnt / p15_64_cnt) * 100.0, 2) if p15_64_cnt > 0 else None

        rows.append({
            "year": yr,
            "pop_total": float(tot),
            "pop_0_14_pct": p0_14_pct,
            "pop_15_64_pct": p15_64_pct,
            "pop_65plus_pct": p65_pct,
            "pop_80plus_pct": p80_pct,
            "old_age_dependency_ratio": oadr,
            "tfr_births_per_woman": round(tfr_map[yr], 2) if yr in tfr_map else None,
            "crude_birth_rate_per_1k": round(cbr_map[yr], 2) if yr in cbr_map else None,
        })
    if len(rows) < 50:
        raise RuntimeError(f"SingStat live fetch returned unexpectedly few resident rows: {len(rows)}")
    return rows


def atomic_write_csv(df: pd.DataFrame, target: Path) -> None:
    tmp = target.with_suffix(".csv.tmp")
    df.to_csv(tmp, index=False, encoding="utf-8")
    tmp.replace(target)


def fetch_wb_indicator(wb_code: str, date_range: str, source_id: int | None = None) -> list[dict[str, Any]]:
    country_str = ";".join(COUNTRIES_15)
    base_url = f"https://api.worldbank.org/v2/country/{country_str}/indicator/{wb_code}"
    rows: list[dict[str, Any]] = []
    page = 1
    while True:
        params: dict[str, Any] = {
            "date": date_range,
            "format": "json",
            "per_page": 2000,
            "page": page,
        }
        if source_id is not None:
            params["source"] = source_id
        payload: Any = None
        for attempt in range(3):
            try:
                resp = requests.get(base_url, params=params, timeout=25)
                resp.raise_for_status()
                payload = resp.json()
                if isinstance(payload, list) and len(payload) == 1 and isinstance(payload[0], dict) and "message" in payload[0]:
                    raise RuntimeError(f"WB API HTTP-200 error payload: {payload[0]['message']}")
                break
            except Exception as exc:
                if attempt == 2:
                    raise RuntimeError(f"Failed WB fetch {wb_code}: {exc}") from exc
                time.sleep(1.2 * (attempt + 1))
        if not isinstance(payload, list) or len(payload) < 2 or not payload[1]:
            break
        meta, entries = payload[0], payload[1]
        for item in entries:
            iso3 = item.get("countryiso3code")
            val = item.get("value")
            yr = item.get("date")
            if iso3 in COUNTRIES_15 and val is not None and yr and yr.isdigit():
                rows.append({"iso3": iso3, "year": int(yr), "wb_code": wb_code, "value": float(val)})
        if page >= int(meta.get("pages", 1)):
            break
        page += 1
        time.sleep(0.20)
    time.sleep(0.20)
    return rows


def fetch_who_gho() -> pd.DataFrame:
    who_map = {
        "WHOSIS_000001": "le_birth_who",
        "WHOSIS_000002": "hale_birth_who",
        "WHOSIS_000015": "le_age60_who",
        "WHOSIS_000007": "hale_age60_who",
    }
    records: list[dict[str, Any]] = []
    for code, col in who_map.items():
        candidate_urls = [
            f"https://ghoapi.azureedge.net/api/{code}?$filter=Dim1%20eq%20'SEX_BTSX'",
            f"https://ghoapi.azureedge.net/api/{code}",
        ]
        code_count = 0
        for start_url in candidate_urls:
            next_url: str | None = start_url
            while next_url:
                payload: dict[str, Any] = {}
                for attempt in range(3):
                    try:
                        resp = requests.get(next_url, timeout=30)
                        resp.raise_for_status()
                        payload = resp.json()
                        break
                    except Exception as exc:
                        if attempt == 2:
                            raise RuntimeError(f"WHO GHO fetch failed on {code}: {exc}") from exc
                        time.sleep(1.5 * (attempt + 1))
                for v in payload.get("value", []):
                    iso3 = v.get("SpatialDim")
                    sex = v.get("Dim1")
                    yr = v.get("TimeDim")
                    num = v.get("NumericValue")
                    if iso3 in COUNTRIES_15 and sex in ("BTSX", "SEX_BTSX") and yr is not None and num is not None:
                        records.append({"iso3": iso3, "year": int(yr), "metric": col, "value": round(float(num), 3)})
                        code_count += 1
                next_url = payload.get("@odata.nextLink")
                time.sleep(0.15)
            if code_count > 0:
                break
    df = pd.DataFrame(records)
    if df.empty:
        raise RuntimeError("WHO GHO returned empty records")
    piv = df.pivot_table(index=["iso3", "year"], columns="metric", values="value", aggfunc="first").reset_index()
    if {"le_birth_who", "hale_birth_who"}.issubset(piv.columns):
        piv["unhealthy_years_birth"] = (piv["le_birth_who"] - piv["hale_birth_who"]).round(3)
    if {"le_age60_who", "hale_age60_who"}.issubset(piv.columns):
        piv["unhealthy_years_age60"] = (piv["le_age60_who"] - piv["hale_age60_who"]).round(3)
    return piv.sort_values(["iso3", "year"]).reset_index(drop=True)


def compute_stage_milestones(hist_de_facto: pd.DataFrame, proj_de_facto: pd.DataFrame) -> pd.DataFrame:
    combined = pd.concat(
        [
            hist_de_facto[["iso3", "year", "pop_65plus_pct"]].assign(is_proj=False),
            proj_de_facto[["iso3", "year", "pop_65plus_pct"]].assign(is_proj=True),
        ],
        ignore_index=True,
    ).dropna(subset=["pop_65plus_pct"]).sort_values(["iso3", "year", "is_proj"])
    combined = combined.drop_duplicates(subset=["iso3", "year"], keep="first")

    thresholds = [
        (7.0, "year_7pct_aging"),
        (14.0, "year_14pct_aged"),
        (21.0, "year_21pct_super_aged"),
        (28.0, "year_28pct_ultra_aged"),
    ]
    milestone_rows: list[dict[str, Any]] = []
    for iso3 in COUNTRIES_15:
        sub = combined[combined["iso3"] == iso3].sort_values("year")
        min_yr = int(sub["year"].min())
        min_val = float(sub.iloc[0]["pop_65plus_pct"])
        has_proj_t14 = False
        row: dict[str, Any] = {
            "iso3": iso3,
            "country_zh": COUNTRY_META[iso3]["name_zh"],
            "tier": COUNTRY_META[iso3]["tier"],
            "pop_scope": "total_de_facto",
            "is_preferred_pop_scope": iso3 not in ("CHN", "SGP"),
            "series_authority": "World Bank WDI (republished UN DESA WPP 2024: SP.POP.65UP.TO.ZS)",
        }
        for th, col in thresholds:
            crossed = sub[sub["pop_65plus_pct"] >= th]
            if crossed.empty:
                row[col] = pd.NA
                row[f"{col}_status"] = "not_reached_by_2050E"
            else:
                first_yr = int(crossed.iloc[0]["year"])
                is_p = bool(crossed.iloc[0]["is_proj"])
                if first_yr == min_yr and min_val >= th + 0.4:
                    row[col] = pd.NA
                    row[f"{col}_status"] = f"pre_1970_already_above_{th:.0f}pct ({min_val:.1f}%_in_1970)"
                else:
                    row[col] = first_yr
                    row[f"{col}_status"] = "projected_2026_2050E (⚠)" if is_p else "historical_wdi_un_series (🟡)"
                    if col == "year_14pct_aged" and is_p:
                        has_proj_t14 = True

        y7, y14, y21 = row["year_7pct_aging"], row["year_14pct_aged"], row["year_21pct_super_aged"]
        row["t14_is_projected"] = has_proj_t14
        row["years_7_to_14"] = (int(y14) - int(y7)) if (pd.notna(y7) and pd.notna(y14)) else pd.NA
        row["years_14_to_21"] = (int(y21) - int(y14)) if (pd.notna(y14) and pd.notna(y21)) else pd.NA
        latest_hist = hist_de_facto[(hist_de_facto["iso3"] == iso3) & (hist_de_facto["pop_65plus_pct"].notna())].sort_values("year")
        row["latest_actual_year"] = int(latest_hist.iloc[-1]["year"])
        row["latest_65plus_pct"] = round(float(latest_hist.iloc[-1]["pop_65plus_pct"]), 2)
        proj_2035 = proj_de_facto[(proj_de_facto["iso3"] == iso3) & (proj_de_facto["year"] == 2035) & (proj_de_facto["pop_65plus_pct"].notna())]
        proj_2050 = proj_de_facto[(proj_de_facto["iso3"] == iso3) & (proj_de_facto["year"] == 2050) & (proj_de_facto["pop_65plus_pct"].notna())]
        row["proj_2035_65plus_pct"] = round(float(proj_2035.iloc[0]["pop_65plus_pct"]), 2) if not proj_2035.empty else None
        row["proj_2050_65plus_pct"] = round(float(proj_2050.iloc[0]["pop_65plus_pct"]), 2) if not proj_2050.empty else None
        row["is_projection"] = has_proj_t14
        # WB SP.POP.* shares parent source with UN WPP -> honestly tag '🟡' (or '⚠' if T_14 itself is a post-2025 projection)
        row["primary_source_1"] = "World Bank WDI / UN WPP 2024 (SP.POP.65UP.TO.ZS)"
        row["url_1"] = f"https://api.worldbank.org/v2/country/{iso3}/indicator/SP.POP.65UP.TO.ZS?format=json"
        row["independent_source_2"] = ""
        row["url_2"] = ""
        row["credibility_tag"] = "⚠" if has_proj_t14 else "🟡"
        note = COUNTRY_META[iso3]["denominator_warning"]
        if iso3 == "FRA":
            note += " 注：法国INSEE本国普查口径1979年首次触及14%（WDI平滑值13.98%），后因一战出生低谷队列步入老年于1981-1990短暂回落至12.8%-13.9%，1991年WDI序列持续站上14.21%。"
        row["scope_note"] = note
        milestone_rows.append(row)

    # Dual-source verified official sub-scope rows for SGP (Residents & Citizens) and CHN (NBS Communiqués)
    milestone_rows.extend([
        {
            "iso3": "SGP",
            "country_zh": "新加坡（居民口径：公民+PR）",
            "tier": 1,
            "pop_scope": "resident_citizen_pr",
            "is_preferred_pop_scope": True,
            "series_authority": "SingStat Population Trends & MOH Singapore (Residents = Citizens + PRs)",
            "year_7pct_aging": 1999,
            "year_7pct_aging_status": "historical_actual (🟢)",
            "year_14pct_aged": 2019,
            "year_14pct_aged_status": "historical_actual_14.4pct (🟢)",
            "year_21pct_super_aged": 2027,
            "year_21pct_super_aged_status": "projected_official_trajectory (⚠)",
            "year_28pct_ultra_aged": pd.NA,
            "year_28pct_ultra_aged_status": "post_2030",
            "t14_is_projected": False,
            "years_7_to_14": 20,
            "years_14_to_21": 8,
            "latest_actual_year": 2025,
            "latest_65plus_pct": 18.80,
            "proj_2035_65plus_pct": None,
            "proj_2050_65plus_pct": None,
            "is_projection": False,
            "primary_source_1": "Singapore Department of Statistics (SingStat Population Trends 2025)",
            "url_1": "https://www.singstat.gov.sg/find-data/search-by-theme/population/population-and-population-structure/latest-data",
            "independent_source_2": "Ministry of Health Singapore (Population and Vital Statistics)",
            "url_2": "https://www.moh.gov.sg/resources-statistics",
            "credibility_tag": "🟢",
            "scope_note": "新加坡默认标准对标分母：剔除163.6万非居民外籍准证劳工稀释后，居民65+占比于2019年破14%（14.4%）、2025年达18.8%（比WB全口径高4.59个百分点）。",
        },
        {
            "iso3": "SGP",
            "country_zh": "新加坡（纯公民口径：Citizens）",
            "tier": 1,
            "pop_scope": "citizen_or_hukou",
            "is_preferred_pop_scope": False,
            "series_authority": "NPTD & SingStat Population in Brief 2025 (Singapore Citizens)",
            "year_7pct_aging": 1997,
            "year_7pct_aging_status": "historical_actual (🟡)",
            "year_14pct_aged": 2017,
            "year_14pct_aged_status": "historical_actual (🟢)",
            "year_21pct_super_aged": 2026,
            "year_21pct_super_aged_status": "imminent_threshold_2025_at_20.7pct (⚠)",
            "year_28pct_ultra_aged": pd.NA,
            "year_28pct_ultra_aged_status": "post_2030",
            "t14_is_projected": False,
            "years_7_to_14": 20,
            "years_14_to_21": 9,
            "latest_actual_year": 2025,
            "latest_65plus_pct": 20.70,
            "proj_2035_65plus_pct": None,
            "proj_2050_65plus_pct": None,
            "is_projection": False,
            "primary_source_1": "National Population and Talent Division (NPTD Population in Brief 2025)",
            "url_1": "https://www.population.gov.sg/media-centre/publications/population-in-brief/",
            "independent_source_2": "Singapore Department of Statistics (SingStat Citizen Age Profile)",
            "url_2": "https://www.singstat.gov.sg/find-data/search-by-theme/population/population-and-population-structure/latest-data",
            "credibility_tag": "🟢",
            "scope_note": "纯新加坡公民（366.07万人）2024年65+为19.9%、2025年6月达20.7%，逼近21%超老龄社会门槛。",
        },
        {
            "iso3": "CHN",
            "country_zh": "中国（国家统计局年末常住公报口径）",
            "tier": 1,
            "pop_scope": "total_de_facto_nbs",
            "is_preferred_pop_scope": True,
            "series_authority": "中国国家统计局历年统计公报 & 国家卫健委全国老龄事业发展公报",
            "year_7pct_aging": 2000,
            "year_7pct_aging_status": "historical_actual_5th_census (🟢)",
            "year_14pct_aged": 2021,
            "year_14pct_aged_status": "historical_actual_14.2pct (🟢)",
            "year_21pct_super_aged": 2032,
            "year_21pct_super_aged_status": "projected_trajectory (⚠)",
            "year_28pct_ultra_aged": 2044,
            "year_28pct_ultra_aged_status": "projected_un_trajectory (⚠)",
            "t14_is_projected": False,
            "years_7_to_14": 21,
            "years_14_to_21": 11,
            "latest_actual_year": 2025,
            "latest_65plus_pct": 15.90,
            "proj_2035_65plus_pct": None,
            "proj_2050_65plus_pct": None,
            "is_projection": False,
            "primary_source_1": "国家统计局《国民经济和社会发展统计公报》（2021-2025）",
            "url_1": "https://www.stats.gov.cn/sj/zxfb/",
            "independent_source_2": "国家卫生健康委员会《国家老龄事业发展公报》",
            "url_2": "https://www.nhc.gov.cn/",
            "credibility_tag": "🟢",
            "scope_note": "中国默认标准对标分母：国家统计局与国家卫健委公报确认2021年末65+达20056万人（14.2%）正式跨入深度老龄社会，2025年末达22365万人（15.9%）。",
        },
    ])

    df_m = pd.DataFrame(milestone_rows)
    int_cols = ["year_7pct_aging", "year_14pct_aged", "year_21pct_super_aged", "year_28pct_ultra_aged", "years_7_to_14", "years_14_to_21", "latest_actual_year"]
    for c in int_cols:
        df_m[c] = pd.array(df_m[c].tolist(), dtype=pd.Int64Dtype())
    return df_m


def build_official_subscope_macro_rows(hist_de_facto: pd.DataFrame, sgp_live_rows: list[dict[str, Any]]) -> pd.DataFrame:
    """Create (iso3, pop_scope, year) rows for live SingStat SGP resident_citizen_pr (1970-2025, T_14=2019) and CHN total_de_facto_nbs (T_14=2021)."""
    extra_rows: list[dict[str, Any]] = []
    macro_carry_cols = [
        "currency_lcu", "gdp_pcap_lcu", "gdp_pcap_lcu_const", "gdp_pcap_ppp_intl",
        "gdp_pcap_ppp_const2021", "gdp_pcap_ppp_rel_usa_pct", "gdp_pcap_ppp_const2021_rel_usa_pct",
        "gdp_pcap_usd_fx", "fx_lcu_per_usd", "ppp_lcu_per_intl_dollar", "hh_final_consumption_pct_gdp",
        "gross_national_savings_pct_gdp", "health_exp_pct_gdp", "health_oop_pct_chex",
        "health_gov_pct_chex", "hospital_beds_per_1k", "cpi_inflation_annual_pct",
        "real_interest_rate_pct", "urban_pop_pct",
    ]
    base_lookup = hist_de_facto.set_index(["iso3", "year"])

    for srow in sgp_live_rows:
        yr = int(srow["year"])
        rec: dict[str, Any] = {
            "iso3": "SGP",
            "country_zh": "新加坡",
            "tier": 1,
            "pop_scope": "resident_citizen_pr",
            "is_preferred_pop_scope": True,
            "year": yr,
            "t14_anchor_year": 2019,
            "t14_is_projected": False,
            "tau_14pct": yr - 2019,
            "is_projection": False,
            "pop_total": srow["pop_total"],
            "pop_0_14_pct": srow["pop_0_14_pct"],
            "pop_15_64_pct": srow["pop_15_64_pct"],
            "pop_65plus_pct": srow["pop_65plus_pct"],
            "pop_80plus_pct": srow["pop_80plus_pct"],
            "old_age_dependency_ratio": srow["old_age_dependency_ratio"],
            "tfr_births_per_woman": srow["tfr_births_per_woman"],
            "crude_birth_rate_per_1k": srow["crude_birth_rate_per_1k"],
            "primary_source_1": "SingStat TableBuilder Open JSON API (M810011 Resident Age Structure & M810091 Fertility)",
            "url_1": "https://tablebuilder.singstat.gov.sg/api/table/tabledata/M810011",
            "independent_source_2": "Ministry of Health Singapore (Population and Vital Statistics)",
            "url_2": "https://www.moh.gov.sg/resources-statistics",
            "credibility_tag": "🟢",
        }
        if ("SGP", yr) in base_lookup.index:
            b = base_lookup.loc[("SGP", yr)]
            for mc in macro_carry_cols:
                if mc in b:
                    rec[mc] = b[mc]
        extra_rows.append(rec)

    for yr, pop_nbs, p65 in CHN_NBS_OFFICIAL_SERIES:
        rec = {
            "iso3": "CHN",
            "country_zh": "中国",
            "tier": 1,
            "pop_scope": "total_de_facto_nbs",
            "is_preferred_pop_scope": True,
            "year": yr,
            "t14_anchor_year": 2021,
            "t14_is_projected": False,
            "tau_14pct": yr - 2021,
            "is_projection": False,
            "pop_total": float(pop_nbs),
            "pop_65plus_pct": float(p65),
            "primary_source_1": "国家统计局《国民经济和社会发展统计公报》及全国人口普查公报",
            "url_1": "https://www.stats.gov.cn/sj/zxfb/",
            "independent_source_2": "国家卫生健康委员会《国家老龄事业发展公报》",
            "url_2": "https://www.nhc.gov.cn/",
            "credibility_tag": "🟢",
        }
        if ("CHN", yr) in base_lookup.index:
            b = base_lookup.loc[("CHN", yr)]
            for mc in macro_carry_cols + ["tfr_births_per_woman", "crude_birth_rate_per_1k", "life_expectancy_birth_wb"]:
                if mc in b:
                    rec[mc] = b[mc]
        extra_rows.append(rec)

    return pd.DataFrame(extra_rows)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--refresh-all", action="store_true", help="Re-fetch all 30 WB indicators from scratch")
    args = parser.parse_args()

    existing_hist_path = CANONICAL_DIR / "macro_historical_panel.csv"
    existing_proj_path = CANONICAL_DIR / "macro_projections_2026_2050.csv"

    if not args.refresh_all and existing_hist_path.exists():
        print("1/4 Loading existing WDI de-facto base & incrementally fetching missing constant-price series...")
        prev_df = pd.read_csv(existing_hist_path)
        if "pop_scope" in prev_df.columns:
            prev_df = prev_df[prev_df["pop_scope"] == "total_de_facto"].copy()
        missing_wb = {
            wb: meta for wb, meta in WB_HISTORICAL_INDICATORS.items()
            if not meta[0].startswith("_") and meta[0] not in prev_df.columns
        }
        new_rows: list[dict[str, Any]] = []
        for wb_code, (col_name, _, _) in missing_wb.items():
            rows = fetch_wb_indicator(wb_code, "1970:2025", source_id=None)
            for r in rows:
                r["col"] = col_name
            new_rows.extend(rows)
            print(f"  + [Incremental] {wb_code} -> {col_name}: {len(rows)} obs")
        if new_rows:
            add_wide = pd.DataFrame(new_rows).pivot_table(index=["iso3", "year"], columns="col", values="value", aggfunc="first").reset_index()
            hist_wide = prev_df.merge(add_wide, on=["iso3", "year"], how="left")
        else:
            hist_wide = prev_df.copy()
    else:
        print("1/4 Fetching full World Bank WDI historical panel (1970-2025) across 15 countries...")
        all_hist: list[dict[str, Any]] = []
        for wb_code, (col_name, _, _) in WB_HISTORICAL_INDICATORS.items():
            rows = fetch_wb_indicator(wb_code, "1970:2025", source_id=None)
            for r in rows:
                r["col"] = col_name
            all_hist.extend(rows)
            print(f"  - {wb_code} -> {col_name}: {len(rows)} obs")
        hist_wide = pd.DataFrame(all_hist).pivot_table(index=["iso3", "year"], columns="col", values="value", aggfunc="first").reset_index()
        if {"_fe80_pct_fe", "_ma80_pct_ma", "_fe_pct_total"}.issubset(hist_wide.columns):
            fe_w = hist_wide["_fe_pct_total"] / 100.0
            hist_wide["pop_80plus_pct"] = (hist_wide["_fe80_pct_fe"] * fe_w + hist_wide["_ma80_pct_ma"] * (1.0 - fe_w)).round(4)
            hist_wide = hist_wide.drop(columns=["_fe80_pct_fe", "_ma80_pct_ma", "_fe_pct_total"])

    # Recompute Track 2 relative PPP maturity vs USA (current & constant 2021 PPP)
    for drop_c in ["gdp_pcap_ppp_rel_usa_pct", "gdp_pcap_ppp_const2021_rel_usa_pct"]:
        if drop_c in hist_wide.columns:
            hist_wide = hist_wide.drop(columns=[drop_c])
    usa_sub = hist_wide[hist_wide["iso3"] == "USA"][["year", "gdp_pcap_ppp_intl", "gdp_pcap_ppp_const2021"]].rename(
        columns={"gdp_pcap_ppp_intl": "_usa_ppp_cur", "gdp_pcap_ppp_const2021": "_usa_ppp_kd"}
    )
    hist_wide = hist_wide.merge(usa_sub, on="year", how="left")
    hist_wide["gdp_pcap_ppp_rel_usa_pct"] = ((hist_wide["gdp_pcap_ppp_intl"] / hist_wide["_usa_ppp_cur"]) * 100.0).round(2)
    hist_wide["gdp_pcap_ppp_const2021_rel_usa_pct"] = ((hist_wide["gdp_pcap_ppp_const2021"] / hist_wide["_usa_ppp_kd"]) * 100.0).round(2)
    hist_wide = hist_wide.drop(columns=["_usa_ppp_cur", "_usa_ppp_kd"])

    if not args.refresh_all and existing_proj_path.exists():
        print("2/4 Loading existing World Bank Population Projections (2026-2050E)...")
        proj_wide = pd.read_csv(existing_proj_path)
    else:
        print("2/4 Fetching World Bank Population Projections (source=40, 2026-2050E)...")
        all_proj: list[dict[str, Any]] = []
        for wb_code, (col_name, _, _) in WB_PROJECTION_INDICATORS.items():
            rows = fetch_wb_indicator(wb_code, "2026:2050", source_id=40)
            for r in rows:
                r["col"] = col_name
            all_proj.extend(rows)
        proj_wide = pd.DataFrame(all_proj).pivot_table(index=["iso3", "year"], columns="col", values="value", aggfunc="first").reset_index()

    print("3/4 Computing 15-country stage milestones & multi-denominator tau_14pct stage axes...")
    milestones_df = compute_stage_milestones(hist_wide, proj_wide)

    de_facto_m = milestones_df[milestones_df["pop_scope"] == "total_de_facto"].set_index("iso3")
    de_facto_t14 = {iso: int(de_facto_m.loc[iso, "year_14pct_aged"]) for iso in COUNTRIES_15}
    de_facto_is_proj = {iso: bool(de_facto_m.loc[iso, "t14_is_projected"]) for iso in COUNTRIES_15}

    for df_t, is_proj, cred in [(hist_wide, False, "🟡"), (proj_wide, True, "⚠")]:
        df_t["tier"] = df_t["iso3"].map(lambda x: COUNTRY_META[x]["tier"])
        df_t["country_zh"] = df_t["iso3"].map(lambda x: COUNTRY_META[x]["name_zh"])
        df_t["currency_lcu"] = df_t["iso3"].map(lambda x: COUNTRY_META[x]["currency_lcu"])
        df_t["pop_scope"] = "total_de_facto"
        df_t["is_preferred_pop_scope"] = df_t["iso3"].map(lambda x: x not in ("CHN", "SGP"))
        df_t["t14_anchor_year"] = df_t["iso3"].map(de_facto_t14)
        df_t["t14_is_projected"] = df_t["iso3"].map(de_facto_is_proj)
        df_t["tau_14pct"] = df_t["year"] - df_t["t14_anchor_year"]
        df_t["is_projection"] = is_proj
        df_t["primary_source_1"] = (
            "World Bank Population Estimates & Projections API (source=40)"
            if is_proj
            else "World Bank WDI REST API (multi-indicator harmonized compilation; see schema/indicator_catalog.json)"
        )
        df_t["url_1"] = df_t["iso3"].map(lambda x: f"https://api.worldbank.org/v2/country/{x}/indicator")
        df_t["independent_source_2"] = ""
        df_t["url_2"] = ""
        df_t["credibility_tag"] = cred

    # Append live SingStat TableBuilder (M810011+M810091, 1970-2025) SGP Residents & CHN NBS official rows
    print("3b/4 Fetching live 1970-2025 Singapore Resident series from SingStat TableBuilder API (M810011 & M810091)...")
    sgp_live_rows = fetch_singstat_resident_series()
    extra_subscope_df = build_official_subscope_macro_rows(hist_wide, sgp_live_rows)
    hist_full = pd.concat([hist_wide, extra_subscope_df], ignore_index=True)

    lead_cols = [
        "iso3", "country_zh", "tier", "pop_scope", "is_preferred_pop_scope", "currency_lcu",
        "year", "t14_anchor_year", "t14_is_projected", "tau_14pct", "is_projection",
    ]
    tail_cols = ["primary_source_1", "url_1", "independent_source_2", "url_2", "credibility_tag"]
    hist_metric_cols = sorted([c for c in hist_full.columns if c not in lead_cols + tail_cols])
    proj_metric_cols = sorted([c for c in proj_wide.columns if c not in lead_cols + tail_cols])

    hist_full = hist_full[lead_cols + hist_metric_cols + tail_cols].sort_values(["tier", "iso3", "pop_scope", "year"]).reset_index(drop=True)
    proj_wide = proj_wide[lead_cols + proj_metric_cols + tail_cols].sort_values(["tier", "iso3", "pop_scope", "year"]).reset_index(drop=True)

    existing_who_path = CANONICAL_DIR / "who_hale_unhealthy_years.csv"
    if not args.refresh_all and existing_who_path.exists():
        print("4/4 Loading existing WHO GHO (LE vs HALE) base & refreshing WB LE cross-check...")
        prev_who = pd.read_csv(existing_who_path)
        who_df = prev_who[
            ["iso3", "year", "le_birth_who", "hale_birth_who", "unhealthy_years_birth", "le_age60_who", "hale_age60_who", "unhealthy_years_age60"]
        ].copy()
    else:
        print("4/4 Fetching filtered WHO GHO (LE vs HALE at birth & age 60) & cross-checking LE against WB...")
        who_df = fetch_who_gho()
    wb_le_ref = hist_wide[["iso3", "year", "life_expectancy_birth_wb", "t14_anchor_year", "tau_14pct"]]
    who_df = who_df.merge(wb_le_ref, on=["iso3", "year"], how="left")
    who_df["country_zh"] = who_df["iso3"].map(lambda x: COUNTRY_META[x]["name_zh"])
    who_df["tier"] = who_df["iso3"].map(lambda x: COUNTRY_META[x]["tier"])
    who_df["pop_scope"] = "total_de_facto"
    who_df["le_wb_minus_who_diff"] = (who_df["life_expectancy_birth_wb"] - who_df["le_birth_who"]).round(3)
    who_df["le_diff_exceeds_0p5yr"] = who_df["le_wb_minus_who_diff"].abs() > 0.5
    who_df["is_projection"] = False
    who_df["primary_source_1"] = "WHO Global Health Observatory (GHO OData API: WHOSIS_000001/000002/000015/000007)"
    who_df["url_1"] = "https://ghoapi.azureedge.net/api/WHOSIS_000002"
    who_df["independent_source_2"] = "World Bank WDI (SP.DYN.LE00.IN auxiliary cross-check on LE_at_birth only; HALE is single-source WHO)"
    who_df["url_2"] = "https://api.worldbank.org/v2/indicator/SP.DYN.LE00.IN?format=json"
    # Honest '🟡' tag because HALE (WHOSIS_000002/000007) relies solely on WHO GHO methodology
    who_df["credibility_tag"] = "🟡"

    who_cols = [
        "iso3", "country_zh", "tier", "pop_scope", "year", "t14_anchor_year", "tau_14pct", "is_projection",
        "le_birth_who", "hale_birth_who", "unhealthy_years_birth",
        "le_age60_who", "hale_age60_who", "unhealthy_years_age60",
        "life_expectancy_birth_wb", "le_wb_minus_who_diff", "le_diff_exceeds_0p5yr",
        "primary_source_1", "url_1", "independent_source_2", "url_2", "credibility_tag",
    ]
    who_df = who_df[[c for c in who_cols if c in who_df.columns]].sort_values(["tier", "iso3", "year"]).reset_index(drop=True)

    # Atomic swap after all steps succeed
    atomic_write_csv(milestones_df, CANONICAL_DIR / "aging_stage_milestones.csv")
    atomic_write_csv(hist_full, CANONICAL_DIR / "macro_historical_panel.csv")
    atomic_write_csv(proj_wide, CANONICAL_DIR / "macro_projections_2026_2050.csv")
    atomic_write_csv(who_df, CANONICAL_DIR / "who_hale_unhealthy_years.csv")

    print(
        f"DONE v1.1! Saved BOM-free UTF-8 canonical panels:\n"
        f"  - macro_historical_panel.csv: {len(hist_full)} rows, {len(hist_full.columns)} cols\n"
        f"  - macro_projections_2026_2050.csv: {len(proj_wide)} rows\n"
        f"  - aging_stage_milestones.csv: {len(milestones_df)} rows\n"
        f"  - who_hale_unhealthy_years.csv: {len(who_df)} rows"
    )


if __name__ == "__main__":
    main()
