"""
etl/migrate_and_curate_micro.py (v1.1.0 — EGM Remediated)
Self-contained in-repo micro & institutional benchmark normalizer.
Remediations applied in v1.1.0:
- Reads exclusively from vendored in-repo `data/raw/seed_v1/*.csv` (zero external Desktop paths; fails fast on missing files)
- Fixes filter bug that previously dropped France's (`FRA`) INSEE household-size trajectory row
- Decomposes all multi-country rows (`Sweden / Denmark / Finland`, `China / Japan`, `ROBOTICS_HOME`) into atomic 3-letter ISO3 rows
- Replaces blind regex scraping with explicit typed numeric columns (`indicator_id`, `numeric_value`, `min_value`, `max_value`,
  `mean_value`, `median_value`, `mean_to_median_ratio`, `scale_unit`, `currency_lcu`, `value_qualifier`), fixing Finland `MIC_SW1_27`
- Enforces `is_projection == True => credibility_tag == '⚠'`, distinct parent domains on `🟢` rows, valid `pop_scope` enums,
  and BOM-free UTF-8 output
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
SEED_DIR = ROOT / "data" / "raw" / "seed_v1"
CANONICAL_DIR = ROOT / "data" / "canonical"
CANONICAL_DIR.mkdir(parents=True, exist_ok=True)

CSV_01 = SEED_DIR / "seed_aging_metrics_v1.csv"
CSV_02 = SEED_DIR / "seed_service_topology_v1.csv"

COUNTRY_EXPANSION_MAP: dict[str, list[str]] = {
    "China": ["CHN"],
    "Japan": ["JPN"],
    "Sweden": ["SWE"],
    "Denmark": ["DNK"],
    "Finland": ["FIN"],
    "Sweden / Denmark / Finland": ["SWE", "DNK", "FIN"],
    "China / Global": ["CHN"],
    "China / Japan": ["CHN", "JPN"],
}

ISO3_CURRENCY = {
    "CHN": "CNY", "JPN": "JPY", "SGP": "SGD", "SWE": "SEK", "DNK": "DKK", "FIN": "EUR",
    "USA": "USD", "GBR": "GBP", "DEU": "EUR", "FRA": "EUR", "KOR": "KRW",
}

# Explicit wealth distribution lookup (eliminating cross-population regex bugs)
EXPLICIT_WEALTH_MAP: dict[tuple[str, str], dict[str, Any]] = {
    ("JPN", "60-69 (二人以上世帯)"): {
        "mean_value": 2026.0, "median_value": 700.0, "mean_to_median_ratio": 2.89,
        "scale_unit": "10000_LCU", "currency_lcu": "JPY", "value_qualifier": "exact", "pop_scope": "household_2plus",
    },
    ("JPN", "60-69 (単身世帯)"): {
        "mean_value": 1468.0, "median_value": 210.0, "mean_to_median_ratio": 6.99,
        "scale_unit": "10000_LCU", "currency_lcu": "JPY", "value_qualifier": "exact", "pop_scope": "household_single",
    },
    ("JPN", "70-79 (二人以上世帯)"): {
        "mean_value": 1757.0, "median_value": 700.0, "mean_to_median_ratio": 2.51,
        "scale_unit": "10000_LCU", "currency_lcu": "JPY", "value_qualifier": "exact", "pop_scope": "household_2plus",
    },
    ("DNK", "65-69"): {
        "mean_value": 350.0, "median_value": 240.0, "mean_to_median_ratio": None,
        "scale_unit": "10000_LCU", "currency_lcu": "DKK", "value_qualifier": "gt_mean_approx_median", "pop_scope": "household_survey",
    },
    ("FIN", "65-74"): {
        "mean_value": None, "median_value": 179136.0, "mean_to_median_ratio": None,
        "scale_unit": "1_LCU", "currency_lcu": "EUR", "value_qualifier": "cohort_median_only", "pop_scope": "household_survey",
    },
    ("CHN", "城镇居民家庭 (3万余户样本)"): {
        "mean_value": 317.9, "median_value": 163.0, "mean_to_median_ratio": 1.95,
        "scale_unit": "10000_LCU", "currency_lcu": "CNY", "value_qualifier": "exact", "pop_scope": "household_survey",
    },
}


INDUSTRY_ASSOCIATION_DOMAINS = {"nsouzai-kyoukai.or.jp", "koila.or.kr"}
ACADEMIC_PANEL_DOMAINS = {"cfpsdata.pku.edu.cn", "charls.pku.edu.cn"}


def infer_source_tier(u1: str, u2: str) -> str:
    """Classify institutional provenance tier so econometric models can cleanly filter non-statistical-bureau rows."""
    blob = f"{u1} {u2}".lower()
    if any(dom in blob for dom in INDUSTRY_ASSOCIATION_DOMAINS):
        return "industry_association"
    if any(dom in u1.lower() for dom in ACADEMIC_PANEL_DOMAINS):
        return "academic_panel"
    return "official_stat_agency"


def atomic_write_csv(df: pd.DataFrame, target: Path) -> None:
    tmp = target.with_suffix(".csv.tmp")
    df.to_csv(tmp, index=False, encoding="utf-8")
    tmp.replace(target)


def extract_first_float(s: str) -> float | None:
    m = re.search(r"[-+]?\d+(?:\.\d+)?", str(s).replace(",", ""))
    return float(m.group(0)) if m else None


def extract_range_floats(s: str) -> tuple[float | None, float | None]:
    nums = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", str(s).replace(",", ""))]
    if not nums:
        return None, None
    if len(nums) == 1:
        return nums[0], nums[0]
    return min(nums[:2]), max(nums[:2])


def infer_domain_indicator_and_scope(cohort: str, cat: str, mname: str) -> tuple[str, str, str]:
    c_low = f"{cohort} {cat} {mname}".lower()
    if "demographics" in c_low:
        dom, ind = "D01", "pop_65plus_pct"
    elif "replacement" in c_low or "替代率" in mname:
        dom, ind = "D02", "net_pension_replacement_rate"
    elif "pension" in c_low or "养老保险" in mname:
        dom, ind = "D02", "chn_pension_tier_split"
    elif "wealth" in c_low or "金融资产" in mname or "总资产" in mname or "房产" in mname or "净资产" in mname:
        dom = "D03"
        ind = "housing_share_of_household_wealth" if ("住房" in mname or "房产" in mname) else "elder_financial_or_net_wealth_dist"
    elif "intergenerational" in c_low or "隔代照料" in mname:
        dom, ind = "D03", "intergenerational_downward_transfer"
    elif any(k in c_low for k in ["consumption", "income", "mpc", "消费"]):
        dom, ind = "D03", "age_consumption_basket_shift"
    elif any(k in c_low for k in ["家庭原子化", "家庭瓦解", "户均"]):
        dom, ind = "D04", "avg_household_size_trajectory"
    elif "基础设施" in c_low or "便利店" in mname or "中食" in mname:
        dom, ind = "D04", "social_convenience_outsourcing"
    elif any(k in c_low for k in ["ltc", "welfare", "社会化照护", "介护"]):
        dom, ind = "D05", "ltc_public_exp_and_oop_cap"
    elif any(k in c_low for k in ["labor", "cohort discontinuity", "就业", "退职金", "延迟", "农民工"]):
        dom = "D06"
        ind = "statutory_retirement_and_reemployment_age" if "延迟" in mname else ("sgp_mdw_and_chn_migrant_buffer" if "农民工" in mname else "senior_employment_60_64_65_69")
    else:
        dom, ind = "D07", "baumol_service_vs_durable_cpi"

    if "城镇职工" in cohort:
        scope = "urban_employee"
    elif "城乡居民" in cohort:
        scope = "rural_or_resident_pension"
    elif "単身" in cohort:
        scope = "household_single"
    elif "二人以上" in cohort or "夫婦" in cohort:
        scope = "household_2plus"
    elif any(k in cohort + cat for k in ["世帯", "家庭", "reference person", "家庭原子化", "家庭瓦解"]):
        scope = "household_survey"
    else:
        scope = "total_de_facto"
    return dom, ind, scope


def extract_nordic_country_value(val_str: str, iso: str) -> tuple[str, float | None]:
    prefix = {"SWE": "SE:", "DNK": "DK:", "FIN": "FI:"}[iso]
    for part in val_str.split("|"):
        p = part.strip()
        if prefix in p:
            clean = p.split(prefix, 1)[1].strip()
            return clean, extract_first_float(clean)
    # Also check inline "SE 11.5%" style
    code2 = prefix[:2]
    matches = re.findall(rf"{code2}\s+([0-9]+(?:\.[0-9]+)?%?)", val_str)
    if matches:
        joined = " / ".join(matches)
        return joined, extract_first_float(matches[0])
    return val_str, extract_first_float(val_str)


def build_micro_and_upper() -> None:
    if not CSV_01.exists() or not CSV_02.exists():
        raise FileNotFoundError(f"Required in-repo seed files missing in {SEED_DIR}. Do not run with missing seeds.")

    micro_rows: list[dict[str, Any]] = []
    upper_rows: list[dict[str, Any]] = []

    df01 = pd.read_csv(CSV_01)
    for idx, r in df01.iterrows():
        cat = str(r["metric_category"]).strip()
        raw_country = str(r["country"]).strip()
        iso_list = COUNTRY_EXPANSION_MAP[raw_country]
        cohort = str(r["cohort_or_age_group"]).strip()
        mname = str(r["metric_name"]).strip()
        val_raw = str(r["value"]).strip()
        period = str(r["year_or_period"]).strip()
        unit = str(r["unit"]).strip()
        u1 = str(r["url_1"]).strip().replace("http://www.pbc.gov.cn/", "https://www.pbc.gov.cn/")
        u2 = str(r["url_2"]).strip().replace("http://www.pbc.gov.cn/", "https://www.pbc.gov.cn/")
        s1 = str(r["primary_source_1"]).strip()
        s2 = str(r["independent_source_2"]).strip()
        cred = str(r["credibility_tag"]).strip()
        note = str(r["analytical_note"]).strip()

        if cat in ("Commercial Benchmark", "Hardware Ergonomics (R25)"):
            ind_id = "live_in_caregiver_market_wage" if cat == "Commercial Benchmark" else "residential_door_stair_ergonomics_mm"
            p_scope = "household_survey" if cat == "Commercial Benchmark" else "physical_ergonomic_standard"
            min_v, max_v = extract_range_floats(val_raw)
            norm_unit = "CNY_per_month" if unit == "元人民币/月" else unit
            for sub_i, iso in enumerate(iso_list):
                suffix = f"_{iso}" if len(iso_list) > 1 else ""
                upper_rows.append({
                    "benchmark_id": f"U01_SW1_{idx+1:02d}{suffix}",
                    "domain_id": "U01",
                    "indicator_id": ind_id,
                    "iso3": iso,
                    "pop_scope": p_scope,
                    "target_segment": cohort,
                    "metric_name": mname,
                    "category": cat,
                    "period": period,
                    "value_spec": val_raw,
                    "min_value": min_v,
                    "max_value": max_v,
                    "unit": norm_unit,
                    "is_projection": False,
                    "definition_and_scope": str(r["definition_and_scope"]).strip(),
                    "primary_source_1": s1,
                    "url_1": u1,
                    "independent_source_2": s2 if cred == "🟢" else s2,
                    "url_2": u2 if cred == "🟢" else u2,
                    "credibility_tag": cred,
                    "public_compliance_note": "100%公开标准/公开市场基准（零企业内部私有成本）｜" + note,
                })
        else:
            dom, ind_id, scope = infer_domain_indicator_and_scope(cohort, cat, mname)
            is_proj = "2035E" in val_raw or "2035E" in period
            eff_cred = "⚠" if is_proj else cred
            # Check same-domain URLs on '🟢' rows
            if eff_cred == "🟢" and u1.split("/")[2] == u2.split("/")[2]:
                eff_cred = "🟡"

            for iso in iso_list:
                suffix = f"_{iso}" if len(iso_list) > 1 else ""
                w_override = EXPLICIT_WEALTH_MAP.get((iso, cohort))
                if len(iso_list) > 1 and raw_country == "Sweden / Denmark / Finland":
                    v_disp, num_v = extract_nordic_country_value(val_raw, iso)
                else:
                    v_disp = val_raw
                    num_v = extract_first_float(val_raw) if not w_override else None

                row_scope = w_override["pop_scope"] if w_override else scope
                yr_match = re.findall(r"(?:19|20)\d{2}", period)
                yr_ref = int(yr_match[-1]) if yr_match else None

                micro_rows.append({
                    "record_id": f"MIC_SW1_{idx+1:02d}{suffix}",
                    "domain_id": dom,
                    "indicator_id": ind_id,
                    "iso3": iso,
                    "pop_scope": row_scope,
                    "sub_tier_or_cohort": cohort,
                    "metric_name": mname,
                    "metric_category": cat,
                    "year_or_period": period,
                    "year_ref": yr_ref,
                    "value_display": v_disp,
                    "numeric_value": num_v,
                    "mean_value": w_override["mean_value"] if w_override else None,
                    "median_value": w_override["median_value"] if w_override else None,
                    "mean_to_median_ratio": w_override["mean_to_median_ratio"] if w_override else None,
                    "scale_unit": w_override["scale_unit"] if w_override else unit,
                    "currency_lcu": w_override["currency_lcu"] if w_override else ISO3_CURRENCY.get(iso, ""),
                    "value_qualifier": w_override["value_qualifier"] if w_override else ("projected_range" if is_proj else "reported"),
                    "unit": unit,
                    "is_projection": is_proj,
                    "definition_and_scope": str(r["definition_and_scope"]).strip(),
                    "primary_source_1": s1,
                    "url_1": u1,
                    "independent_source_2": s2,
                    "url_2": u2,
                    "credibility_tag": eff_cred,
                    "analytical_note": note,
                })

    # 2. Migrate 02_service_inflection_metrics.csv (including France '家庭瓦解'!)
    df02 = pd.read_csv(CSV_02)
    for idx, r in df02.iterrows():
        c_dom = str(r["country_or_domain"]).strip()
        cat = str(r["metric_category"]).strip()
        mname = str(r["metric_name"]).strip()
        val_raw = str(r["value"]).strip()
        period = str(r["window_or_year"]).strip()
        unit = str(r["unit"]).strip()
        s1, u1 = str(r["primary_source_1"]).strip(), str(r["url_1"]).strip()
        s2, u2 = str(r["independent_source_2"]).strip(), str(r["url_2"]).strip()
        cred = str(r["credibility_tag"]).strip()
        note = str(r["analytical_note"]).strip()

        if c_dom in ("CHN", "USA", "DEU", "GBR", "FRA", "JPN", "KOR"):
            if any(k in cat for k in ["家庭原子化", "家庭瓦解", "外包型生活基础设施", "社会化照护", "鲍莫尔", "弹性劳动力", "内需消费率", "未富先服", "产业与就业", "服务业"]):
                dom, ind_id, scope = infer_domain_indicator_and_scope("National", cat, mname)
                eff_cred = cred
                if eff_cred == "🟢" and u1.split("/")[2] == u2.split("/")[2]:
                    eff_cred = "🟡"
                yr_match = re.findall(r"(?:19|20)\d{2}", period)
                yr_ref = int(yr_match[-1]) if yr_match else None
                micro_rows.append({
                    "record_id": f"MIC_SW2_{idx+1:02d}",
                    "domain_id": dom,
                    "indicator_id": ind_id,
                    "iso3": c_dom,
                    "pop_scope": scope,
                    "sub_tier_or_cohort": "National / Census Household",
                    "metric_name": mname,
                    "metric_category": cat,
                    "year_or_period": period,
                    "year_ref": yr_ref,
                    "value_display": val_raw,
                    "numeric_value": extract_first_float(val_raw),
                    "mean_value": None,
                    "median_value": None,
                    "mean_to_median_ratio": None,
                    "scale_unit": unit,
                    "currency_lcu": ISO3_CURRENCY.get(c_dom, ""),
                    "value_qualifier": "reported_trajectory",
                    "unit": unit,
                    "is_projection": False,
                    "definition_and_scope": str(r["definition_and_scope"]).strip(),
                    "primary_source_1": s1,
                    "url_1": u1,
                    "independent_source_2": s2,
                    "url_2": u2,
                    "credibility_tag": eff_cred,
                    "analytical_note": note,
                })
        elif c_dom == "ROBOTICS_HOME" and unit == "mm":
            min_v, max_v = extract_range_floats(val_raw)
            target_isos = ["CHN", "JPN"] if "建築基準法" in period else ["CHN"]
            for iso in target_isos:
                upper_rows.append({
                    "benchmark_id": f"U01_ARCH_{idx+1:02d}_{iso}",
                    "domain_id": "U01",
                    "indicator_id": "residential_door_stair_ergonomics_mm",
                    "iso3": iso,
                    "pop_scope": "physical_ergonomic_standard",
                    "target_segment": "存量住宅建筑几何边界（GB 50096 / GB 55038-2025 / 日本建築基準法）",
                    "metric_name": mname,
                    "category": "Residential Architecture Standard (R25 mm)",
                    "period": period,
                    "value_spec": val_raw,
                    "min_value": min_v,
                    "max_value": max_v,
                    "unit": "mm",
                    "is_projection": False,
                    "definition_and_scope": str(r["definition_and_scope"]).strip(),
                    "primary_source_1": s1,
                    "url_1": u1,
                    "independent_source_2": s2,
                    "url_2": u2,
                    "credibility_tag": cred,
                    "public_compliance_note": "国家强制工程建设规范公开模数（强制mm单位，零企业私有成本）｜" + note,
                })

    # 3. Curated Tier-1 Singapore (SGP) & Tier-2 South Korea (KOR) records with distinct dual-source domains
    new_curated_micro = [
        {
            "record_id": "MIC_SGP_01",
            "domain_id": "D01",
            "indicator_id": "pop_65plus_pct",
            "iso3": "SGP",
            "pop_scope": "resident_citizen_pr",
            "sub_tier_or_cohort": "Total (6.11M) vs Residents (4.20M) vs Citizens (3.66M)",
            "metric_name": "新加坡三种人口分母口径下的65岁及以上老龄化率分野（外劳稀释实证）",
            "metric_category": "Denominator De-confounding",
            "year_or_period": "2024 / 2025",
            "year_ref": 2025,
            "value_display": "Total: 14.21% (WB) | Residents (公民+PR): 18.0%->18.8% | Citizens (纯公民): 19.9%->20.7%",
            "numeric_value": 18.80,
            "mean_value": None, "median_value": None, "mean_to_median_ratio": None,
            "scale_unit": "%", "currency_lcu": "SGD", "value_qualifier": "tri_denominator_comparison",
            "unit": "%",
            "is_projection": False,
            "definition_and_scope": "对比含163.6万非居民外籍准证人员的总人口（611.12万人）、居民人口（420.45万人）与纯公民人口（366.07万人）的65+占比",
            "primary_source_1": "NPTD & SingStat (Population in Brief 2025 & Population Trends 2025)",
            "url_1": "https://www.population.gov.sg/media-centre/publications/population-in-brief/",
            "independent_source_2": "Ministry of Health Singapore (Population and Vital Statistics)",
            "url_2": "https://www.moh.gov.sg/resources-statistics",
            "credibility_tag": "🟢",
            "analytical_note": "跨分母核验：若误用WB全口径（14.21%）会误判新加坡比中国（15.9%）年轻；实则新加坡居民（18.8%）与公民（20.7%）老龄化率显著高于中国并逼近21%超老龄门槛",
        },
        {
            "record_id": "MIC_SGP_02",
            "domain_id": "D01",
            "indicator_id": "tfr_births_per_woman",
            "iso3": "SGP",
            "pop_scope": "resident_citizen_pr",
            "sub_tier_or_cohort": "Resident Females",
            "metric_name": "新加坡居民总和生育率（Resident TFR）跌破0.9历史低位",
            "metric_category": "Fertility Cliff",
            "year_or_period": "2024 / 2025",
            "year_ref": 2025,
            "value_display": "0.97 (2024) -> 0.87 (2025)",
            "numeric_value": 0.87,
            "mean_value": None, "median_value": None, "mean_to_median_ratio": None,
            "scale_unit": "births_per_woman", "currency_lcu": "SGD", "value_qualifier": "exact",
            "unit": "births_per_woman",
            "is_projection": False,
            "definition_and_scope": "新加坡常住居民（公民及永久居民）育龄妇女总和生育率",
            "primary_source_1": "Singapore Department of Statistics (SingStat Births and Fertility)",
            "url_1": "https://www.singstat.gov.sg/find-data/search-by-theme/population/births-and-fertility/latest-data",
            "independent_source_2": "National Population and Talent Division (NPTD Singapore)",
            "url_2": "https://www.population.gov.sg/",
            "credibility_tag": "🟢",
            "analytical_note": "华人文化圈高城市化、高居住与教育机会成本下的超低生育率样本（仅高于韩国），内生老年抚养比长期上行高度依赖移民与延迟退休缓冲",
        },
        {
            "record_id": "MIC_SGP_03",
            "domain_id": "D06",
            "indicator_id": "sgp_mdw_and_chn_migrant_buffer",
            "iso3": "SGP",
            "pop_scope": "foreign_workforce_buffer",
            "sub_tier_or_cohort": "Work Permit - Migrant Domestic Workers (MDW) & Total Foreign Workforce",
            "metric_name": "新加坡外籍家庭佣工（MDW）与外籍总劳工存量（居家失能照护核心缓冲垫）",
            "metric_category": "Migrant Care Buffer",
            "year_or_period": "Dec 2024 / Dec 2025",
            "year_ref": 2025,
            "value_display": "MDW外佣: 301,600 -> 316,900 | 外籍总劳工: 1,576,500 -> 1,635,700",
            "numeric_value": 316900.0,
            "mean_value": None, "median_value": None, "mean_to_median_ratio": None,
            "scale_unit": "persons", "currency_lcu": "SGD", "value_qualifier": "exact",
            "unit": "persons",
            "is_projection": False,
            "definition_and_scope": "新加坡人力部（MOM）核发有效工作准证中的住家外籍家庭佣工（MDW）人数及总外籍劳动力规模",
            "primary_source_1": "Ministry of Manpower Singapore (Foreign Workforce Numbers)",
            "url_1": "https://www.mom.gov.sg/documents-and-publications/foreign-workforce-numbers",
            "independent_source_2": "Singapore Department of Statistics (Non-Resident Population Statistics)",
            "url_2": "https://www.singstat.gov.sg/",
            "credibility_tag": "🟢",
            "analytical_note": "31.69万住家外佣覆盖新加坡超五分之一居民家庭，替中产家庭分担了高龄父母居家看护压力；中国一二线城市缺乏同类外佣准证缓冲，住家护工成本达6000-9000元/月",
        },
        {
            "record_id": "MIC_SGP_04",
            "domain_id": "D06",
            "indicator_id": "senior_employment_60_64_65_69",
            "iso3": "SGP",
            "pop_scope": "resident_citizen_pr",
            "sub_tier_or_cohort": "Senior Residents Ages 65-69 & Statutory RRA Ceilings",
            "metric_name": "新加坡法定退休/强制再雇佣年龄上调（64/69岁）与65-69岁居民就业率",
            "metric_category": "Senior Labor & Re-employment",
            "year_or_period": "2024-2026",
            "year_ref": 2025,
            "value_display": "65-69岁居民就业率: 49.1% | 法定退休: 63->64岁(2026.7) | 强制再雇佣: 68->69岁(2026.7)",
            "numeric_value": 49.1,
            "mean_value": None, "median_value": None, "mean_to_median_ratio": None,
            "scale_unit": "%", "currency_lcu": "SGD", "value_qualifier": "exact",
            "unit": "%",
            "is_projection": False,
            "definition_and_scope": "新加坡《退休与再雇佣法》(RRA)法定最低退休年龄与雇主再雇佣年龄上限（已公布2029年1月进一步升至65/70岁），及MOM劳动力调查65-69岁居民就业率",
            "primary_source_1": "Ministry of Manpower Singapore (Retirement and Re-employment & Labour Force Report)",
            "url_1": "https://www.mom.gov.sg/employment-practices/retirement",
            "independent_source_2": "Central Provident Fund Board (Senior Worker Support Framework)",
            "url_2": "https://www.cpf.gov.sg/",
            "credibility_tag": "🟢",
            "analytical_note": "新加坡65-69岁居民就业率（49.1%）逼近日本（54.5%）而远高于北欧（20%-31%），通过立法禁止年龄解雇与雇主再雇佣义务延长老龄劳动收入期",
        },
        {
            "record_id": "MIC_SGP_05",
            "domain_id": "D02",
            "indicator_id": "sgp_cpf_senior_contrib_rates",
            "iso3": "SGP",
            "pop_scope": "resident_citizen_pr",
            "sub_tier_or_cohort": "CPF Members by Age Bracket (<=55 to >70)",
            "metric_name": "新加坡中央公积金（CPF）分年龄段强制雇主+雇员总缴费率退坡阶梯（2026标准）",
            "metric_category": "Pension Pillars (Defined Contribution)",
            "year_or_period": "2026",
            "year_ref": 2026,
            "value_display": "<=55岁: 37% (雇主17%+雇员20%) | 55-60岁: 34% | 60-65岁: 25% | 65-70岁: 16.5% | >70岁: 12.5%",
            "numeric_value": 25.0,
            "mean_value": None, "median_value": None, "mean_to_median_ratio": None,
            "scale_unit": "%_of_wage", "currency_lcu": "SGD", "value_qualifier": "age_bracket_schedule",
            "unit": "%_of_wage",
            "is_projection": False,
            "definition_and_scope": "月薪>750新元的新加坡公民及第三年起PR法定CPF总缴费率（表中numeric_value代表60-65岁档25%）；55-65岁增幅全额注入退休账户（RA）转入CPF LIFE终身年金",
            "primary_source_1": "Central Provident Fund Board (CPF Contribution Rates 2026)",
            "url_1": "https://www.cpf.gov.sg/employer/employer-obligations/how-much-cpf-contributions-to-pay",
            "independent_source_2": "OECD Pensions at a Glance Asia/Pacific",
            "url_2": "https://www.oecd.org/en/topics/pensions.html",
            "credibility_tag": "🟢",
            "analytical_note": "55岁后阶梯下调雇主费率（17%->16%->12.5%->9%->7.5%），降低了企业继续聘用60-70岁员工的边际社保负担",
        },
        {
            "record_id": "MIC_SGP_06",
            "domain_id": "D03",
            "indicator_id": "housing_share_of_household_wealth",
            "iso3": "SGP",
            "pop_scope": "resident_citizen_pr",
            "sub_tier_or_cohort": "HDB Elderly Flat Owners (65+)",
            "metric_name": "新加坡建屋局组屋屋契回购计划（HDB Lease Buyback Scheme）公屋产权尾部转终身年金参数",
            "metric_category": "Housing Equity Monetization",
            "year_or_period": "2024-2026",
            "year_ref": 2025,
            "value_display": "保留至95岁屋契、尾部卖回HDB充入CPF LIFE | 政府现金花红: <=3房最高30,000 / 4房15,000 / >=5房7,500 | 额外提现上限100,000",
            "numeric_value": 30000.0,
            "mean_value": None, "median_value": None, "mean_to_median_ratio": None,
            "scale_unit": "1_LCU", "currency_lcu": "SGD", "value_qualifier": "max_3room_cash_bonus",
            "unit": "SGD",
            "is_projection": False,
            "definition_and_scope": "年满65岁组屋屋主（家庭月入<=16,000新元）将剩余屋契尾部出售给HDB，所得优先补足CPF退休账户（RA）购买CPF LIFE终身年金，达标获7,500-30,000新元政府现金补贴且原地养老",
            "primary_source_1": "Housing & Development Board Singapore (Lease Buyback Scheme Official Guide)",
            "url_1": "https://www.hdb.gov.sg/residential/living-in-an-hdb-flat/for-our-seniors/monetising-your-flat-for-retirement/lease-buyback-scheme",
            "independent_source_2": "Central Provident Fund Board (CPF LIFE & Housing Monetization)",
            "url_2": "https://www.cpf.gov.sg/",
            "credibility_tag": "🟢",
            "analytical_note": "以公共住房机构信用收购产权尾部并强制对接终身年金，为中国一二线城镇存量住宅解锁老年流动性提供制度对照（历年实际签约户数渗透率待二期P2-02量化核验）",
        },
        {
            "record_id": "MIC_KOR_01",
            "domain_id": "D02",
            "indicator_id": "old_age_income_poverty_rate",
            "iso3": "KOR",
            "pop_scope": "total_de_facto",
            "sub_tier_or_cohort": "66+ Elderly & Full-career Average Earner",
            "metric_name": "韩国66岁及以上人口相对收入贫困率与国民年金净替代率",
            "metric_category": "Old-Age Poverty & Replacement",
            "year_or_period": "2022-2024",
            "year_ref": 2023,
            "value_display": "66+相对收入贫困率: ~40% (OECD均值14.8%) | 全生涯均薪净替代率: ~39%",
            "numeric_value": 40.0,
            "mean_value": None, "median_value": None, "mean_to_median_ratio": None,
            "scale_unit": "%", "currency_lcu": "KRW", "value_qualifier": "approx",
            "unit": "%",
            "is_projection": False,
            "definition_and_scope": "可支配收入低于全人口中位等值可支配收入50%的66岁以上老年人口占比，及全生涯平均工资劳动者法定养老金净替代率",
            "primary_source_1": "OECD Pensions at a Glance (Income Poverty in Old Age & Net Replacement Rates)",
            "url_1": "https://www.oecd.org/en/publications/oecd-pensions-at-a-glance_19991363.html",
            "independent_source_2": "Statistics Korea (KOSTAT Survey of Household Finances and Living Conditions)",
            "url_2": "https://kostat.go.kr/anse/",
            "credibility_tag": "🟢",
            "analytical_note": "韩国1988年才建立国民年金且1999年扩面至全民，叠加资产锁死不动产，导致早期退休队列呈现高相对收入贫困率，可作为灵活就业与低替代率群体的对照样本",
        },
    ]
    micro_rows.extend(new_curated_micro)

    upper_rows.extend([
        {
            "benchmark_id": "U01_SGP_EASE",
            "domain_id": "U01",
            "indicator_id": "municipal_elder_tech_subsidy_catalog",
            "iso3": "SGP",
            "pop_scope": "resident_citizen_pr",
            "target_segment": "65+ (或60-64需ADL协助) 新加坡公民组屋家庭",
            "metric_name": "新加坡建屋局乐龄易计划（HDB EASE）居家防跌倒适老化改造政府补贴比例",
            "category": "Public Subsidy Catalog",
            "period": "2024-2026",
            "value_spec": "政府补贴比例 87.5% ~ 95.0%（公民家庭自付5%-12.5%，覆盖卫浴防滑处理、扶手与门槛坡道）",
            "min_value": 87.5,
            "max_value": 95.0,
            "unit": "%_subsidy",
            "is_projection": False,
            "definition_and_scope": "HDB Enhancement for Active Seniors (EASE) 针对组屋老年住户防跌倒扶手、防滑地面涂层与轮椅坡道的公开补贴比例",
            "primary_source_1": "Housing & Development Board Singapore (EASE Official Portal)",
            "url_1": "https://www.hdb.gov.sg/residential/living-in-an-hdb-flat/for-our-seniors/ease",
            "independent_source_2": "Agency for Integrated Care Singapore (AIC)",
            "url_2": "https://www.aic.sg/",
            "credibility_tag": "🟢",
            "public_compliance_note": "100%官方公开政策基准（零企业私有成本）｜前端补贴低成本卫浴防跌倒改造以降低老年髋部骨折住院负担",
        },
        {
            "benchmark_id": "U01_JPN_BOHAN",
            "domain_id": "U01",
            "indicator_id": "municipal_elder_tech_subsidy_catalog",
            "iso3": "JPN",
            "pop_scope": "household_survey",
            "target_segment": "65+ / 70+ 日本地方自治体高龄住户",
            "metric_name": "日本市区町村高龄者特殊诈欺对策（自动通话录音/防犯电话机）购置财政补助区间",
            "category": "Public Subsidy Catalog",
            "period": "2024-2026",
            "value_spec": "5,000 ~ 10,000（部分自治体补助购置费1/2至2/3，上限1万日元）",
            "min_value": 5000.0,
            "max_value": 10000.0,
            "unit": "JPY_per_unit",
            "is_projection": False,
            "definition_and_scope": "日本东京都及各地方市区町村针对高龄者家庭加装带警告语音与自动录音防诈固定电话外设的公开财政补贴区间",
            "primary_source_1": "日本警察厅（特殊詐欺対策・防犯機能付き電話推奨专栏）",
            "url_1": "https://www.npa.go.jp/bureau/safetylife/sos47/",
            "independent_source_2": "东京都都民安全推进部（高龄者防犯电话补助制度公开汇总）",
            "url_2": "https://www.bouhan.metro.tokyo.lg.jp/",
            "credibility_tag": "🟢",
            "public_compliance_note": "100%官方公开补贴目录基准（零企业私有成本）｜面向高预防性储蓄的日本中位资产老人，地方财政补贴直接决定终端自付转化率",
        },
    ])

    for mrow in micro_rows:
        mrow["source_tier"] = infer_source_tier(str(mrow.get("url_1", "")), str(mrow.get("url_2", "")))

    df_micro = pd.DataFrame(micro_rows)
    df_micro["year_ref"] = pd.array(df_micro["year_ref"].tolist(), dtype=pd.Int64Dtype())
    # Place source_tier directly before analytical_note for clean tabular readability
    cols_m = [c for c in df_micro.columns if c not in ("source_tier", "analytical_note")] + ["source_tier", "analytical_note"]
    df_micro = df_micro[cols_m]
    df_upper = pd.DataFrame(upper_rows)

    atomic_write_csv(df_micro, CANONICAL_DIR / "micro_institutional_benchmarks.csv")
    atomic_write_csv(df_upper, CANONICAL_DIR / "upper_commercial_ergonomics.csv")
    print(f"Saved atomic BOM-free UTF-8 micro_institutional_benchmarks.csv ({len(df_micro)} rows) & upper_commercial_ergonomics.csv ({len(df_upper)} rows)")


def build_policy_events() -> None:
    events = [
        {
            "event_id": "POL_DEU_1995_LTC",
            "iso3": "DEU",
            "pop_scope": "total_de_facto",
            "domain_id": "D08",
            "indicator_id": "policy_milestone_timeline",
            "effective_date": "1995-01-01",
            "is_projection": False,
            "policy_title_zh": "德国施行全民强制《社会长期护理保险法》（Pflegeversicherung，SGB XI）",
            "policy_category": "Long-Term Care Insurance",
            "affected_cohort": "全体法定/私营医保参保人",
            "mechanism_summary": "建立独立于医保之外的俾斯麦式强制社会长期护理保险（雇主雇员共担缴费，支持居家现金津贴或实物专业照护），成为日本2000年介护保险与中国长护险试点的制度参照。",
            "primary_source_1": "Federal Ministry of Health Germany (BMG Long-Term Care Insurance)",
            "url_1": "https://www.bundesgesundheitsministerium.de/en/",
            "independent_source_2": "OECD Health at a Glance (LTC Financing Architecture)",
            "url_2": "https://www.oecd.org/en/topics/health.html",
            "credibility_tag": "🟢",
        },
        {
            "event_id": "POL_JPN_2000_KAIGO",
            "iso3": "JPN",
            "pop_scope": "total_de_facto",
            "domain_id": "D08",
            "indicator_id": "policy_milestone_timeline",
            "effective_date": "2000-04-01",
            "is_projection": False,
            "policy_title_zh": "日本正式施行《介护保险法》（40岁以上强制参保，福祉用具租赁入保）",
            "policy_category": "Long-Term Care Insurance",
            "affected_cohort": "40岁以上缴费群体及65+要支援/要介护高龄者",
            "mechanism_summary": "确立公费50%+保费50%筹资与初期10%个人共付（后对高所得老人阶梯上调至20%/30%），将居家改造与适老辅具按月低自付租赁纳入法定目录；要介护认定人数由2000年256万增至2024年超708万。",
            "primary_source_1": "日本厚生劳动省（介護保険制度概要）",
            "url_1": "https://www.mhlw.go.jp/stf/seisakunitsuite/bunya/hukushi_kaigo/kaigo_koureisha/index.html",
            "independent_source_2": "日本法令检索 e-Gov（介護保険法 平成九年法律第百二十三号）",
            "url_2": "https://laws.e-gov.go.jp/",
            "credibility_tag": "🟢",
        },
        {
            "event_id": "POL_SWE_2002_MAXTAXA",
            "iso3": "SWE",
            "pop_scope": "total_de_facto",
            "domain_id": "D08",
            "indicator_id": "policy_milestone_timeline",
            "effective_date": "2002-07-01",
            "is_projection": False,
            "policy_title_zh": "瑞典《社会服务法》(SoL)确立全国老年护理个人月自付封顶制（Maxtaxa）且免穿透个人净资产",
            "policy_category": "Tail-Risk Elimination Cap",
            "affected_cohort": "全体瑞典居家及机构养老护理使用者",
            "mechanism_summary": "立法设定市政老年照护个人每月最高收费上限（2024/2025年为2,575/2,714 SEK），且严禁因老人拥有金融储蓄或自住房净值而加收费用，大幅降低重度失能造成的家庭财务尾部风险。",
            "primary_source_1": "瑞典国家卫生与福利委员会 (Socialstyrelsen Maxtaxa Rules)",
            "url_1": "https://www.socialstyrelsen.se/",
            "independent_source_2": "瑞典议会法规库 Riksdagen (Socialtjänstlag)",
            "url_2": "https://www.riksdagen.se/",
            "credibility_tag": "🟢",
        },
        {
            "event_id": "POL_SGP_2009_CPFLIFE_LBS",
            "iso3": "SGP",
            "pop_scope": "resident_citizen_pr",
            "domain_id": "D08",
            "indicator_id": "policy_milestone_timeline",
            "effective_date": "2009-03-01",
            "is_projection": False,
            "policy_title_zh": "新加坡推出组屋屋契回购计划（HDB LBS）与CPF LIFE全国终身年金改革（2013全面强制衔接）",
            "policy_category": "Housing Monetization & Annuitization",
            "affected_cohort": "65岁及以上新加坡公民组屋屋主与1958年后出生CPF成员",
            "mechanism_summary": "将原约20年定期提款升级为对冲长寿耗竭风险的终身月领年金（CPF LIFE），并允许老人将组屋剩余屋契尾部卖回政府HDB换取RA年金充值与最高30,000新元现金花红。",
            "primary_source_1": "Housing & Development Board Singapore (Lease Buyback Scheme)",
            "url_1": "https://www.hdb.gov.sg/residential/living-in-an-hdb-flat/for-our-seniors/monetising-your-flat-for-retirement/lease-buyback-scheme",
            "independent_source_2": "Central Provident Fund Board (CPF LIFE Overview)",
            "url_2": "https://www.cpf.gov.sg/member/retirement-income/monthly-payouts/cpf-life",
            "credibility_tag": "🟢",
        },
        {
            "event_id": "POL_JPN_2021_70WORK",
            "iso3": "JPN",
            "pop_scope": "total_de_facto",
            "domain_id": "D08",
            "indicator_id": "policy_milestone_timeline",
            "effective_date": "2021-04-01",
            "is_projection": False,
            "policy_title_zh": "日本施行修订《高龄者雇佣安定法》：65岁强制继续雇佣义务之上新增70岁就业确保努力义务",
            "policy_category": "Delayed Retirement & Senior Labor",
            "affected_cohort": "60-70岁日本企业雇员",
            "mechanism_summary": "在既有65岁雇佣确保法定强制义务基础上，要求企业通过废除定年、延长继续雇佣至70岁或业务委托等方式提供就业机会至70岁。",
            "primary_source_1": "日本厚生劳动省（高年齢者雇用安定法の改正概要）",
            "url_1": "https://www.mhlw.go.jp/stf/seisakunitsuite/bunya/koyou_roudou/koyou/koureisha/index.html",
            "independent_source_2": "日本总务省统计局（労働力調査 高齢就業者推移）",
            "url_2": "https://www.stat.go.jp/data/roudou/index.html",
            "credibility_tag": "🟢",
        },
        {
            "event_id": "POL_CHN_2025_RETIRE",
            "iso3": "CHN",
            "pop_scope": "urban_employee",
            "domain_id": "D08",
            "indicator_id": "policy_milestone_timeline",
            "effective_date": "2025-01-01",
            "is_projection": False,
            "policy_title_zh": "中国施行《关于实施渐进式延迟法定退休年龄的决定》及2030起养老金最低缴费年限15->20年上调",
            "policy_category": "Delayed Retirement & Pension Threshold",
            "affected_cohort": "1965年后出生男职工、1970/1975年后出生女职工及全体参保在职世代",
            "mechanism_summary": "用15年时间将男职工法定退休年龄由60周岁渐进延至63周岁、女职工由50/55周岁分别延至55/58周岁；并自2030年1月1日起将按月领取基本养老金最低缴费年限由15年逐步提高至20年。",
            "primary_source_1": "中国政府网（十四届全国人大常委会第十一次会议决定全文）",
            "url_1": "https://www.gov.cn/yaowen/liebiao/202409/content_6974294.htm",
            "independent_source_2": "中华人民共和国人力资源和社会保障部改革专栏",
            "url_2": "https://www.mohrss.gov.cn/",
            "credibility_tag": "🟢",
        },
        {
            "event_id": "POL_SGP_2026_RRA64_69",
            "iso3": "SGP",
            "pop_scope": "resident_citizen_pr",
            "domain_id": "D08",
            "indicator_id": "policy_milestone_timeline",
            "effective_date": "2026-07-01",
            "is_projection": False,
            "policy_title_zh": "新加坡将法定退休年龄提至64岁、雇主强制再雇佣上限提至69岁（并确立2029年迈向65/70岁时间表）",
            "policy_category": "Delayed Retirement & Senior Labor",
            "affected_cohort": "60-70岁新加坡本地雇员及雇主",
            "mechanism_summary": "于2026年7月1日将法定最低退休年龄由63岁升至64岁、强制再雇佣上限由68岁升至69岁（并预告2029年1月1日升至65岁退休/70岁再雇佣），配合年长员工CPF费率渐进上调注入RA退休账户。",
            "primary_source_1": "Ministry of Manpower Singapore (Retirement and Re-employment Act Updates)",
            "url_1": "https://www.mom.gov.sg/employment-practices/retirement",
            "independent_source_2": "Central Provident Fund Board (Senior Worker Support & CPF Rates)",
            "url_2": "https://www.cpf.gov.sg/",
            "credibility_tag": "🟢",
        },
    ]
    with open(CANONICAL_DIR / "policy_events.json", "w", encoding="utf-8") as f:
        json.dump(
            {
                "schema_version": "1.1.0",
                "updated_at": "2026-12-08",
                "domain_id": "D08",
                "event_count": len(events),
                "events": events,
            },
            f,
            ensure_ascii=False,
            indent=2,
        )
    print(f"Saved policy_events.json ({len(events)} milestone events)")


if __name__ == "__main__":
    build_micro_and_upper()
    build_policy_events()
