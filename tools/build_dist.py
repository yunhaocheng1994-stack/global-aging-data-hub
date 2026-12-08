"""
tools/build_dist.py
Compiles canonical CSV/JSON truth tables into multi-format downstream consumption artifacts:
1. manifest.json (<20KB AI Agent & Frontend zero-bloat routing manifest at repo root)
2. dist/api/v1/*.json & dist/api/v1/countries/{ISO3}.json (CORS-friendly static JSON API for GitHub Pages / raw HTTP)
3. dist/aging_bundle.js (Offline zero-CORS JS bundle compatible with household-macro-desk HTML/D3 modules)
4. dist/parquet/*.parquet (Columnar high-speed query files for DuckDB / Pandas / Polars)
5. schema/datapackage.json (Frictionless Data Package descriptor)
"""

from __future__ import annotations

import json
import math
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


def clean_records(df: pd.DataFrame) -> list[dict[str, Any]]:
    records = df.to_dict(orient="records")
    cleaned = []
    for rec in records:
        out = {}
        for k, v in rec.items():
            if v is None:
                out[k] = None
            elif isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
                out[k] = None
            else:
                out[k] = v
        cleaned.append(out)
    return cleaned


def write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)


def main() -> None:
    COUNTRIES_API_DIR.mkdir(parents=True, exist_ok=True)
    PARQUET_DIR.mkdir(parents=True, exist_ok=True)

    with open(SCHEMA_DIR / "country_registry.json", "r", encoding="utf-8") as f:
        country_reg = json.load(f)
    with open(SCHEMA_DIR / "indicator_catalog.json", "r", encoding="utf-8") as f:
        ind_cat = json.load(f)
    with open(CANONICAL_DIR / "policy_events.json", "r", encoding="utf-8") as f:
        policy_data = json.load(f)

    df_hist = pd.read_csv(CANONICAL_DIR / "macro_historical_panel.csv")
    df_proj = pd.read_csv(CANONICAL_DIR / "macro_projections_2026_2050.csv")
    df_mile = pd.read_csv(CANONICAL_DIR / "aging_stage_milestones.csv")
    df_who = pd.read_csv(CANONICAL_DIR / "who_hale_unhealthy_years.csv")
    df_micro = pd.read_csv(CANONICAL_DIR / "micro_institutional_benchmarks.csv")
    df_upper = pd.read_csv(CANONICAL_DIR / "upper_commercial_ergonomics.csv")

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
    build_ts = "2026-12-08T11:30:00+08:00"
    write_json(API_DIR / "milestones.json", {"version": "1.0.0", "built_at": build_ts, "rows": clean_records(df_mile)})
    write_json(API_DIR / "who_hale.json", {"version": "1.0.0", "built_at": build_ts, "rows": clean_records(df_who)})
    write_json(API_DIR / "micro_benchmarks.json", {"version": "1.0.0", "built_at": build_ts, "rows": clean_records(df_micro)})
    write_json(API_DIR / "upper_ergonomics.json", {"version": "1.0.0", "built_at": build_ts, "rows": clean_records(df_upper)})
    write_json(API_DIR / "policy_events.json", policy_data)

    # 3. Build Stage-Aligned tau_14pct curve package (-25 <= tau_14pct <= +35) for instant CHN vs JPN vs SGP vs Global overlay
    stage_cols = [
        "iso3", "country_zh", "tier", "pop_scope", "year", "t14_anchor_year", "tau_14pct", "is_projection",
        "pop_65plus_pct", "pop_80plus_pct", "old_age_dependency_ratio", "tfr_births_per_woman",
        "gdp_pcap_ppp_intl", "gdp_pcap_ppp_rel_usa_pct", "hh_final_consumption_pct_gdp",
        "gross_national_savings_pct_gdp", "health_exp_pct_gdp", "health_oop_pct_chex", "credibility_tag",
    ]
    avail_hist_cols = [c for c in stage_cols if c in df_hist.columns]
    avail_proj_cols = [c for c in stage_cols if c in df_proj.columns]
    df_tau = pd.concat([df_hist[avail_hist_cols], df_proj[avail_proj_cols]], ignore_index=True)
    df_tau = df_tau[df_tau["tau_14pct"].notna() & (df_tau["tau_14pct"] >= -25) & (df_tau["tau_14pct"] <= 35)]
    df_tau["tau_14pct"] = df_tau["tau_14pct"].astype(int)
    df_tau = df_tau.sort_values(["tier", "iso3", "tau_14pct", "is_projection"]).drop_duplicates(
        subset=["iso3", "year"], keep="first"
    )
    write_json(
        API_DIR / "stage_aligned_tau14.json",
        {
            "version": "1.0.0",
            "built_at": build_ts,
            "description": "Curves aligned by tau_14pct = year - year_65plus_14pct (-25 to +35 years around entering 14% aged society). Projections (2026E-2050E) carry is_projection=true and credibility_tag='⚠'.",
            "rows": clean_records(df_tau),
        },
    )

    # 4. Build per-country complete JSON slices (dist/api/v1/countries/{ISO3}.json)
    for cmeta in country_reg["countries"]:
        iso = cmeta["iso3"]
        c_payload = {
            "version": "1.0.0",
            "built_at": build_ts,
            "country": cmeta,
            "milestones": clean_records(df_mile[df_mile["iso3"] == iso]),
            "macro_historical_1970_2025": clean_records(df_hist[df_hist["iso3"] == iso]),
            "macro_projections_2026_2050": clean_records(df_proj[df_proj["iso3"] == iso]),
            "who_hale_unhealthy_years": clean_records(df_who[df_who["iso3"] == iso]),
            "micro_institutional_benchmarks": clean_records(
                df_micro[df_micro["iso3"].astype(str).str.contains(iso, na=False) | ((iso in ("SWE", "DNK")) & (df_micro["iso3"] == "NORDIC_3"))]
            ),
            "policy_events": [e for e in policy_data["events"] if e["iso3"] == iso],
            "upper_commercial_ergonomics": clean_records(
                df_upper[df_upper["iso3_scope"].astype(str).str.contains(iso, na=False) | (df_upper["iso3_scope"] == "CHN_JPN_INTL")]
            ),
        }
        write_json(COUNTRIES_API_DIR / f"{iso}.json", c_payload)

    # 5. Build offline JS bundle for HTML/D3 standalone dashboards (household-macro-desk pattern)
    bundle_obj = {
        "version": "1.0.0",
        "built_at": build_ts,
        "countries": country_reg["countries"],
        "milestones": clean_records(df_mile),
        "stage_aligned_tau14": clean_records(df_tau),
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

    # 6. Build Frictionless datapackage.json
    datapackage = {
        "profile": "tabular-data-package",
        "name": "global-aging-data-hub",
        "title": "Global & China Aging Society Data Hub (Japan & Singapore Benchmarked)",
        "version": "1.0.0",
        "license": "CC-BY-4.0",
        "resources": [
            {"name": "macro_historical_panel", "path": "data/canonical/macro_historical_panel.csv", "rows": len(df_hist)},
            {"name": "macro_projections_2026_2050", "path": "data/canonical/macro_projections_2026_2050.csv", "rows": len(df_proj)},
            {"name": "aging_stage_milestones", "path": "data/canonical/aging_stage_milestones.csv", "rows": len(df_mile)},
            {"name": "who_hale_unhealthy_years", "path": "data/canonical/who_hale_unhealthy_years.csv", "rows": len(df_who)},
            {"name": "micro_institutional_benchmarks", "path": "data/canonical/micro_institutional_benchmarks.csv", "rows": len(df_micro)},
            {"name": "upper_commercial_ergonomics", "path": "data/canonical/upper_commercial_ergonomics.csv", "rows": len(df_upper)},
            {"name": "policy_events", "path": "data/canonical/policy_events.json", "rows": len(policy_data["events"])},
        ],
    }
    write_json(SCHEMA_DIR / "datapackage.json", datapackage)

    # 7. Build API index & root <20KB manifest.json for AI Agents
    repo_slug = "yunhaocheng1994-stack/global-aging-data-hub"
    raw_base = f"https://raw.githubusercontent.com/{repo_slug}/main"
    pages_base = "https://yunhaocheng1994-stack.github.io/global-aging-data-hub"

    manifest = {
        "hub_name": "global-aging-data-hub",
        "version": "1.0.0",
        "updated_at": "2026-12-08",
        "visibility": "public_zero_confidential_secrets",
        "purpose": "China aging society dual-layer data hub benchmarked primarily against Japan & Singapore across a 15-country 3-tier global panel.",
        "agent_routing_instructions": (
            "AI Agents: Read this manifest.json first (<15KB). Do NOT scan all raw CSVs at once. "
            "1) Check critical_warnings for SGP/CHN denominator traps. "
            "2) For single-country full context, fetch dist/api/v1/countries/{ISO3}.json. "
            "3) For same-aging-stage curves (tau_14pct = year - T_14%), fetch dist/api/v1/stage_aligned_tau14.json. "
            "4) For Python/DuckDB panel analytics, query dist/parquet/*.parquet or data/canonical/*.csv. "
            "5) Never mix macro_projections_2026_2050 (is_projection=true, ⚠) into historical averages."
        ),
        "critical_warnings": [
            "SGP_DENOMINATOR_TRAP: World Bank total_de_facto (6.11M incl. 1.64M foreign workforce) dilutes SGP 2025 65+ share to 14.21%. Always check resident_citizen_pr (18.8%) or citizen_or_hukou (20.7%) in aging_stage_milestones & micro_institutional_benchmarks, and only benchmark SGP against China's urban formal sector (never rural resident pension elders).",
            "MEAN_VS_MEDIAN_TRAP: Elderly household wealth is heavily right-skewed (e.g., Japan 60s 2+ household mean 2026M JPY vs median 700M JPY = 2.89x; single 60s = 6.99x). Always use median_value for purchasing power sizing.",
            "PROJECTION_ISOLATION: All 2026E-2050E rows live in macro_projections_2026_2050 with is_projection=true and credibility_tag='⚠'.",
            "PUBLIC_REPO_GUARDRAIL: Zero internal corporate BOM quotes, private margins, or unreleased SKUs allowed; physical engineering units strictly in mm (R25)."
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
                "who_hale_unhealthy_years_rows": len(df_who),
                "micro_institutional_benchmarks_rows": len(df_micro),
                "upper_commercial_ergonomics_rows": len(df_upper),
                "policy_events_count": len(policy_data["events"]),
            },
        },
        "endpoints": {
            "raw_github_base": raw_base,
            "github_pages_cors_base": pages_base,
            "master_blueprint_doc": "docs/00_全球与中国老龄化社会数据规划总纲_v1.0.md",
            "country_registry": "schema/country_registry.json",
            "indicator_catalog": "schema/indicator_catalog.json",
            "json_api_v1": {
                "milestones": "dist/api/v1/milestones.json",
                "stage_aligned_tau14": "dist/api/v1/stage_aligned_tau14.json",
                "who_hale": "dist/api/v1/who_hale.json",
                "micro_benchmarks": "dist/api/v1/micro_benchmarks.json",
                "policy_events": "dist/api/v1/policy_events.json",
                "upper_ergonomics": "dist/api/v1/upper_ergonomics.json",
                "per_country_template": "dist/api/v1/countries/{ISO3}.json",
            },
            "offline_js_bundle": "dist/aging_bundle.js",
            "parquet_tables": [
                "dist/parquet/macro_historical_panel.parquet",
                "dist/parquet/macro_projections_2026_2050.parquet",
                "dist/parquet/aging_stage_milestones.parquet",
                "dist/parquet/who_hale_unhealthy_years.parquet",
                "dist/parquet/micro_institutional_benchmarks.parquet",
                "dist/parquet/upper_commercial_ergonomics.parquet",
            ],
        },
    }
    write_json(ROOT / "manifest.json", manifest)
    write_json(API_DIR / "index.json", manifest)

    manifest_kb = (ROOT / "manifest.json").stat().st_size / 1024.0
    print(f"BUILD COMPLETE! manifest.json size: {manifest_kb:.2f} KB (<20 KB target).")


if __name__ == "__main__":
    main()
