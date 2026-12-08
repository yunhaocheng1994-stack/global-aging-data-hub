# Global & China Aging Society Data Hub (`global-aging-data-hub`)

面向**中国老龄化社会**深度研究、以**日本（超老龄化先行终局与介护险样本）**与**新加坡（CPF 强制个人账户 + HDB 组屋屋契回购房产年金化 + 外佣缓冲样本）**为双核心参照物、覆盖全球 **15 个主要国家三级非对称面板**的静态湖仓（Static Data Hub in Git）。

本仓库采用**「单一 CSV/JSON 审计真值层 → 自动编译多态静态接口（JSON API + 离线 JS Bundle + Parquet）」**的无后端架构，支持 AI Agent、纯前端可视化看板（HTML/D3）、Python 与 DuckDB **零密钥（Zero-Token）直连调用**。

---

## 1. 核心架构与四大防失真铁律

1. **双层通用底座（8+1 域）**：
   - **底层（`D01`–`D08` 八大社会与宏观基础域）**：① 人口队列与生育寿命动力学；② 养老金三支柱与社保财政；③ 微观家庭收入/净资产（均值 vs 中位数分列）/消费迁移；④ 家庭拓扑与社会原子化；⑤ 健康寿命（`LE - HALE` 带病生存期）、失能认知症与照护基建；⑥ 高龄就业、移民/外劳缓冲与自动化；⑦ 宏观利率/地产周期与城乡空间极化；⑧ 关键制度改革事件轴与涉老社会治理。
   - **上层（`U01` 公开商业化与适老人机工程基准域）**：仅收录 **100% 公开**的市场照护价格基准、政府适老改造/防诈补贴公开目录及住宅建筑/人机工程国家标准（**物理尺寸 100% 强制统一为毫米 `mm`**），严禁写入任何企业内部私有 BOM 报价或未公开商业机密。
2. **双时间轴同阶段对齐（`year` + `tau_14pct`）**：
   - 除自然年 `year`（`1970–2025` 历史实绩与 `2026E–2050E` 物理隔离预测表）外，内置**距跨入深度老龄社会（`65+ >= 14%`）拐点年的相对偏移年数 `tau_14pct = year - T_14pct`**（如日本 `T_14pct = 1994`、新加坡居民口径 `T_14pct = 2019`、中国统计局口径 `T_14pct = 2021`），一键消除跨国相差 20–30 年的阶段错位。
3. **人口分母显式拆离（`pop_scope` 防稀释）**：
   - 严格区分 `total_de_facto`（含外籍准证劳工的全口径总人口）、`resident_citizen_pr`（新加坡公民+PR 居民口径）、`citizen_or_hukou`（纯公民或中国户籍口径）、`urban_employee` / `rural_or_resident_pension`。例如 2025 年新加坡全口径 `65+` 仅 `14.21%`（被 163.6 万外籍劳工稀释），而居民口径达 `18.8%`、纯公民口径达 `20.7%`。
4. **金额三轨并存与均值/中位数物理分列**：
   - 宏观收入与货币锚点同步保存 `LCU`（原始本币）、`无量纲比值`（`% of GDP` / 相对同期美国 PPP 人均 GDP 水位 `%`）及 `PPP 国际元 / 现价汇率 USD`；微观家庭财富分布强制拆分 `mean_value`、`median_value` 与 `mean_to_median_ratio`。

---

## 2. 15 国三级非对称样本池

| 层级 | 国家（ISO3） | 采集深度与对标定位 |
| :--- | :--- | :--- |
| **Tier 1｜核心穿透层（3 国）** | `CHN`（中国）、`JPN`（日本）、`SGP`（新加坡） | 8 大底层域全量覆盖 + 分年龄均值/中位数 + 城乡/居民/制度子层拆解 + 法定政策事件轴 + 上层公开人机基准 |
| **Tier 2｜发达体制代表层（9 国）** | `USA`、`GBR`、`AUS`（市场+移民/Super）｜`DEU`、`FRA`、`ITA`（欧陆社保/长护险母本）｜`SWE`、`DNK`（北欧普惠封顶）｜`KOR`（东亚超低生育与老年贫困警钟） | 跨国标准 8 域时间序列主面板 + 核心制度与微观基准（另在微观表中归档保留 `FIN` 芬兰已审计行） |
| **Tier 3｜新兴未富先老对照层（3 国）** | `THA`（泰国）、`BRA`（巴西）、`IND`（印度） | 宏观人口队列、生育率、抚养比、`LE/HALE` 与相对人均 GDP 水位基线 |

---

## 3. 下游快速调用指南（AI Agent / 前端看板 / Python / DuckDB）

### A. AI Agent 零上下文膨胀路由协议
任何 Agent 调用本仓时，**第一步仅读取根目录 `manifest.json`（`< 10 KB`）**，按需拉取单国或同阶段分片，切勿一次性盲扫全部 CSV：
- 路由总索引：`https://raw.githubusercontent.com/yunhaocheng1994-stack/global-aging-data-hub/main/manifest.json`
- 单国全貌包（如新加坡 `SGP`）：`dist/api/v1/countries/SGP.json`
- 同阶段（`-25 <= tau_14pct <= +35`）跨国叠合包：`dist/api/v1/stage_aligned_tau14.json`

### B. 前端 HTML / D3 看板接入（免 Token CORS JSON 或离线 JS Bundle）
```javascript
// 方式 1：通过 GitHub Pages / Raw 免鉴权拉取同阶段对齐 JSON
const res = await fetch("https://yunhaocheng1994-stack.github.io/global-aging-data-hub/api/v1/stage_aligned_tau14.json");
const { rows } = await res.json();

// 方式 2：离线/本地无跨域内联加载 dist/aging_bundle.js
// <script src="./dist/aging_bundle.js"></script>
// 直接读取 window.GLOBAL_AGING_HUB.milestones / stage_aligned_tau14 / micro_benchmarks
```

### C. Python / Pandas / DuckDB 毫秒级 Parquet 直连
```python
import pandas as pd

BASE = "https://raw.githubusercontent.com/yunhaocheng1994-stack/global-aging-data-hub/main/dist/parquet"
df_hist = pd.read_parquet(f"{BASE}/macro_historical_panel.parquet")
df_hale = pd.read_parquet(f"{BASE}/who_hale_unhealthy_years.parquet")
df_micro = pd.read_parquet(f"{BASE}/micro_institutional_benchmarks.parquet")

# 示例：对比中日新韩在跨入深度老龄化拐点（tau_14pct == 0）当年的人均PPP相对美国水位
print(df_hist[(df_hist["iso3"].isin(["CHN", "JPN", "SGP", "KOR"])) & (df_hist["tau_14pct"] == 0)][
    ["iso3", "year", "pop_65plus_pct", "gdp_pcap_ppp_rel_usa_pct", "hh_final_consumption_pct_gdp"]
])
```

---

## 4. 本地复现、构建与质量门禁

```bash
# 1. 重新拉取 15 国 World Bank WDI + 2050E 预测库 + WHO GHO (LE/HALE) 官方开放 API
python etl/fetch_seed_apis.py

# 2. 重新归一化微观审计表、新加坡/韩国制度基准、政策事件表与 U01 公开人机模数
python etl/migrate_and_curate_micro.py

# 3. 编译 dist/ 静态 JSON API、aging_bundle.js、Parquet 与根目录 manifest.json
python tools/build_dist.py

# 4. 运行数据完整性、预测值隔离、R25 毫米单位与公开仓保密红线门禁测试
python tools/validate_repo.py
python -m unittest discover -s tests -p "test_*.py" -v
```

完整数据规划蓝图、8+1 域字段字典及二/三期统计年鉴补数 SOP 详见 [`docs/00_全球与中国老龄化社会数据规划总纲_v1.0.md`](./docs/00_全球与中国老龄化社会数据规划总纲_v1.0.md)。
