"""
etl/migrate_and_curate_micro.py
Migrates dual-source audited micro & institutional rows from the previous Aging Inflection Swarm (v1.0),
splits mean vs median columns per Node 3 distribution mandate, curates newly verified Tier-1 Singapore (SGP)
and Tier-2 South Korea (KOR) institutional benchmarks, builds Domain D08 policy_events.json,
and separates Upper Layer U01 public commercialization & R25 (mm) ergonomics benchmarks (zero corporate secrets).
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
CANONICAL_DIR = ROOT / "data" / "canonical"
CANONICAL_DIR.mkdir(parents=True, exist_ok=True)

SWARM_DIR = Path(r"c:/Users/admin/Desktop/工业设计管理流程/跨国老龄化与服务业拐点研究_v1.0/slices")
CSV_01 = SWARM_DIR / "01_aging_metrics.csv"
CSV_02 = SWARM_DIR / "02_service_inflection_metrics.csv"

COUNTRY_NAME_TO_ISO3 = {
    "China": "CHN",
    "Japan": "JPN",
    "Sweden": "SWE",
    "Denmark": "DNK",
    "Finland": "FIN",
    "Sweden / Denmark / Finland": "NORDIC_3",
    "China / Global": "CHN",
    "China / Japan": "CHN_JPN",
}


def parse_mean_median(val_str: str) -> tuple[float | None, float | None, float | None]:
    """Extract numeric mean_value, median_value, and skew ratio when string contains '均值 X / 中位数 Y'."""
    s = str(val_str)
    m_mean = re.search(r"均值\s*[>~]?\s*([0-9]+(?:\.[0-9]+)?)", s)
    m_med = re.search(r"中位数\s*[>~]?\s*([0-9]+(?:\.[0-9]+)?)", s)
    mean_v = float(m_mean.group(1)) if m_mean else None
    med_v = float(m_med.group(1)) if m_med else None
    ratio = round(mean_v / med_v, 2) if (mean_v and med_v and med_v > 0) else None
    return mean_v, med_v, ratio


def infer_domain_and_pop_scope(country_iso: str, cohort: str, cat: str) -> tuple[str, str]:
    c_low = f"{cohort} {cat}".lower()
    if "demographics" in c_low:
        dom = "D01"
    elif "pension" in c_low:
        dom = "D02"
    elif any(k in c_low for k in ["wealth", "consumption", "income", "mpc", "intergenerational"]):
        dom = "D03"
    elif any(k in c_low for k in ["家庭原子化", "household"]):
        dom = "D04"
    elif any(k in c_low for k in ["ltc", "welfare", "社会化照护"]):
        dom = "D05"
    elif any(k in c_low for k in ["labor", "cohort discontinuity", "就业", "农民工"]):
        dom = "D06"
    else:
        dom = "D07"

    if "城镇职工" in cohort:
        scope = "urban_employee"
    elif "城乡居民" in cohort:
        scope = "rural_or_resident_pension"
    elif "単身" in cohort:
        scope = "household_single"
    elif "二人以上" in cohort or "夫婦" in cohort or "世帯" in cohort or "家庭" in cohort:
        scope = "household_survey"
    else:
        scope = "total_de_facto"
    return dom, scope


def build_micro_and_upper() -> None:
    micro_rows: list[dict[str, Any]] = []
    upper_rows: list[dict[str, Any]] = []

    # 1. Migrate 01_aging_metrics.csv (rows 1..38 -> micro_institutional_benchmarks; rows 39..43 -> upper_commercial_ergonomics)
    if CSV_01.exists():
        df01 = pd.read_csv(CSV_01)
        for idx, r in df01.iterrows():
            cat = str(r["metric_category"]).strip()
            iso = COUNTRY_NAME_TO_ISO3.get(str(r["country"]).strip(), str(r["country"]).strip())
            cohort = str(r["cohort_or_age_group"]).strip()
            val_raw = str(r["value"]).strip()
            mean_v, med_v, skew_r = parse_mean_median(val_raw)

            if cat in ("Commercial Benchmark", "Hardware Ergonomics (R25)"):
                upper_rows.append({
                    "benchmark_id": f"U01_SWARM_{idx+1:02d}",
                    "domain_id": "U01",
                    "iso3_scope": iso,
                    "target_segment": cohort,
                    "metric_name": str(r["metric_name"]).strip(),
                    "category": cat,
                    "period": str(r["year_or_period"]).strip(),
                    "value_spec": val_raw,
                    "unit": str(r["unit"]).strip(),
                    "definition_and_scope": str(r["definition_and_scope"]).strip(),
                    "primary_source_1": str(r["primary_source_1"]).strip(),
                    "url_1": str(r["url_1"]).strip(),
                    "independent_source_2": str(r["independent_source_2"]).strip(),
                    "url_2": str(r["url_2"]).strip(),
                    "credibility_tag": str(r["credibility_tag"]).strip(),
                    "public_compliance_note": "100%公开标准/公开市场基准（零企业内部BOM机密）｜" + str(r["analytical_note"]).strip(),
                })
            else:
                dom, scope = infer_domain_and_pop_scope(iso, cohort, cat)
                is_proj = "2035E" in val_raw or "2035E" in str(r["year_or_period"])
                micro_rows.append({
                    "record_id": f"MIC_SW1_{idx+1:02d}",
                    "domain_id": dom,
                    "iso3": iso,
                    "pop_scope": scope,
                    "sub_tier_or_cohort": cohort,
                    "metric_name": str(r["metric_name"]).strip(),
                    "metric_category": cat,
                    "year_or_period": str(r["year_or_period"]).strip(),
                    "value_display": val_raw,
                    "mean_value": mean_v,
                    "median_value": med_v,
                    "mean_to_median_ratio": skew_r,
                    "unit": str(r["unit"]).strip(),
                    "is_projection": is_proj,
                    "definition_and_scope": str(r["definition_and_scope"]).strip(),
                    "primary_source_1": str(r["primary_source_1"]).strip(),
                    "url_1": str(r["url_1"]).strip(),
                    "independent_source_2": str(r["independent_source_2"]).strip(),
                    "url_2": str(r["url_2"]).strip(),
                    "credibility_tag": str(r["credibility_tag"]).strip(),
                    "analytical_note": str(r["analytical_note"]).strip(),
                })

    # 2. Migrate relevant social atomization, Baumol care inflation & residential mm clearances from 02_service_inflection_metrics.csv
    if CSV_02.exists():
        df02 = pd.read_csv(CSV_02)
        for idx, r in df02.iterrows():
            c_dom = str(r["country_or_domain"]).strip()
            cat = str(r["metric_category"]).strip()
            mname = str(r["metric_name"]).strip()
            if c_dom in ("CHN", "USA", "DEU", "GBR", "FRA", "JPN", "KOR"):
                if any(k in cat for k in ["家庭原子化", "外包型生活基础设施", "社会化照护", "鲍莫尔", "弹性劳动力", "内需消费率", "未富先服", "产业与就业", "服务业"]):
                    dom = "D04" if ("家庭" in cat or "基础设施" in cat) else ("D05" if "照护" in cat else ("D06" if "劳动力" in cat else "D07"))
                    micro_rows.append({
                        "record_id": f"MIC_SW2_{idx+1:02d}",
                        "domain_id": dom,
                        "iso3": c_dom,
                        "pop_scope": "household_survey" if "家庭" in cat else "total_de_facto",
                        "sub_tier_or_cohort": "National / Census Household",
                        "metric_name": mname,
                        "metric_category": cat,
                        "year_or_period": str(r["window_or_year"]).strip(),
                        "value_display": str(r["value"]).strip(),
                        "mean_value": None,
                        "median_value": None,
                        "mean_to_median_ratio": None,
                        "unit": str(r["unit"]).strip(),
                        "is_projection": False,
                        "definition_and_scope": str(r["definition_and_scope"]).strip(),
                        "primary_source_1": str(r["primary_source_1"]).strip(),
                        "url_1": str(r["url_1"]).strip(),
                        "independent_source_2": str(r["independent_source_2"]).strip(),
                        "url_2": str(r["url_2"]).strip(),
                        "credibility_tag": str(r["credibility_tag"]).strip(),
                        "analytical_note": str(r["analytical_note"]).strip(),
                    })
            elif c_dom == "ROBOTICS_HOME" and str(r["unit"]).strip() == "mm":
                # Public residential GB / Japanese Building Standard Act mm clearances (zero internal secrets)
                upper_rows.append({
                    "benchmark_id": f"U01_ARCH_{idx+1:02d}",
                    "domain_id": "U01",
                    "iso3_scope": "CHN_JPN_INTL",
                    "target_segment": "存量住宅建筑几何边界（GB 50096 / GB 55038-2025 / 日本建築基準法）",
                    "metric_name": mname,
                    "category": "Residential Architecture Standard (R25 mm)",
                    "period": str(r["window_or_year"]).strip(),
                    "value_spec": str(r["value"]).strip(),
                    "unit": "mm",
                    "definition_and_scope": str(r["definition_and_scope"]).strip(),
                    "primary_source_1": str(r["primary_source_1"]).strip(),
                    "url_1": str(r["url_1"]).strip(),
                    "independent_source_2": str(r["independent_source_2"]).strip(),
                    "url_2": str(r["url_2"]).strip(),
                    "credibility_tag": str(r["credibility_tag"]).strip(),
                    "public_compliance_note": "国家强制工程建设规范公开模数（强制mm单位，零企业机密）｜" + str(r["analytical_note"]).strip(),
                })

    # 3. Curate newly verified Tier-1 Singapore (SGP) & Tier-2 South Korea (KOR) institutional & denominator-split records
    new_curated_micro = [
        {
            "record_id": "MIC_SGP_01",
            "domain_id": "D01",
            "iso3": "SGP",
            "pop_scope": "denominator_tri_split",
            "sub_tier_or_cohort": "Total (6.11M) vs Residents (4.20M) vs Citizens (3.66M)",
            "metric_name": "新加坡三种人口分母口径下的65岁及以上老龄化率分野（外劳稀释实证）",
            "metric_category": "Denominator De-confounding",
            "year_or_period": "2024 / 2025 (As of June)",
            "value_display": "Total: 14.21% (2025 WB) | Residents (公民+PR): 18.0%->18.8% | Citizens (纯公民): 19.9%->20.7%",
            "mean_value": None,
            "median_value": None,
            "mean_to_median_ratio": None,
            "unit": "%",
            "is_projection": False,
            "definition_and_scope": "对比含163.6万非居民外籍准证人员的总人口（611.12万人）、居民人口（420.45万人）与纯公民人口（366.07万人，中位年龄43.7岁，80+公民14.5万人）的65+占比",
            "primary_source_1": "NPTD & SingStat (Population in Brief 2025 & Population Trends 2025)",
            "url_1": "https://www.population.gov.sg/media-centre/publications/population-in-brief/",
            "independent_source_2": "World Bank WDI (SGP: SP.POP.65UP.TO.ZS) & MOH Singapore",
            "url_2": "https://www.singstat.gov.sg/find-data/search-by-theme/population/population-and-population-structure/latest-data",
            "credibility_tag": "🟢",
            "analytical_note": "直接证实节点3核心预警：若误用WB全口径（14.21%）会误判新加坡比中国（15.9%）年轻；实则新加坡公民老龄化率（20.7%）已高出中国4.8个百分点并逼近21%超老龄线",
        },
        {
            "record_id": "MIC_SGP_02",
            "domain_id": "D01",
            "iso3": "SGP",
            "pop_scope": "resident_citizen_pr",
            "sub_tier_or_cohort": "Resident Females",
            "metric_name": "新加坡居民总和生育率（Resident TFR）跌破0.9历史极值",
            "metric_category": "Fertility Cliff",
            "year_or_period": "2024 / 2025",
            "value_display": "0.97 (2024) -> 0.87 (2025)",
            "mean_value": None,
            "median_value": None,
            "mean_to_median_ratio": None,
            "unit": "births_per_woman",
            "is_projection": False,
            "definition_and_scope": "新加坡常住居民（公民及永久居民）育龄妇女总和生育率",
            "primary_source_1": "Singapore Department of Statistics (SingStat Births and Fertility)",
            "url_1": "https://www.singstat.gov.sg/find-data/search-by-theme/population/births-and-fertility/latest-data",
            "independent_source_2": "National Population and Talent Division (NPTD Singapore)",
            "url_2": "https://www.population.gov.sg/",
            "credibility_tag": "🟢",
            "analytical_note": "华人文化圈高城市化、高居住与教育机会成本下的生育率探底样本（仅高于韩国），决定其内生老年抚养比长期恶化不可逆，高度依赖移民与延迟退休对冲",
        },
        {
            "record_id": "MIC_SGP_03",
            "domain_id": "D06",
            "iso3": "SGP",
            "pop_scope": "foreign_workforce_buffer",
            "sub_tier_or_cohort": "Work Permit - Migrant Domestic Workers (MDW) & Total Foreign Workforce",
            "metric_name": "新加坡外籍家庭佣工（MDW）与外籍总劳工存量（居家失能照护核心缓冲垫）",
            "metric_category": "Migrant Care Buffer",
            "year_or_period": "Dec 2024 / Dec 2025",
            "value_display": "MDW外佣: 301,600 -> 316,900 | 外籍总劳工: 1,576,500 -> 1,635,700",
            "mean_value": None,
            "median_value": None,
            "mean_to_median_ratio": None,
            "unit": "persons",
            "is_projection": False,
            "definition_and_scope": "新加坡人力部（MOM）核发有效工作准证中的住家外籍家庭佣工（MDW）人数及含EP/S Pass/Work Permit在内的总外籍劳动力规模",
            "primary_source_1": "Ministry of Manpower Singapore (Foreign Workforce Numbers)",
            "url_1": "https://www.mom.gov.sg/documents-and-publications/foreign-workforce-numbers",
            "independent_source_2": "Singapore Department of Statistics (Non-Resident Population Statistics)",
            "url_2": "https://www.singstat.gov.sg/",
            "credibility_tag": "🟢",
            "analytical_note": "核心混淆变量：31.69万住家外佣覆盖新加坡超五分之一居民家庭，以受控准证薪资替中产家庭承担了高龄父母居家看护与家务；中国一二线城市无此制度缓冲，直接推高住家护工至6000-9000元/月",
        },
        {
            "record_id": "MIC_SGP_04",
            "domain_id": "D06",
            "iso3": "SGP",
            "pop_scope": "resident_citizen_pr",
            "sub_tier_or_cohort": "Senior Workers (Ages 65-69 & Statutory RRA Ceilings)",
            "metric_name": "新加坡法定退休/强制再雇佣年龄上调（64/69->65/70）与65-69岁居民高就业率",
            "metric_category": "Senior Labor & Re-employment",
            "year_or_period": "2024-2026 (2029 Scheduled)",
            "value_display": "65-69岁就业率: 49.1% | 法定退休: 63->64岁(2026.7)->65岁(2029.1) | 强制再雇佣: 68->69岁(2026.7)->70岁(2029.1)",
            "mean_value": None,
            "median_value": None,
            "mean_to_median_ratio": None,
            "unit": "% / years",
            "is_projection": False,
            "definition_and_scope": "新加坡《退休与再雇佣法》(RRA)法定最低退休年龄与雇主必须提供再雇佣合同年龄上限，及MOM劳动力调查65-69岁居民就业率",
            "primary_source_1": "Ministry of Manpower Singapore (Retirement and Re-employment & Labour Force Report)",
            "url_1": "https://www.mom.gov.sg/employment-practices/retirement",
            "independent_source_2": "Central Provident Fund Board (Senior Worker CPF & Workfare Framework)",
            "url_2": "https://www.cpf.gov.sg/",
            "credibility_tag": "🟢",
            "analytical_note": "新加坡65-69岁居民就业率（49.1%）逼近日本（54.5%）而远超北欧（20%-31%），通过『立法禁止年龄解雇+雇主再雇佣义务+渐进补贴』把60-70岁转化为自食其力的准工作期",
        },
        {
            "record_id": "MIC_SGP_05",
            "domain_id": "D02",
            "iso3": "SGP",
            "pop_scope": "resident_citizen_pr",
            "sub_tier_or_cohort": "CPF Members by Age Bracket (<=55 to >70)",
            "metric_name": "新加坡中央公积金（CPF）分年龄段强制雇主+雇员总缴费率退坡阶梯（2026标准）",
            "metric_category": "Pension Pillars (Defined Contribution)",
            "year_or_period": "2026",
            "value_display": "<=55岁: 37% (雇主17%+雇员20%) | 55-60岁: 34% | 60-65岁: 25% | 65-70岁: 16.5% | >70岁: 12.5%",
            "mean_value": None,
            "median_value": None,
            "mean_to_median_ratio": None,
            "unit": "%_of_wage",
            "is_projection": False,
            "definition_and_scope": "月薪>750新元的新加坡公民及第三年起PR法定CPF总缴费率；55-65岁上调部分全额注入退休账户（RA）用于积累Full Retirement Sum并转入CPF LIFE终身年金；OECD指出新加坡无普惠非缴费型基础养老金底线，完全绑定个人生涯缴费与住房变现",
            "primary_source_1": "Central Provident Fund Board (CPF Contribution Rates 2026)",
            "url_1": "https://www.cpf.gov.sg/employer/employer-obligations/how-much-cpf-contributions-to-pay",
            "independent_source_2": "OECD Pensions at a Glance Asia/Pacific",
            "url_2": "https://www.oecd.org/en/topics/pensions.html",
            "credibility_tag": "🟢",
            "analytical_note": "对比中国城镇职工社保高固定费率导致大龄求职被企业嫌弃，新加坡在55岁后阶梯下调雇主费率（17%->16%->12.5%->9%->7.5%），显著降低了企业雇佣60-70岁老人的用工摩擦",
        },
        {
            "record_id": "MIC_SGP_06",
            "domain_id": "D03",
            "iso3": "SGP",
            "pop_scope": "resident_citizen_pr",
            "sub_tier_or_cohort": "HDB Elderly Flat Owners (65+)",
            "metric_name": "新加坡建屋局组屋屋契回购计划（HDB Lease Buyback Scheme）解锁房产净值转终身年金机制",
            "metric_category": "Housing Equity Monetization",
            "year_or_period": "2024-2026 Current Rule",
            "value_display": "保留至95岁屋契、尾部卖回HDB充入CPF LIFE | 政府现金花红: <=3房最高30,000 / 4房15,000 / >=5房7,500 | 户均额外提现上限100,000",
            "mean_value": None,
            "median_value": None,
            "mean_to_median_ratio": None,
            "unit": "SGD",
            "is_projection": False,
            "definition_and_scope": "年满65岁组屋屋主（家庭月入<=16,000新元）将剩余屋契尾部出售给政府HDB，所得优先补足CPF退休账户（RA）购买CPF LIFE终身月领年金，达标获7,500-30,000新元政府现金补贴且无需搬离原居所",
            "primary_source_1": "Housing & Development Board Singapore (Lease Buyback Scheme Official Guide)",
            "url_1": "https://www.hdb.gov.sg/residential/living-in-an-hdb-flat/for-our-seniors/monetising-your-flat-for-retirement/lease-buyback-scheme",
            "independent_source_2": "Central Provident Fund Board (CPF LIFE & Housing Monetization)",
            "url_2": "https://www.cpf.gov.sg/",
            "credibility_tag": "🟢",
            "analytical_note": "中国城镇一二线老人破解『房产占净财富60%-70%纸面富贵但缺现金流』最值得深入拆解的制度参照物：以国家信用做庄收购70年产权尾部，消除商业反向抵押贷款（以房养老）的定价信任死结",
        },
        {
            "record_id": "MIC_KOR_01",
            "domain_id": "D02",
            "iso3": "KOR",
            "pop_scope": "total_de_facto",
            "sub_tier_or_cohort": "66+ Elderly & Full-career Average Earner",
            "metric_name": "韩国66岁及以上人口相对收入贫困率与国民年金净替代率（OECD极端警钟样本）",
            "metric_category": "Old-Age Poverty & Replacement",
            "year_or_period": "2022-2024 (OECD PAG)",
            "value_display": "66+相对收入贫困率: ~40% (OECD均值14.8%的2.7倍，高居OECD第一) | 全生涯均薪净替代率: ~39%",
            "mean_value": None,
            "median_value": None,
            "mean_to_median_ratio": None,
            "unit": "%",
            "is_projection": False,
            "definition_and_scope": "可支配收入低于全人口中位等值可支配收入50%的66岁以上老年人口占比，及全生涯平均工资劳动者法定养老金净替代率",
            "primary_source_1": "OECD Pensions at a Glance (Income Poverty in Old Age & Net Replacement Rates)",
            "url_1": "https://www.oecd.org/en/publications/oecd-pensions-at-a-glance_19991363.html",
            "independent_source_2": "Statistics Korea (KOSTAT Survey of Household Finances and Living Conditions)",
            "url_2": "https://kostat.go.kr/anse/",
            "credibility_tag": "🟢",
            "analytical_note": "韩国1988年才建立国民年金且1999年才扩面至全民，叠加传统子女赡养迅速瓦解与资产锁死房产，导致首批无充足年金老人陷入OECD最严重现金流贫困——直接预警中国2亿灵活就业与1.8亿居保群体未来风险",
        },
    ]
    micro_rows.extend(new_curated_micro)

    # 4. Add Singapore & Japan public municipal/HDB elder-retrofit subsidy benchmarks to Upper Layer U01
    upper_rows.extend([
        {
            "benchmark_id": "U01_SGP_EASE",
            "domain_id": "U01",
            "iso3_scope": "SGP",
            "target_segment": "65+ (或60-64需ADL协助) 新加坡公民组屋家庭",
            "metric_name": "新加坡建屋局乐龄易计划（HDB EASE）居家防跌倒适老化改造高达95%政府补贴机制",
            "category": "Public Subsidy Catalog",
            "period": "2024-2026 Current",
            "value_spec": "政府补贴高达87.5%-95%（公民家庭自付仅约5%-12.5%，涵盖卫浴防滑地面处理、扶手与坡道消除门槛）",
            "unit": "%_subsidy",
            "definition_and_scope": "HDB Enhancement for Active Seniors (EASE / EASE 2.0) 针对组屋老年住户的防跌倒扶手、防滑地砖涂层、轮椅坡道与折叠淋浴座椅直接补贴项目",
            "primary_source_1": "Housing & Development Board Singapore (EASE Official Portal)",
            "url_1": "https://www.hdb.gov.sg/residential/living-in-an-hdb-flat/for-our-seniors/ease",
            "independent_source_2": "Ministry of Health / Agency for Integrated Care Singapore (AIC)",
            "url_2": "https://www.aic.sg/",
            "credibility_tag": "🟢",
            "public_compliance_note": "100%官方公开政策基准（零企业机密）｜证明高密度公寓老龄社会最有效的前端防失能手段是政府直接补贴低客单价卫浴防跌倒改造，提前拦截髋部骨折入院支出",
        },
        {
            "benchmark_id": "U01_JPN_BOHAN",
            "domain_id": "U01",
            "iso3_scope": "JPN",
            "target_segment": "65+ / 70+ 日本地方自治体高龄住户",
            "metric_name": "日本市区町村高龄者特殊诈欺对策（自动通话录音/防犯电话机）购置财政补助区间",
            "category": "Public Subsidy Catalog",
            "period": "2024-2026 Current",
            "value_spec": "5,000 ~ 10,000 (部分自治体补购置费1/2至2/3上限1万日元)",
            "unit": "JPY_per_unit",
            "definition_and_scope": "日本东京都及各地方市区町村针对65岁或70岁以上高龄者家庭加装带警告语音与自动防诈识别功能固定电话外设的公开财政补贴标准",
            "primary_source_1": "日本警察厅《令和6年における特殊詐欺の認知・検挙状況》及防犯机能付电话推广专栏",
            "url_1": "https://www.npa.go.jp/bureau/safetylife/sos47/",
            "independent_source_2": "东京都生活文化体育局都民安全推进部（高龄者防犯电话补助制度公开汇总）",
            "url_2": "https://www.bouhan.metro.tokyo.lg.jp/",
            "credibility_tag": "🟢",
            "public_compliance_note": "100%官方公开补贴目录基准（零企业机密）｜揭示面向极度惜金的日本中位储蓄老人，硬件出海最佳切口是卡入自治体5,000-10,000日元补贴目录把个人净自付压至零门槛附近",
        },
    ])

    df_micro = pd.DataFrame(micro_rows)
    df_upper = pd.DataFrame(upper_rows)
    df_micro.to_csv(CANONICAL_DIR / "micro_institutional_benchmarks.csv", index=False, encoding="utf-8-sig")
    df_upper.to_csv(CANONICAL_DIR / "upper_commercial_ergonomics.csv", index=False, encoding="utf-8-sig")
    print(f"Saved micro_institutional_benchmarks.csv ({len(df_micro)} rows) & upper_commercial_ergonomics.csv ({len(df_upper)} rows)")


def build_policy_events() -> None:
    events = [
        {
            "event_id": "POL_DEU_1995_LTC",
            "iso3": "DEU",
            "domain_id": "D08",
            "effective_date": "1995-01-01",
            "policy_title_zh": "德国施行全民强制《社会长期护理保险法》（Pflegeversicherung，SGB XI）",
            "policy_category": "Long-Term Care Insurance",
            "affected_cohort": "全体法定/私营医保参保人",
            "mechanism_summary": "全球首个独立于医保之外的俾斯麦式强制社会长期护理保险（雇主雇员共担缴费，支持居家现金津贴或实物专业照护），成为日本2000年介护保险与中国长护险试点的制度母本。",
            "primary_source_1": "Federal Ministry of Health Germany (BMG Long-Term Care Insurance)",
            "url_1": "https://www.bundesgesundheitsministerium.de/en/",
            "independent_source_2": "OECD Health at a Glance (LTC Financing Architecture)",
            "url_2": "https://www.oecd.org/en/topics/health.html",
            "credibility_tag": "🟢",
        },
        {
            "event_id": "POL_JPN_2000_KAIGO",
            "iso3": "JPN",
            "domain_id": "D08",
            "effective_date": "2000-04-01",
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
            "domain_id": "D08",
            "effective_date": "2002-07-01",
            "policy_title_zh": "瑞典《社会服务法》(SoL)确立全国老年护理个人月自付封顶制（Maxtaxa）且免穿透个人净资产",
            "policy_category": "Tail-Risk Elimination Cap",
            "affected_cohort": "全体瑞典居家及机构养老护理使用者",
            "mechanism_summary": "立法锁死市政老年照护个人每月最高收费上限（随价格基数动态调整，2024/2025年为2,575/2,714 SEK，约合人民币1,800元/月），且严禁因老人拥有金融储蓄或自住房净值而加收费用，从制度上消灭失能破产尾部风险。",
            "primary_source_1": "瑞典国家卫生与福利委员会 (Socialstyrelsen Maxtaxa Rules)",
            "url_1": "https://www.socialstyrelsen.se/",
            "independent_source_2": "瑞典议会法规库 Riksdagen (Socialtjänstlag)",
            "url_2": "https://www.riksdagen.se/",
            "credibility_tag": "🟢",
        },
        {
            "event_id": "POL_SGP_2009_CPFLIFE_LBS",
            "iso3": "SGP",
            "domain_id": "D08",
            "effective_date": "2009-03-01",
            "policy_title_zh": "新加坡推出组屋屋契回购计划（HDB LBS）与CPF LIFE全国终身年金改革（2013全面强制衔接）",
            "policy_category": "Housing Monetization & Annuitization",
            "affected_cohort": "65岁及以上新加坡公民组屋屋主与1958年后出生CPF成员",
            "mechanism_summary": "将原有的约20年定期提款（Minimum Sum Scheme）升级为对冲长寿耗竭风险的终身月领年金（CPF LIFE），并允许老人将组屋剩余屋契尾部卖回政府HDB换取RA年金充值与最高30,000新元现金花红，打通『以公屋产权尾部换终身现金流』闭环。",
            "primary_source_1": "Housing & Development Board Singapore (Lease Buyback Scheme)",
            "url_1": "https://www.hdb.gov.sg/residential/living-in-an-hdb-flat/for-our-seniors/monetising-your-flat-for-retirement/lease-buyback-scheme",
            "independent_source_2": "Central Provident Fund Board (CPF LIFE Overview)",
            "url_2": "https://www.cpf.gov.sg/member/retirement-income/monthly-payouts/cpf-life",
            "credibility_tag": "🟢",
        },
        {
            "event_id": "POL_JPN_2021_70WORK",
            "iso3": "JPN",
            "domain_id": "D08",
            "effective_date": "2021-04-01",
            "policy_title_zh": "日本施行修订《高龄者雇佣安定法》：65岁强制继续雇佣义务之上新增70岁就业确保努力义务",
            "policy_category": "Delayed Retirement & Senior Labor",
            "affected_cohort": "60-70岁日本企业雇员",
            "mechanism_summary": "在既有65岁雇佣确保法定强制义务基础上，要求企业通过废除定年、延长继续雇佣至70岁或业务委托等方式提供就业机会至70岁，推动日本65-69岁就业率升至54.5%、70-74岁升至36.2%。",
            "primary_source_1": "日本厚生劳动省（高年齢者雇用安定法の改正概要）",
            "url_1": "https://www.mhlw.go.jp/stf/seisakunitsuite/bunya/koyou_roudou/koyou/koureisha/index.html",
            "independent_source_2": "日本总务省统计局（労働力調査 高齢就業者推移）",
            "url_2": "https://www.stat.go.jp/data/roudou/index.html",
            "credibility_tag": "🟢",
        },
        {
            "event_id": "POL_CHN_2025_RETIRE",
            "iso3": "CHN",
            "domain_id": "D08",
            "effective_date": "2025-01-01",
            "policy_title_zh": "中国施行《关于实施渐进式延迟法定退休年龄的决定》及2030起养老金最低缴费年限15->20年上调",
            "policy_category": "Delayed Retirement & Pension Threshold",
            "affected_cohort": "1965年后出生男职工、1970/1975年后出生女职工及全体参保在职世代",
            "mechanism_summary": "用15年时间将男职工法定退休年龄由60周岁渐进延至63周岁、女职工由50/55周岁分别延至55/58周岁；并自2030年1月1日起将按月领取基本养老金最低缴费年限由15年逐步提高至20年，正式终结1955-1965队列早退低门槛制度红利单峰。",
            "primary_source_1": "中国政府网（十四届全国人大常委会第十一次会议决定全文）",
            "url_1": "https://www.gov.cn/yaowen/liebiao/202409/content_6974294.htm",
            "independent_source_2": "中华人民共和国人力资源和社会保障部改革专栏",
            "url_2": "https://www.mohrss.gov.cn/",
            "credibility_tag": "🟢",
        },
        {
            "event_id": "POL_SGP_2026_RRA64_69",
            "iso3": "SGP",
            "domain_id": "D08",
            "effective_date": "2026-07-01",
            "policy_title_zh": "新加坡将法定退休年龄提至64岁、雇主强制再雇佣上限提至69岁（并锁死2029年迈向65/70岁）",
            "policy_category": "Delayed Retirement & Senior Labor",
            "affected_cohort": "60-70岁新加坡本地雇员及雇主",
            "mechanism_summary": "按劳资政三方共识于2026年7月1日将法定最低退休年龄由63岁升至64岁、强制再雇佣年龄上限由68岁升至69岁（同时预告2029年1月1日提前达标65岁退休/70岁再雇佣），同步配合年长员工CPF费率渐进上调注入RA退休账户。",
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
                "schema_version": "1.0.0",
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
