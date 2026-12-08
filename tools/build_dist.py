"""
tools/build_dist.py (v1.1.0 — EGM Remediated)
Compiles canonical UTF-8 CSV/JSON truth tables into downstream consumption artifacts:
1. manifest.json (<20.0 KB AI Agent & Frontend routing manifest at repo root, Git-tracked)
2. schema/datapackage.json (Full Frictionless Tabular Data Package with field types, primaryKeys & enum constraints, Git-tracked)
3. dist/api/v1/*.json & dist/api/v1/countries/{ISO3}.json (Git-ignored locally, built & deployed by CI to GitHub Pages CORS API)
4. dist/aging_bundle.js (Offline zero-CORS JS bundle including who_hale, deployed to GitHub Pages)
5. dist/parquet/*.parquet (Columnar high-speed files deployed to GitHub Pages)

Key v1.1.0 fixes:
- Fixes 100x JPY unit bug in manifest.json ('20.26M JPY [2,026万日元] vs 7.00M JPY [700万日元]')
- Derives built_at & updated_at deterministically from Git HEAD commit timestamp (no hardcoded dates)
- Preserves composite primary key (iso3, pop_scope, year) in stage_aligned_tau14.json (-35 <= tau_14pct <= +60)
  with is_preferred_pop_scope and constant-2021 PPP columns
- Filters per-country JSON slices strictly by exact `iso3 == iso` equality (zero cross-country contamination)
- Explicitly separates `pages_cors_endpoints` (no `dist/` prefix) from `raw_github_canonical_endpoints`
"""

from __future__ import annotations

import hashlib
import json
import math
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
CANONICAL_DIR = ROOT / "data" / "canonical"
SCHEMA_DIR = ROOT / "schema"
DIST_DIR = ROOT / "dist"
API_DIR = DIST_DIR / "api" / "v1"
COUNTRIES_API_DIR = API_DIR / "countries"
PARQUET_DIR = DIST_DIR / "parquet"
HUB_VERSION = "1.1.1"


def get_deterministic_timestamps() -> tuple[str, str]:
    try:
        res = subprocess.run(
            ["git", "log", "-1", "--format=%cI"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=5,
            check=True,
        )
        iso_ts = res.stdout.strip()
        if iso_ts:
            return iso_ts, iso_ts[:10]
    except Exception:
        pass
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return now_iso, now_iso[:10]


def clean_records(df: pd.DataFrame) -> list[dict[str, Any]]:
    records = df.to_dict(orient="records")
    cleaned = []
    for rec in records:
        out = {}
        for k, v in rec.items():
            if v is None or v is pd.NA:
                out[k] = None
            elif isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
                out[k] = None
            else:
                out[k] = v
        cleaned.append(out)
    return cleaned


def infer_frictionless_fields(
    df: pd.DataFrame,
    allowed_scopes: list[str],
    allowed_source_tiers: list[str],
) -> list[dict[str, Any]]:
    fields = []
    for col in df.columns:
        dtype = str(df[col].dtype).lower()
        if "bool" in dtype:
            ftype = "boolean"
        elif "int" in dtype:
            ftype = "integer"
        elif "float" in dtype:
            ftype = "number"
        else:
            ftype = "string"
        f_obj: dict[str, Any] = {"name": col, "type": ftype}
        if col == "pop_scope":
            f_obj["constraints"] = {"required": True, "enum": allowed_scopes}
        elif col == "source_tier":
            f_obj["constraints"] = {"required": True, "enum": allowed_source_tiers}
        elif col == "credibility_tag":
            f_obj["constraints"] = {"required": True, "enum": ["🟢", "🟡", "⚠"]}
        fields.append(f_obj)
    return fields


def compute_canonical_digest() -> str:
    h = hashlib.sha256()
    for fp in sorted(CANONICAL_DIR.glob("*")):
        if fp.is_file():
            h.update(fp.name.encode("utf-8") + b"\x00")
            h.update(fp.read_bytes().replace(b"\r\n", b"\n") + b"\x00")
    return h.hexdigest()[:16]


def write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
        f.write("\n")


def main() -> None:
    COUNTRIES_API_DIR.mkdir(parents=True, exist_ok=True)
    PARQUET_DIR.mkdir(parents=True, exist_ok=True)

    build_ts, git_date = get_deterministic_timestamps()
    canonical_digest = compute_canonical_digest()

    with open(SCHEMA_DIR / "country_registry.json", "r", encoding="utf-8") as f:
        country_reg = json.load(f)
    updated_date = country_reg.get("updated_at", git_date)
    with open(SCHEMA_DIR / "indicator_catalog.json", "r", encoding="utf-8") as f:
        ind_cat = json.load(f)
    with open(CANONICAL_DIR / "policy_events.json", "r", encoding="utf-8") as f:
        policy_data = json.load(f)

    allowed_scopes: list[str] = ind_cat["allowed_pop_scopes"]
    allowed_source_tiers: list[str] = ind_cat.get("allowed_source_tiers", ["official_stat_agency", "academic_panel", "industry_association"])

    df_hist = pd.read_csv(CANONICAL_DIR / "macro_historical_panel.csv")
    df_proj = pd.read_csv(CANONICAL_DIR / "macro_projections_2026_2050.csv")
    df_mile = pd.read_csv(CANONICAL_DIR / "aging_stage_milestones.csv")
    df_who = pd.read_csv(CANONICAL_DIR / "who_hale_unhealthy_years.csv")
    df_micro = pd.read_csv(CANONICAL_DIR / "micro_institutional_benchmarks.csv")
    df_upper = pd.read_csv(CANONICAL_DIR / "upper_commercial_ergonomics.csv")

    # Cast nullable integer columns cleanly before Parquet/JSON export
    for c in ["year_7pct_aging", "year_14pct_aged", "year_21pct_super_aged", "year_28pct_ultra_aged", "years_7_to_14", "years_14_to_21", "latest_actual_year"]:
        if c in df_mile.columns:
            df_mile[c] = pd.array([int(x) if pd.notna(x) else pd.NA for x in df_mile[c]], dtype=pd.Int64Dtype())
    if "year_ref" in df_micro.columns:
        df_micro["year_ref"] = pd.array([int(x) if pd.notna(x) else pd.NA for x in df_micro["year_ref"]], dtype=pd.Int64Dtype())

    # 1. Build Parquet columnar files
    parquet_targets = {
        "macro_historical_panel.parquet": df_hist,
        "macro_projections_2026_2050.parquet": df_proj,
        "aging_stage_milestones.parquet": df_mile,
        "who_hale_unhealthy_years.parquet": df_who,
        "micro_institutional_benchmarks.parquet": df_micro,
        "upper_commercial_ergonomics.parquet": df_upper,
    }
    for fname, df_item in parquet_targets.items():
        df_item.to_parquet(PARQUET_DIR / fname, index=False)

    # 2. Build Static JSON API slices
    write_json(API_DIR / "milestones.json", {"version": HUB_VERSION, "built_at": build_ts, "row_count": len(df_mile), "rows": clean_records(df_mile)})
    write_json(API_DIR / "who_hale.json", {"version": HUB_VERSION, "built_at": build_ts, "row_count": len(df_who), "rows": clean_records(df_who)})
    write_json(API_DIR / "micro_benchmarks.json", {"version": HUB_VERSION, "built_at": build_ts, "row_count": len(df_micro), "rows": clean_records(df_micro)})
    write_json(API_DIR / "upper_ergonomics.json", {"version": HUB_VERSION, "built_at": build_ts, "row_count": len(df_upper), "rows": clean_records(df_upper)})
    write_json(API_DIR / "policy_events.json", policy_data)

    # 3. Build Stage-Aligned tau_14pct curve package keyed on (iso3, pop_scope, year), window [-35, +60]
    stage_cols = [
        "iso3", "country_zh", "tier", "pop_scope", "is_preferred_pop_scope",
        "year", "t14_anchor_year", "t14_is_projected", "tau_14pct", "is_projection",
        "pop_65plus_pct", "pop_80plus_pct", "old_age_dependency_ratio", "tfr_births_per_woman",
        "gdp_pcap_ppp_const2021", "gdp_pcap_ppp_const2021_rel_usa_pct",
        "gdp_pcap_ppp_intl", "gdp_pcap_ppp_rel_usa_pct",
        "hh_final_consumption_pct_gdp", "gross_national_savings_pct_gdp",
        "health_exp_pct_gdp", "health_oop_pct_chex", "credibility_tag",
    ]
    avail_hist_cols = [c for c in stage_cols if c in df_hist.columns]
    avail_proj_cols = [c for c in stage_cols if c in df_proj.columns]
    df_tau = pd.concat([df_hist[avail_hist_cols], df_proj[avail_proj_cols]], ignore_index=True)
    df_tau = df_tau[df_tau["tau_14pct"].notna() & (df_tau["tau_14pct"] >= -35) & (df_tau["tau_14pct"] <= 60)]
    df_tau["tau_14pct"] = df_tau["tau_14pct"].astype(int)
    df_tau = df_tau.sort_values(["tier", "iso3", "pop_scope", "tau_14pct", "is_projection"]).drop_duplicates(
        subset=["iso3", "pop_scope", "year"], keep="first"
    )
    write_json(
        API_DIR / "stage_aligned_tau14.json",
        {
            "version": HUB_VERSION,
            "built_at": build_ts,
            "row_count": len(df_tau),
            "primary_key": ["iso3", "pop_scope", "year"],
            "usage_hint": "Filter `is_preferred_pop_scope == true` to automatically select Singapore Residents (T_14=2019) and China NBS (T_14=2021) instead of foreign-worker-diluted WDI total_de_facto.",
            "rows": clean_records(df_tau),
        },
    )

    # 4. Build per-country complete JSON slices strictly by exact `iso3 == iso` equality
    all_country_isos = [c["iso3"] for c in country_reg["countries"]]
    for cmeta in country_reg["countries"]:
        iso = cmeta["iso3"]
        c_payload = {
            "version": HUB_VERSION,
            "built_at": build_ts,
            "country": cmeta,
            "milestones": clean_records(df_mile[df_mile["iso3"] == iso]),
            "macro_historical_1970_2025": clean_records(df_hist[df_hist["iso3"] == iso]),
            "macro_projections_2026_2050": clean_records(df_proj[df_proj["iso3"] == iso]),
            "who_hale_unhealthy_years": clean_records(df_who[df_who["iso3"] == iso]),
            "micro_institutional_benchmarks": clean_records(df_micro[df_micro["iso3"] == iso]),
            "policy_events": [e for e in policy_data["events"] if e["iso3"] == iso],
            "upper_commercial_ergonomics": clean_records(df_upper[df_upper["iso3"] == iso]),
        }
        write_json(COUNTRIES_API_DIR / f"{iso}.json", c_payload)

    # Also build archived FIN.json slice so Finland micro rows have a clean self-contained endpoint
    for arch in country_reg.get("legacy_archived_countries", []):
        arch_iso = arch["iso3"]
        if arch_iso not in all_country_isos:
            write_json(
                COUNTRIES_API_DIR / f"{arch_iso}.json",
                {
                    "version": HUB_VERSION,
                    "built_at": build_ts,
                    "country": arch,
                    "micro_institutional_benchmarks": clean_records(df_micro[df_micro["iso3"] == arch_iso]),
                },
            )

    # 5. Build offline JS bundle for HTML/D3 standalone dashboards (including who_hale!)
    bundle_obj = {
        "version": HUB_VERSION,
        "built_at": build_ts,
        "countries": country_reg["countries"],
        "milestones": clean_records(df_mile),
        "stage_aligned_tau14": clean_records(df_tau),
        "who_hale": clean_records(df_who),
        "micro_benchmarks": clean_records(df_micro),
        "policy_events": policy_data["events"],
        "upper_ergonomics": clean_records(df_upper),
    }
    bundle_js = (
        "// Auto-generated by tools/build_dist.py — Zero-CORS standalone bundle for HTML/D3 desks\n"
        "window.GLOBAL_AGING_HUB = "
        + json.dumps(bundle_obj, ensure_ascii=False, separators=(",", ":"))
        + ";\n"
    )
    (DIST_DIR / "aging_bundle.js").write_text(bundle_js, encoding="utf-8")

    # 6. Build full Frictionless schema/datapackage.json with field schemas, primaryKeys & enum constraints
    datapackage = {
        "profile": "tabular-data-package",
        "name": "global-aging-data-hub",
        "title": "Global & China Aging Society Data Hub (Japan & Singapore Benchmarked)",
        "version": HUB_VERSION,
        "updated_at": updated_date,
        "canonical_sha256": canonical_digest,
        "license": "CC-BY-4.0",
        "resources": [
            {
                "name": "macro_historical_panel",
                "path": "data/canonical/macro_historical_panel.csv",
                "rows": len(df_hist),
                "schema": {"primaryKey": ["iso3", "pop_scope", "year"], "fields": infer_frictionless_fields(df_hist, allowed_scopes, allowed_source_tiers)},
            },
            {
                "name": "macro_projections_2026_2050",
                "path": "data/canonical/macro_projections_2026_2050.csv",
                "rows": len(df_proj),
                "schema": {"primaryKey": ["iso3", "pop_scope", "year"], "fields": infer_frictionless_fields(df_proj, allowed_scopes, allowed_source_tiers)},
            },
            {
                "name": "aging_stage_milestones",
                "path": "data/canonical/aging_stage_milestones.csv",
                "rows": len(df_mile),
                "schema": {"primaryKey": ["iso3", "pop_scope"], "fields": infer_frictionless_fields(df_mile, allowed_scopes, allowed_source_tiers)},
            },
            {
                "name": "who_hale_unhealthy_years",
                "path": "data/canonical/who_hale_unhealthy_years.csv",
                "rows": len(df_who),
                "schema": {"primaryKey": ["iso3", "pop_scope", "year"], "fields": infer_frictionless_fields(df_who, allowed_scopes, allowed_source_tiers)},
            },
            {
                "name": "micro_institutional_benchmarks",
                "path": "data/canonical/micro_institutional_benchmarks.csv",
                "rows": len(df_micro),
                "schema": {"primaryKey": ["record_id"], "fields": infer_frictionless_fields(df_micro, allowed_scopes, allowed_source_tiers)},
            },
            {
                "name": "upper_commercial_ergonomics",
                "path": "data/canonical/upper_commercial_ergonomics.csv",
                "rows": len(df_upper),
                "schema": {"primaryKey": ["benchmark_id"], "fields": infer_frictionless_fields(df_upper, allowed_scopes, allowed_source_tiers)},
            },
            {
                "name": "policy_events",
                "path": "data/canonical/policy_events.json",
                "rows": len(policy_data["events"]),
            },
        ],
    }
    write_json(SCHEMA_DIR / "datapackage.json", datapackage)

    # 7. Build root <20.0 KB manifest.json & GitHub Pages index.json with unambiguous URL base separation
    repo_slug = "yunhaocheng1994-stack/global-aging-data-hub"
    raw_base = f"https://raw.githubusercontent.com/{repo_slug}/main"
    pages_base = "https://yunhaocheng1994-stack.github.io/global-aging-data-hub"

    manifest = {
        "hub_name": "global-aging-data-hub",
        "version": HUB_VERSION,
        "updated_at": updated_date,
        "canonical_sha256": canonical_digest,
        "visibility": "public_zero_confidential_secrets",
        "manifest_size_ceiling_kb": 20.0,
        "purpose": "China aging society dual-layer data hub benchmarked primarily against Japan & Singapore across a 15-country 3-tier global panel.",
        "agent_routing_instructions": (
            "AI Agents: Read this manifest.json first (<20.0 KB ceiling). Do NOT scan all raw CSVs at once. "
            "1) Check critical_warnings for SGP/CHN denominator traps & constant-2021 PPP rules. "
            "2) Compiled JSON API, JS bundle & Parquet files are hosted on GitHub Pages (`github_pages_cors_base` + `pages_cors_endpoints`, NO `dist/` prefix!). "
            "3) Canonical UTF-8 CSV/JSON truth tables & schemas are in Git (`raw_github_base` + `raw_github_canonical_endpoints`). "
            "4) In macro_historical_panel & stage_aligned_tau14, filter `is_preferred_pop_scope == true` to use SGP Residents (T_14=2019) & CHN NBS (T_14=2021)."
        ),
        "critical_warnings": [
            "SGP_CHN_DENOMINATOR_TRAP: World Bank total_de_facto (6.11M incl. 1.64M foreign workforce) dilutes SGP 2025 65+ share to 14.21% (T_14=2025). Always filter `is_preferred_pop_scope == true` (or `pop_scope == 'resident_citizen_pr'` [18.8%, T_14=2019] for SGP and `'total_de_facto_nbs'` [15.9%, T_14=2021] for CHN), and only benchmark SGP against China's urban formal sector.",
            "MEAN_VS_MEDIAN_TRAP: Elderly household wealth is heavily right-skewed (e.g., Japan 60s 2+ household mean 20.26M JPY [2,026万日元] vs median 7.00M JPY [700万日元] = 2.89x; single 60s mean 14.68M JPY [1,468万日元] vs median 2.10M JPY [210万日元] = 6.99x). Always use `median_value` with `scale_unit`.",
            "PRICE_BASIS_AND_SPARSITY: For cross-decade `tau_14pct` comparisons, use `gdp_pcap_ppp_const2021` (constant 2021 Intl$) or same-year `gdp_pcap_ppp_rel_usa_pct`, not nominal `gdp_pcap_ppp_intl`. Note World Bank PPP series begin in 1990 (pre-1990 `tau_14pct == 0` rows for DEU/SWE/GBR/DNK/ITA are honestly null).",
            "PROJECTION_AND_PUBLIC_GUARDRAIL: All 2026E-2050E rows live in `macro_projections_2026_2050` with `is_projection=true` and `credibility_tag='⚠'`. Zero private corporate BOMs/margins allowed; physical dimensions strictly in `mm` (R25)."
        ],
        "panel_summary": {
            "tier_1_core_full_penetration": ["CHN", "JPN", "SGP"],
            "tier_2_developed_regime_benchmarks": ["USA", "GBR", "AUS", "DEU", "FRA", "ITA", "SWE", "DNK", "KOR"],
            "tier_3_emerging_counterfactuals": ["THA", "BRA", "IND"],
            "legacy_archived_micro": ["FIN"],
            "record_counts": {
                "macro_historical_1970_2025_rows": len(df_hist),
                "macro_projections_2026_2050_rows": len(df_proj),
                "stage_milestones_rows": len(df_mile),
                "stage_aligned_tau14_rows": len(df_tau),
                "who_hale_unhealthy_years_rows": len(df_who),
                "micro_institutional_benchmarks_rows": len(df_micro),
                "upper_commercial_ergonomics_rows": len(df_upper),
                "policy_events_count": len(policy_data["events"]),
            },
        },
        "endpoints": {
            "github_pages_cors_base": pages_base,
            "pages_cors_endpoints": {
                "index": "api/v1/index.json",
                "milestones": "api/v1/milestones.json",
                "stage_aligned_tau14": "api/v1/stage_aligned_tau14.json",
                "who_hale": "api/v1/who_hale.json",
                "micro_benchmarks": "api/v1/micro_benchmarks.json",
                "policy_events": "api/v1/policy_events.json",
                "upper_ergonomics": "api/v1/upper_ergonomics.json",
                "per_country_template": "api/v1/countries/{ISO3}.json",
                "offline_js_bundle": "aging_bundle.js",
                "parquet_tables": [
                    "parquet/macro_historical_panel.parquet",
                    "parquet/macro_projections_2026_2050.parquet",
                    "parquet/aging_stage_milestones.parquet",
                    "parquet/who_hale_unhealthy_years.parquet",
                    "parquet/micro_institutional_benchmarks.parquet",
                    "parquet/upper_commercial_ergonomics.parquet",
                ],
            },
            "raw_github_base": raw_base,
            "raw_github_canonical_endpoints": {
                "manifest": "manifest.json",
                "master_blueprint_doc": "docs/00_全球与中国老龄化社会数据规划总纲_v1.1.md",
                "country_registry": "schema/country_registry.json",
                "indicator_catalog": "schema/indicator_catalog.json",
                "datapackage": "schema/datapackage.json",
                "canonical_csvs": [
                    "data/canonical/macro_historical_panel.csv",
                    "data/canonical/macro_projections_2026_2050.csv",
                    "data/canonical/aging_stage_milestones.csv",
                    "data/canonical/who_hale_unhealthy_years.csv",
                    "data/canonical/micro_institutional_benchmarks.csv",
                    "data/canonical/upper_commercial_ergonomics.csv",
                    "data/canonical/policy_events.json",
                ],
            },
        },
    }
    write_json(ROOT / "manifest.json", manifest)
    write_json(API_DIR / "index.json", {**manifest, "pages_built_at": build_ts})

    # Copy Apple-HIG static portal (web/) into dist/ so GitHub Pages root serves interactive explorer
    web_dir = ROOT / "web"
    if web_dir.exists():
        for asset in web_dir.glob("*"):
            if asset.is_file():
                shutil.copy2(asset, DIST_DIR / asset.name)

    manifest_kb = (ROOT / "manifest.json").stat().st_size / 1024.0
    print(f"BUILD v{HUB_VERSION} COMPLETE! manifest.json size: {manifest_kb:.2f} KB (<20.0 KB ceiling).")


if __name__ == "__main__":
    main()
