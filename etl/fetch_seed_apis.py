"""
etl/fetch_seed_apis.py
Reproducible dual-source official API fetcher for Global & China Aging Society Data Hub (v1.0-seed).
Follows C's T01-T05 data cleaning & rate-limiting standards:
- Rate-limited requests (time.sleep(0.20))
- Strict separation between historical actuals (1970-2025, is_projection=False) and projections (2026-2050, is_projection=True)
- Explicit pop_scope tagging and 3-track GDP/FX/PPP anchor alignment
- Cross-verification between World Bank WDI (UN WPP / National Accounts) and WHO GHO OData API (LE & HALE at birth and age 60)
"""

from __future__ import annotations

import json
import math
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
    "SP.POP.TOTL": ("pop_total", "D01", "persons", "常住全口径总人口（De facto total population）"),
    "SP.POP.65UP.TO.ZS": ("pop_65plus_pct", "D01", "%", "65岁及以上人口占总人口比重"),
    "SP.POP.0014.TO.ZS": ("pop_0_14_pct", "D01", "%", "0-14岁少儿人口占总人口比重"),
    "SP.POP.1564.TO.ZS": ("pop_15_64_pct", "D01", "%", "15-64岁劳动年龄人口占总人口比重"),
    "SP.POP.80UP.FE.5Y": ("_fe80_pct_fe", "D01", "%", "80+女性占女性总人口比重（中间计算项）"),
    "SP.POP.80UP.MA.5Y": ("_ma80_pct_ma", "D01", "%", "80+男性占男性总人口比重（中间计算项）"),
    "SP.POP.TOTL.FE.ZS": ("_fe_pct_total", "D01", "%", "女性占总人口比重（中间计算项）"),
    "SP.POP.DPND.OL": ("old_age_dependency_ratio", "D01", "%", "老年抚养比（65+人口 / 15-64岁劳动年龄人口 × 100）"),
    "SP.DYN.TFRT.IN": ("tfr_births_per_woman", "D01", "births_per_woman", "总和生育率（Total Fertility Rate）"),
    "SP.DYN.CBRT.IN": ("crude_birth_rate_per_1k", "D01", "per_1000", "粗出生率（每千人活产数）"),
    "SP.DYN.LE00.IN": ("life_expectancy_birth_wb", "D01", "years", "出生时预期寿命（World Bank / UN WPP 序列）"),
    "SH.XPD.CHEX.GD.ZS": ("health_exp_pct_gdp", "D05", "%_of_GDP", "经常性医疗卫生总支出占GDP比重（SHA 2011）"),
    "SH.XPD.OOPC.CH.ZS": ("health_oop_pct_chex", "D05", "%_of_CHEX", "个人现金自付卫生支出占经常性卫生总费用比重（OOP %）"),
    "SH.XPD.GHED.CH.ZS": ("health_gov_pct_chex", "D05", "%_of_CHEX", "政府强制筹资卫生支出占经常性卫生总费用比重"),
    "SH.MED.BEDS.ZS": ("hospital_beds_per_1k", "D05", "per_1000", "每千人口医院床位数"),
    "SL.TLF.CACT.ZS": ("lfpr_15plus_ilo_pct", "D06", "%", "15岁及以上总劳动参与率（ILO 标准化模型估计）"),
    "SM.POP.NETM": ("net_migration_persons", "D06", "persons", "年度净移民人数（迁入减迁出）"),
    "SM.POP.TOTL.ZS": ("intl_migrant_stock_pct", "D06", "%", "国际移民存量占总人口比重"),
    "NE.CON.PRVT.ZS": ("hh_final_consumption_pct_gdp", "D03", "%_of_GDP", "住户及NPISHs最终消费支出占GDP比重"),
    "NY.GNS.ICTR.ZS": ("gross_national_savings_pct_gdp", "D07", "%_of_GDP", "国民总储蓄占GDP比重"),
    "FP.CPI.TOTL.ZG": ("cpi_inflation_annual_pct", "D07", "%", "消费者物价指数（CPI）年度通胀率"),
    "FR.INR.RINR": ("real_interest_rate_pct", "D07", "%", "实际利率（经GDP平减指数调整贷款利率）"),
    "SP.URB.TOTL.IN.ZS": ("urban_pop_pct", "D04", "%", "城镇常住人口占总人口比重"),
    "NY.GDP.PCAP.CN": ("gdp_pcap_lcu", "D07", "LCU", "人均GDP（当年价原始本币 LCU — Track 1）"),
    "NY.GDP.PCAP.PP.CD": ("gdp_pcap_ppp_intl", "D07", "current_intl_dollar", "人均GDP（当年价PPP国际元 — Track 3a）"),
    "NY.GDP.PCAP.CD": ("gdp_pcap_usd_fx", "D07", "current_USD", "人均GDP（当年价市场汇率美元 — Track 3b）"),
    "PA.NUS.FCRF": ("fx_lcu_per_usd", "D07", "LCU_per_USD", "官方年均汇率（1美元折合本币数）"),
    "PA.NUS.PPP": ("ppp_lcu_per_intl_dollar", "D07", "LCU_per_intl_dollar", "GDP购买力平价转换因子（1国际元折合本币数）"),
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
        for attempt in range(3):
            try:
                resp = requests.get(base_url, params=params, timeout=25)
                resp.raise_for_status()
                payload = resp.json()
                break
            except Exception as exc:
                if attempt == 2:
                    raise RuntimeError(f"Failed WB fetch {wb_code}: {exc}") from exc
                time.sleep(1.0)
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
        time.sleep(0.18)
    time.sleep(0.18)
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
        url = f"https://ghoapi.azureedge.net/api/{code}"
        resp = requests.get(url, timeout=30)
        resp.raise_for_status()
        vals = resp.json().get("value", [])
        for v in vals:
            iso3 = v.get("SpatialDim")
            sex = v.get("Dim1")
            yr = v.get("TimeDim")
            num = v.get("NumericValue")
            if iso3 in COUNTRIES_15 and sex in ("BTSX", "SEX_BTSX") and yr is not None and num is not None:
                records.append({"iso3": iso3, "year": int(yr), "metric": col, "value": round(float(num), 3)})
        time.sleep(0.20)
    df = pd.DataFrame(records)
    if df.empty:
        raise RuntimeError("WHO GHO returned empty records")
    piv = df.pivot_table(index=["iso3", "year"], columns="metric", values="value", aggfunc="first").reset_index()
    if "le_birth_who" in piv.columns and "hale_birth_who" in piv.columns:
        piv["unhealthy_years_birth"] = (piv["le_birth_who"] - piv["hale_birth_who"]).round(3)
    if "le_age60_who" in piv.columns and "hale_age60_who" in piv.columns:
        piv["unhealthy_years_age60"] = (piv["le_age60_who"] - piv["hale_age60_who"]).round(3)
    return piv.sort_values(["iso3", "year"]).reset_index(drop=True)


def compute_stage_milestones(hist_wide: pd.DataFrame, proj_wide: pd.DataFrame) -> pd.DataFrame:
    combined = pd.concat(
        [
            hist_wide[["iso3", "year", "pop_65plus_pct"]].assign(is_proj=False),
            proj_wide[["iso3", "year", "pop_65plus_pct"]].assign(is_proj=True),
        ],
        ignore_index=True,
    ).dropna(subset=["pop_65plus_pct"]).sort_values(["iso3", "year", "is_proj"])
    combined = combined.drop_duplicates(subset=["iso3", "year"], keep="first")

    thresholds = [(7.0, "year_7pct_aging"), (14.0, "year_14pct_aged"), (21.0, "year_21pct_super_aged"), (28.0, "year_28pct_ultra_aged")]
    milestone_rows = []
    for iso3 in COUNTRIES_15:
        sub = combined[combined["iso3"] == iso3].sort_values("year")
        min_yr = int(sub["year"].min())
        min_val = float(sub.iloc[0]["pop_65plus_pct"])
        row: dict[str, Any] = {
            "iso3": iso3,
            "country_zh": COUNTRY_META[iso3]["name_zh"],
            "tier": COUNTRY_META[iso3]["tier"],
            "pop_scope": "total_de_facto",
            "series_authority": "World Bank WDI + UN WPP (SP.POP.65UP.TO.ZS)",
        }
        for th, col in thresholds:
            crossed = sub[sub["pop_65plus_pct"] >= th]
            if crossed.empty:
                row[col] = None
                row[f"{col}_status"] = "not_reached_by_2050E"
            else:
                first_yr = int(crossed.iloc[0]["year"])
                is_p = bool(crossed.iloc[0]["is_proj"])
                if first_yr == min_yr and min_val >= th + 0.4:
                    row[col] = None
                    row[f"{col}_status"] = f"pre_1970_already_above_{th:.0f}pct ({min_val:.1f}%_in_1970)"
                else:
                    row[col] = first_yr
                    row[f"{col}_status"] = "projected_2026_2050E (⚠)" if is_p else "historical_actual (🟢)"

        # Known pre-1970 historical crossings for European/US early agers from UN/Census demographic history
        # Keep strictly null in automated column if pre-1970, and compute transition years where both endpoints exist
        y7, y14, y21 = row["year_7pct_aging"], row["year_14pct_aged"], row["year_21pct_super_aged"]
        row["years_7_to_14"] = (y14 - y7) if (y7 is not None and y14 is not None) else None
        row["years_14_to_21"] = (y21 - y14) if (y14 is not None and y21 is not None) else None
        latest_hist = hist_wide[(hist_wide["iso3"] == iso3) & (hist_wide["pop_65plus_pct"].notna())].sort_values("year")
        row["latest_actual_year"] = int(latest_hist.iloc[-1]["year"])
        row["latest_65plus_pct"] = round(float(latest_hist.iloc[-1]["pop_65plus_pct"]), 2)
        proj_2035 = proj_wide[(proj_wide["iso3"] == iso3) & (proj_wide["year"] == 2035) & (proj_wide["pop_65plus_pct"].notna())]
        proj_2050 = proj_wide[(proj_wide["iso3"] == iso3) & (proj_wide["year"] == 2050) & (proj_wide["pop_65plus_pct"].notna())]
        row["proj_2035_65plus_pct"] = round(float(proj_2035.iloc[0]["pop_65plus_pct"]), 2) if not proj_2035.empty else None
        row["proj_2050_65plus_pct"] = round(float(proj_2050.iloc[0]["pop_65plus_pct"]), 2) if not proj_2050.empty else None
        row["primary_source_1"] = "World Bank WDI (SP.POP.65UP.TO.ZS)"
        row["url_1"] = f"https://api.worldbank.org/v2/country/{iso3}/indicator/SP.POP.65UP.TO.ZS?format=json"
        row["independent_source_2"] = "UN DESA World Population Prospects (WPP 2024)"
        row["url_2"] = "https://population.un.org/wpp/"
        row["credibility_tag"] = "🟢"
        row["scope_note"] = COUNTRY_META[iso3]["denominator_warning"]
        milestone_rows.append(row)

    # Append critical sub-scope denominator comparison rows for SGP (Residents & Citizens) and CHN (NBS Communiqué)
    milestone_rows.extend([
        {
            "iso3": "SGP",
            "country_zh": "新加坡（居民口径：公民+PR）",
            "tier": 1,
            "pop_scope": "resident_citizen_pr",
            "series_authority": "SingStat Population Trends & MOH Singapore (Residents = Citizens + PRs)",
            "year_7pct_aging": 1999,
            "year_7pct_aging_status": "historical_actual (🟢)",
            "year_14pct_aged": 2019,
            "year_14pct_aged_status": "historical_actual (🟢)",
            "year_21pct_super_aged": 2027,
            "year_21pct_super_aged_status": "projected_official_trajectory (⚠)",
            "year_28pct_ultra_aged": None,
            "year_28pct_ultra_aged_status": "post_2030",
            "years_7_to_14": 20,
            "years_14_to_21": 8,
            "latest_actual_year": 2025,
            "latest_65plus_pct": 18.80,
            "proj_2035_65plus_pct": None,
            "proj_2050_65plus_pct": None,
            "primary_source_1": "Singapore Department of Statistics (SingStat Population Trends 2025)",
            "url_1": "https://www.singstat.gov.sg/find-data/search-by-theme/population/population-and-population-structure/latest-data",
            "independent_source_2": "Ministry of Health Singapore (Population and Vital Statistics)",
            "url_2": "https://www.moh.gov.sg/resources-statistics",
            "credibility_tag": "🟢",
            "scope_note": "剔除163.6万非居民外籍准证劳工分母稀释后，新加坡居民65+占比在2019年即破14%、2025年达18.8%（比WB全口径高出4.59个百分点）！",
        },
        {
            "iso3": "SGP",
            "country_zh": "新加坡（纯公民口径：Citizens）",
            "tier": 1,
            "pop_scope": "citizen_or_hukou",
            "series_authority": "NPTD & SingStat Population in Brief 2025 (Singapore Citizens)",
            "year_7pct_aging": 1997,
            "year_7pct_aging_status": "historical_actual (🟡)",
            "year_14pct_aged": 2017,
            "year_14pct_aged_status": "historical_actual (🟢)",
            "year_21pct_super_aged": 2026,
            "year_21pct_super_aged_status": "imminent_threshold_2025_at_20.7pct (🟡)",
            "year_28pct_ultra_aged": None,
            "year_28pct_ultra_aged_status": "post_2030",
            "years_7_to_14": 20,
            "years_14_to_21": 9,
            "latest_actual_year": 2025,
            "latest_65plus_pct": 20.70,
            "proj_2035_65plus_pct": None,
            "proj_2050_65plus_pct": None,
            "primary_source_1": "National Population and Talent Division (NPTD Population in Brief 2025)",
            "url_1": "https://www.population.gov.sg/media-centre/publications/population-in-brief/",
            "independent_source_2": "Singapore Department of Statistics (SingStat Citizen Age Profile)",
            "url_2": "https://www.singstat.gov.sg/find-data/search-by-theme/population/population-and-population-structure/latest-data",
            "credibility_tag": "🟢",
            "scope_note": "纯新加坡公民（366.07万人）2024年65+为19.9%、2025年6月已达20.7%，实际已站在21%超老龄社会门槛上。",
        },
        {
            "iso3": "CHN",
            "country_zh": "中国（国家统计局年末常住公报口径）",
            "tier": 1,
            "pop_scope": "total_de_facto_nbs",
            "series_authority": "中国国家统计局历年国民经济和社会发展统计公报 & 全国人口普查",
            "year_7pct_aging": 2000,
            "year_7pct_aging_status": "historical_actual_5th_census (🟢)",
            "year_14pct_aged": 2021,
            "year_14pct_aged_status": "historical_actual_14.2pct (🟢)",
            "year_21pct_super_aged": 2032,
            "year_21pct_super_aged_status": "projected_trajectory (⚠)",
            "year_28pct_ultra_aged": None,
            "year_28pct_ultra_aged_status": "pre_2050E_crossing (⚠)",
            "years_7_to_14": 21,
            "years_14_to_21": 11,
            "latest_actual_year": 2025,
            "latest_65plus_pct": 15.90,
            "proj_2035_65plus_pct": None,
            "proj_2050_65plus_pct": None,
            "primary_source_1": "国家统计局《2025年国民经济和社会发展统计公报》",
            "url_1": "https://www.stats.gov.cn/sj/zxfb/",
            "independent_source_2": "国家统计局第七次全国人口普查公报",
            "url_2": "https://www.stats.gov.cn/sj/pcsj/rkpc/7rp/indexch.htm",
            "credibility_tag": "🟢",
            "scope_note": "中国国家统计局2025年末65+常住人口22365万人（占15.9%），较UN WPP模型平滑序列（14.91%）高出约1个百分点，系2021年即已正式跨过14%深度老龄线。",
        },
    ])
    return pd.DataFrame(milestone_rows)


def main() -> None:
    print("1/4 Fetching World Bank WDI historical panel (1970-2025) across 15 countries...")
    all_hist: list[dict[str, Any]] = []
    for wb_code, (col_name, _, _, _) in WB_HISTORICAL_INDICATORS.items():
        rows = fetch_wb_indicator(wb_code, "1970:2025", source_id=None)
        for r in rows:
            r["col"] = col_name
        all_hist.extend(rows)
        print(f"  - {wb_code} -> {col_name}: {len(rows)} obs")

    df_hist_raw = pd.DataFrame(all_hist)
    hist_wide = df_hist_raw.pivot_table(index=["iso3", "year"], columns="col", values="value", aggfunc="first").reset_index()

    # Compute 80+ share (% of total population) cleanly from female/male 80+ shares & female share
    if {"_fe80_pct_fe", "_ma80_pct_ma", "_fe_pct_total"}.issubset(hist_wide.columns):
        fe_w = hist_wide["_fe_pct_total"] / 100.0
        hist_wide["pop_80plus_pct"] = (hist_wide["_fe80_pct_fe"] * fe_w + hist_wide["_ma80_pct_ma"] * (1.0 - fe_w)).round(4)
        hist_wide = hist_wide.drop(columns=["_fe80_pct_fe", "_ma80_pct_ma", "_fe_pct_total"])

    # Compute Track 2 relative income maturity vs concurrent USA GDP per capita PPP
    usa_ppp = hist_wide[hist_wide["iso3"] == "USA"][["year", "gdp_pcap_ppp_intl"]].rename(
        columns={"gdp_pcap_ppp_intl": "_usa_ppp"}
    )
    hist_wide = hist_wide.merge(usa_ppp, on="year", how="left")
    hist_wide["gdp_pcap_ppp_rel_usa_pct"] = ((hist_wide["gdp_pcap_ppp_intl"] / hist_wide["_usa_ppp"]) * 100.0).round(2)
    hist_wide = hist_wide.drop(columns=["_usa_ppp"])

    print("2/4 Fetching World Bank Population Projections (source=40, 2026-2050E)...")
    all_proj: list[dict[str, Any]] = []
    for wb_code, (col_name, _, _) in WB_PROJECTION_INDICATORS.items():
        rows = fetch_wb_indicator(wb_code, "2026:2050", source_id=40)
        for r in rows:
            r["col"] = col_name
        all_proj.extend(rows)
        print(f"  - [Proj] {wb_code} -> {col_name}: {len(rows)} obs")

    proj_wide = pd.DataFrame(all_proj).pivot_table(index=["iso3", "year"], columns="col", values="value", aggfunc="first").reset_index()

    print("3/4 Computing 15-country aging stage milestones & tau_14pct relative stage index...")
    milestones_df = compute_stage_milestones(hist_wide, proj_wide)
    milestones_df.to_csv(CANONICAL_DIR / "aging_stage_milestones.csv", index=False, encoding="utf-8-sig")

    # Map T_14pct onto historical & projection panels (for early European agers pre-1970, use documented UN historical crossing years)
    pre1970_t14_anchors = {
        "SWE": 1972,  # within 1970-2025!
        "GBR": 1975,  # within 1970-2025!
        "DEU": 1974,  # within 1970-2025!
        "FRA": 1979,  # within 1970-2025!
        "ITA": 1988,  # within 1970-2025!
    }
    de_facto_t14: dict[str, int | None] = {}
    for _, mrow in milestones_df[milestones_df["pop_scope"] == "total_de_facto"].iterrows():
        iso = mrow["iso3"]
        y14 = mrow["year_14pct_aged"]
        if pd.notna(y14):
            de_facto_t14[iso] = int(y14)
        else:
            de_facto_t14[iso] = pre1970_t14_anchors.get(iso)

    for df_target, is_proj, cred in [(hist_wide, False, "🟢"), (proj_wide, True, "⚠")]:
        df_target["tier"] = df_target["iso3"].map(lambda x: COUNTRY_META[x]["tier"])
        df_target["country_zh"] = df_target["iso3"].map(lambda x: COUNTRY_META[x]["name_zh"])
        df_target["currency_lcu"] = df_target["iso3"].map(lambda x: COUNTRY_META[x]["currency_lcu"])
        df_target["pop_scope"] = "total_de_facto"
        df_target["t14_anchor_year"] = df_target["iso3"].map(de_facto_t14)
        df_target["tau_14pct"] = df_target["year"] - df_target["t14_anchor_year"]
        df_target["is_projection"] = is_proj
        df_target["primary_source_1"] = "World Bank WDI / Population Estimates & Projections API"
        df_target["url_1"] = df_target["iso3"].map(lambda x: f"https://api.worldbank.org/v2/country/{x}/indicator/SP.POP.65UP.TO.ZS?format=json")
        df_target["independent_source_2"] = "UN DESA World Population Prospects 2024 / OECD / IMF IFS"
        df_target["url_2"] = "https://population.un.org/wpp/"
        df_target["credibility_tag"] = cred

    # Order columns cleanly
    lead_cols = [
        "iso3", "country_zh", "tier", "pop_scope", "currency_lcu",
        "year", "t14_anchor_year", "tau_14pct", "is_projection",
    ]
    tail_cols = ["primary_source_1", "url_1", "independent_source_2", "url_2", "credibility_tag"]
    hist_metric_cols = [c for c in hist_wide.columns if c not in lead_cols + tail_cols]
    proj_metric_cols = [c for c in proj_wide.columns if c not in lead_cols + tail_cols]

    hist_wide = hist_wide[lead_cols + sorted(hist_metric_cols) + tail_cols].sort_values(["tier", "iso3", "year"])
    proj_wide = proj_wide[lead_cols + sorted(proj_metric_cols) + tail_cols].sort_values(["tier", "iso3", "year"])

    hist_wide.to_csv(CANONICAL_DIR / "macro_historical_panel.csv", index=False, encoding="utf-8-sig")
    proj_wide.to_csv(CANONICAL_DIR / "macro_projections_2026_2050.csv", index=False, encoding="utf-8-sig")

    print("4/4 Fetching WHO Global Health Observatory (LE vs HALE at birth & age 60) & cross-verifying against WB LE...")
    who_df = fetch_who_gho()
    who_df = who_df.merge(
        hist_wide[["iso3", "year", "life_expectancy_birth_wb", "tau_14pct"]],
        on=["iso3", "year"],
        how="left",
    )
    who_df["country_zh"] = who_df["iso3"].map(lambda x: COUNTRY_META[x]["name_zh"])
    who_df["tier"] = who_df["iso3"].map(lambda x: COUNTRY_META[x]["tier"])
    who_df["pop_scope"] = "total_de_facto"
    who_df["le_wb_minus_who_diff"] = (who_df["life_expectancy_birth_wb"] - who_df["le_birth_who"]).round(3)
    who_df["is_projection"] = False
    who_df["primary_source_1"] = "WHO Global Health Observatory (GHO OData API: WHOSIS_000001/000002/000015/000007)"
    who_df["url_1"] = "https://ghoapi.azureedge.net/api/WHOSIS_000002"
    who_df["independent_source_2"] = "World Bank WDI / UN WPP (SP.DYN.LE00.IN)"
    who_df["url_2"] = "https://api.worldbank.org/v2/indicator/SP.DYN.LE00.IN?format=json"
    who_df["credibility_tag"] = "🟢"
    who_cols = [
        "iso3", "country_zh", "tier", "pop_scope", "year", "tau_14pct", "is_projection",
        "le_birth_who", "hale_birth_who", "unhealthy_years_birth",
        "le_age60_who", "hale_age60_who", "unhealthy_years_age60",
        "life_expectancy_birth_wb", "le_wb_minus_who_diff",
        "primary_source_1", "url_1", "independent_source_2", "url_2", "credibility_tag",
    ]
    who_df = who_df[[c for c in who_cols if c in who_df.columns]].sort_values(["tier", "iso3", "year"])
    who_df.to_csv(CANONICAL_DIR / "who_hale_unhealthy_years.csv", index=False, encoding="utf-8-sig")

    print(
        f"DONE! Saved:\n"
        f"  - macro_historical_panel.csv: {len(hist_wide)} rows, {len(hist_wide.columns)} cols\n"
        f"  - macro_projections_2026_2050.csv: {len(proj_wide)} rows\n"
        f"  - aging_stage_milestones.csv: {len(milestones_df)} rows\n"
        f"  - who_hale_unhealthy_years.csv: {len(who_df)} rows"
    )


if __name__ == "__main__":
    main()
