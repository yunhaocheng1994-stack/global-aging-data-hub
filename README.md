# Global & China Aging Society Data Hub (`global-aging-data-hub` · `v1.1.1`)

面向**中国老龄化社会**定量与制度研究、以**日本（超老龄化先行约 27 年的社会保险+介护险+空间极化样本）**与**新加坡（CPF 强制个人账户 + HDB 组屋屋契回购房产年金化 + 外佣照护缓冲样本）**为双核心参照物、覆盖全球 **15 个主要经济体三级非对称面板**的公开静态数据湖仓（Static Data Hub in Git & GitHub Pages）。

本仓库采用**「Git 纯文本 UTF-8 审计真值层（`data/canonical/`）→ GitHub Actions 六道门禁校验与动态编译 → GitHub Pages 免鉴权多态分发（CORS JSON API + 离线 JS Bundle + Apache Parquet）」**架构：Git 仓库零二进制产物膨胀，下游 AI Agent、前端看板（HTML/D3）、Python 与 DuckDB 均可**零密钥（Zero-Token）直连调用**。

---

## 1. 核心架构与四大防失真契约

1. **双层通用底座（`8+1` 域）**：
   - **底层（`D01`–`D08` 八大社会与宏观基础域）**：① 人口队列与生育寿命动力学；② 养老金三支柱与社保财政；③ 微观家庭收入/净资产（均值 vs 中位数原子分列）与消费迁移；④ 家庭拓扑与社会原子化；⑤ 健康预期寿命（`LE - HALE` 带病生存年数）、失能与照护基建；⑥ 高龄就业、移民/外佣缓冲与自动化；⑦ 宏观不变价购买力、利率/地产周期与空间极化；⑧ 法定养老/长护/延退改革事件轴与涉老治理。
   - **上层（`U01` 公开商业化与适老人机工程基准域）**：仅收录 **100% 公开**的市场照护薪资基准、政府适老改造/防诈补贴公开目录及住宅建筑/人机工程国家标准（**物理长度单位 100% 统一为毫米 `mm`**），严禁写入任何企业私有 BOM 报价或未公开商业机密。
2. **多口径双时间轴对齐（`year` + `tau_14pct` + `is_preferred_pop_scope`）**：
   - 历史实绩表（`1970–2025`，`is_projection=False`）与远期预测表（`2026E–2050E`，`is_projection=True`，强制打标 `⚠`）物理隔离。
   - 内置距跨入深度老龄社会（`65+ >= 14.0%`）拐点年的相对阶段年 **`tau_14pct = year - t14_anchor_year`**，以 `(iso3, pop_scope, year)` 为复合主键。筛选 **`is_preferred_pop_scope == True`** 可一键选中新加坡居民口径（`T_14 = 2019`）、中国国家统计局公报口径（`T_14 = 2021`）及日本等其余 13 国常住口径（如日本 `T_14 = 1994`），同时保留 WDI 全球统一 `total_de_facto` 口径供并排敏感性对照。
3. **人口分母受控枚举（`pop_scope` 防外劳稀释）**：
   - 严格区分 `total_de_facto`（含非居民外籍劳工的全口径总人口）、`total_de_facto_nbs`（中国统计局公报常住口径）、`resident_citizen_pr`（新加坡公民+PR 居民口径，**已接入 SingStat TableBuilder `M810011`/`M810091` 免密钥开放 API 覆盖 `1970–2025` 连续 56 年**）、`citizen_or_hukou`（纯公民或中国户籍口径）等 11 类受控枚举。例如 2025 年新加坡全口径 `65+` 仅 `14.21%`（被 `163.6 万`非居民外籍准证人口稀释），而真实居民口径达 **`18.78%`（约 `18.8%`）**、纯公民口径达 **`20.7%`**。
4. **不变价三轨金额体系与微观均值/中位数物理分列**：
   - 宏观货币锚点同步提供 **Track 1 本币真值**（当年价 `gdp_pcap_lcu` + 本币不变价 `gdp_pcap_lcu_const`）、**Track 2 无量纲比值**（`% of GDP`、相对美国购买力百分比 `gdp_pcap_ppp_rel_usa_pct`）及 **Track 3 跨国购买力与汇率轨**（**2021 不变价国际元 `gdp_pcap_ppp_const2021`**、当年价国际元 `gdp_pcap_ppp_intl`、现价汇率美元 `gdp_pcap_usd_fx`）。
   - 微观家庭财富分布强制拆分 `mean_value`、`median_value`、`mean_to_median_ratio` 与 `scale_unit`（如日本 60 岁代二人以上家庭金融资产均值 `2,026 万日元` vs 中位数 `700 万日元`，单身户均值 `1,468 万日元` vs 中位数 `210 万日元`），并附 `source_tier` 枚举（`official_stat_agency` / `academic_panel` / `industry_association`）便于计量脚本按信源级别一键过滤。

> [!NOTE]
> **三级事实可信度标识图例（`credibility_tag`）**
> - `🟢` **双独立域名权威源交叉核验**：具备两个不同注册主域名、无共同母源的官方统计机构/部委或高校微观面板 `https://` 出处。
> - `🟡` **单一官方/国际权威源或共享母源汇编**：如 WHO GHO 健康预期寿命 `HALE`（全球单一权威发布源）、央行 2019 城镇家庭资产专项调查，或底层共享 UN WPP 母源的 World Bank WDI 人口序列，诚实标注口径边界，不强凑伪双源。
> - `⚠` **远期预测序列或含预测外推项**：所有 `2026E–2050E` 预测记录及含远期预测年份的派生指标，严禁与历史实绩混算。

---

## 2. 仓库目录拓扑与 15 国三级非对称面板

### 2.1 目录结构说明

```text
global-aging-data-hub/
├── manifest.json                         # AI Agent 首跳路由清单 (< 20.0 KB, Git 追踪)
├── requirements.txt                      # Python 3.12+ 构建与校验依赖清单
├── schema/
│   ├── country_registry.json             # 15 国三级主面板 + FIN 微观归档国注册表
│   ├── indicator_catalog.json            # 8+1 域指标字典与 allowed_pop_scopes 受控枚举
│   └── datapackage.json                  # Frictionless Tabular Data Package (含主键与字段类型)
├── data/
│   ├── raw/seed_v1/                      # 仓内固化的脱敏 UTF-8 微观与商业模数种子表
│   └── canonical/                        # Git 唯一审计真值层 (6 张无 BOM UTF-8 CSV + 1 张政策 JSON)
├── etl/
│   ├── fetch_seed_apis.py                # World Bank WDI (含不变价PPP) + 2050E + WHO GHO + SingStat 56年居民API
│   └── migrate_and_curate_micro.py       # 微观原子化拆分、source_tier分类、均值/中位数映射与 U01 mm 基准生成
├── tools/
│   ├── build_dist.py                     # 编译 manifest.json, datapackage.json 与本地/Pages dist/
│   └── validate_repo.py                  # 六道自动化硬门禁 (GATE-01..06)
├── tests/
│   └── test_data_integrity.py            # 9 项端到端回归与 DuckDB Parquet SQL 联测套件
└── docs/
    └── 00_全球与中国老龄化社会数据规划总纲_v1.1.md
```

*(注：编译生成的 `dist/` 已列入 `.gitignore` 不占 Git 体积，由 `.github/workflows/validate-and-pages.yml` 自动构建并托管至 GitHub Pages。)*

### 2.2 15 国三级非对称样本池

| 层级 | 国家（ISO3） | 采集深度与对标定位 |
| :--- | :--- | :--- |
| **Tier 1｜核心穿透层（3 国）** | `CHN`（中国）、`JPN`（日本）、`SGP`（新加坡） | `8+1` 域全量覆盖 + 多人口分母并列（`is_preferred_pop_scope`）+ 分年龄资产均值/中位数 + 法定政策事件轴 + 公开 `mm` 人机工程基准 |
| **Tier 2｜发达体制代表层（9 国）** | `USA`、`GBR`、`AUS`（资本市场+移民/Super）｜`DEU`、`FRA`、`ITA`（欧陆社保/长护险母本）｜`SWE`、`DNK`（北欧普惠封顶与主动去储蓄）｜`KOR`（东亚超低生育与老年现金流贫困警钟） | 跨国标准 8 域长序列主面板 + 核心制度/户均独居/微观分布基准（微观表另归档保留 `FIN` 芬兰 3 条已核验记录） |
| **Tier 3｜新兴未富先老对照层（3 国）** | `THA`（泰国）、`BRA`（巴西）、`IND`（印度，2024 年刚跨过 `7%` 初级老龄门槛） | 宏观人口队列、生育率、抚养比、`LE/HALE` 与 2021 不变价 PPP 相对水位基线 |

---

## 3. 下游免密钥快速调用指南（AI Agent / 前端看板 / Pandas / DuckDB）

> **URL 基地址约定**：
> - **编译态接口（JSON API / JS Bundle / Parquet，无 `dist/` 前缀）**：`https://yunhaocheng1994-stack.github.io/global-aging-data-hub`
> - **Git 真值源（规范 CSV / Schema / 根 Manifest）**：`https://raw.githubusercontent.com/yunhaocheng1994-stack/global-aging-data-hub/main`

### A. AI Agent 低上下文路由协议
Agent 调用本仓时，**第一步仅读取 [`manifest.json`](./manifest.json)（约 `4.9 KB`）**，再按需请求单国或同阶段分片：
- 根路由总索引：`https://yunhaocheng1994-stack.github.io/global-aging-data-hub/api/v1/index.json`（或 Git Raw `/manifest.json`）
- 单国全景分片（如 `CHN` / `JPN` / `SGP`）：`https://yunhaocheng1994-stack.github.io/global-aging-data-hub/api/v1/countries/SGP.json`
- 15 国深度老龄化同阶段曲线（`-35 <= tau_14pct <= +60`）：`https://yunhaocheng1994-stack.github.io/global-aging-data-hub/api/v1/stage_aligned_tau14.json`

### B. 前端 HTML / D3 看板接入（CORS JSON 或单文件 JS Bundle）
```javascript
// 方式 1：通过 GitHub Pages 免鉴权 CORS 拉取同阶段对齐 JSON，并启用各经济体首选人口分母
const res = await fetch("https://yunhaocheng1994-stack.github.io/global-aging-data-hub/api/v1/stage_aligned_tau14.json");
const { rows } = await res.json();
const preferredRows = rows.filter((r) => r.is_preferred_pop_scope === true);

// 方式 2：静态页面直接挂载预编译 JS Bundle（含 milestones / stage_aligned_tau14 / who_hale / micro_benchmarks）
// <script src="https://yunhaocheng1994-stack.github.io/global-aging-data-hub/aging_bundle.js"></script>
// 读取全局变量 window.GLOBAL_AGING_HUB
```

### C. Python（Pandas）与 DuckDB SQL 直连 GitHub Pages Parquet
```python
import duckdb
import pandas as pd

PAGES_PQ = "https://yunhaocheng1994-stack.github.io/global-aging-data-hub/parquet"

# 1. Pandas 直接加载强类型 Parquet：对比中日新韩在跨入 14% 深度老龄门槛（tau_14pct == 0）当年的 2021 不变价 PPP 人均 GDP
df_hist = pd.read_parquet(f"{PAGES_PQ}/macro_historical_panel.parquet")
t14_snapshot = df_hist[
    (df_hist["iso3"].isin(["CHN", "JPN", "SGP", "KOR"]))
    & (df_hist["is_preferred_pop_scope"] == True)
    & (df_hist["tau_14pct"] == 0)
][["iso3", "pop_scope", "year", "pop_65plus_pct", "gdp_pcap_ppp_const2021", "gdp_pcap_ppp_rel_usa_pct"]]
print(t14_snapshot.sort_values("year"))

# 2. DuckDB SQL 跨表关联宏观面板与 WHO 60 岁带病生存年数（LE - HALE）
con = duckdb.connect()
con.execute("INSTALL httpfs; LOAD httpfs;")
sql = f"""
SELECT h.iso3, h.pop_scope, h.year, h.pop_65plus_pct,
       h.gdp_pcap_ppp_const2021, w.unhealthy_years_age60
FROM '{PAGES_PQ}/macro_historical_panel.parquet' h
JOIN '{PAGES_PQ}/who_hale_unhealthy_years.parquet' w
  ON h.iso3 = w.iso3 AND h.year = w.year
WHERE h.iso3 IN ('CHN', 'JPN', 'SGP')
  AND h.is_preferred_pop_scope = TRUE
  AND h.year = 2021
ORDER BY h.iso3;
"""
print(con.execute(sql).df())
```

---

## 4. 本地环境复现、编译与六道质量门禁

环境要求：**Python `3.12+`**（推荐 `3.12` 或 `3.13`）。

```bash
# 0. 安装依赖
pip install -r requirements.txt

# 1. 采集/增量更新 15 国 World Bank WDI (含2021不变价PPP) + 2050E 预测库 + WHO GHO (LE/HALE)
#    （加 --refresh-all 参数可强制从远端 API 全量重拉所有指标）
python etl/fetch_seed_apis.py

# 2. 从仓内种子 data/raw/seed_v1/ 重构 74 行原子微观基准表、政策事件轴与 U01 公开 mm 模数表
python etl/migrate_and_curate_micro.py

# 3. 编译根 manifest.json、schema/datapackage.json 及本地 dist/ (JSON API + aging_bundle.js + Parquet)
python tools/build_dist.py

# 4. 执行六道自动化质量门禁 (GATE-01..06) 与 9 项回归单元测试
python tools/validate_repo.py
python -m unittest discover -s tests -p "test_*.py" -v
```

完整架构设计权衡、领域缩略语词典、`8+1` 域七表主键契约及二/三期零决策补数规格详见 [`docs/00_全球与中国老龄化社会数据规划总纲_v1.1.md`](./docs/00_全球与中国老龄化社会数据规划总纲_v1.1.md)。

---

## 5. 开源许可与上游权威数据署名（License & Attribution）

- **代码与编译脚本（`etl/`, `tools/`, `tests/`）**：采用 `MIT License`。
- **标准化表结构、元数据字典与公开整理汇编（`schema/`, `manifest.json`, `docs/`）**：采用 `CC-BY-4.0` 知识共享署名许可。
- **上游统计数据权利声明**：各基础统计序列版权与解释权归属其原始发布机构——包括但不限于 World Bank（WDI / ICP, `CC-BY-4.0`）、UN DESA（*World Population Prospects*）、WHO（Global Health Observatory）、OECD、Eurostat、中国国家统计局/人社部/住建部、日本总务省统计局（`e-Stat`）/厚生劳动省/国立社会保障·人口问题研究所（IPSS）、新加坡统计局（SingStat）/人力部（MOM）/中央公积金局（CPF Board）/建屋发展局（HDB）及北京大学 CHARLS / CFPS 项目组。下游引用具体数值时请按表内 `primary_source_1` 与 `independent_source_2` 列同步标注原始权威出处。
