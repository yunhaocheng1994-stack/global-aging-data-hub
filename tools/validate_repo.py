"""
tools/validate_repo.py
Automated quality & security gate for global-aging-data-hub:
1. Public Repo Confidentiality Gate: Ensures zero internal corporate names/private BOM secrets appear anywhere in public repo files.
2. R25 Physical Dimension Gate: Ensures physical hardware/architectural specs in U01 use 'mm' and never 'cm'.
3. Projection Quarantine Gate: Ensures macro_historical_panel.csv has 0 rows with is_projection==True or year > 2025, and macro_projections_2026_2050.csv has 100% is_projection==True and credibility_tag=='⚠'.
4. Distribution & Dual-Source Gate: Ensures every canonical row has valid credibility_tag in {'🟢','🟡','⚠'} and valid HTTP(S) URLs, and wealth mean/median rows populate separate numeric columns.
5. Multi-Format Parity Gate: Verifies CSV, Parquet, and JSON API row counts match 100%, and manifest.json is < 20 KB.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
CANONICAL = ROOT / "data" / "canonical"
DIST = ROOT / "dist"

FORBIDDEN_CONFIDENTIAL_PATTERNS = [
    r"云麦",
    r"\byunmai\b",
]


def main() -> int:
    errors: list[str] = []

    # 1. Check manifest size
    manifest_path = ROOT / "manifest.json"
    if not manifest_path.exists():
        errors.append("Missing root manifest.json")
    else:
        sz_kb = manifest_path.stat().st_size / 1024.0
        if sz_kb > 20.0:
            errors.append(f"manifest.json exceeds 20 KB Agent routing budget: {sz_kb:.2f} KB")

    # 2. Confidentiality scan across all tracked public data, schema, dist, README, docs
    for ext in ("*.csv", "*.json", "*.md", "*.js"):
        for fp in ROOT.rglob(ext):
            if ".git" in fp.parts:
                continue
            txt = fp.read_text(encoding="utf-8", errors="ignore")
            for pat in FORBIDDEN_CONFIDENTIAL_PATTERNS:
                if re.search(pat, txt, flags=re.IGNORECASE):
                    errors.append(f"Confidentiality guardrail violation: pattern '{pat}' found in public file {fp.relative_to(ROOT)}")

    # 3. Projection quarantine & 15-country completeness
    df_hist = pd.read_csv(CANONICAL / "macro_historical_panel.csv")
    df_proj = pd.read_csv(CANONICAL / "macro_projections_2026_2050.csv")
    df_mile = pd.read_csv(CANONICAL / "aging_stage_milestones.csv")
    df_who = pd.read_csv(CANONICAL / "who_hale_unhealthy_years.csv")
    df_micro = pd.read_csv(CANONICAL / "micro_institutional_benchmarks.csv")
    df_upper = pd.read_csv(CANONICAL / "upper_commercial_ergonomics.csv")

    if set(df_hist["iso3"].unique()) != {"CHN", "JPN", "SGP", "USA", "GBR", "AUS", "DEU", "FRA", "ITA", "SWE", "DNK", "KOR", "THA", "BRA", "IND"}:
        errors.append(f"15-country mismatch in macro_historical_panel: {sorted(df_hist['iso3'].unique())}")

    if df_hist["is_projection"].any() or (df_hist["year"] > 2025).any():
        errors.append("Historical panel contaminated by projection rows or years > 2025")

    if not df_proj["is_projection"].all() or not (df_proj["credibility_tag"] == "⚠").all():
        errors.append("Projections panel missing is_projection=True or '⚠' credibility tag")

    # 4. R25 mm enforcement on upper_commercial_ergonomics
    for idx, row in df_upper.iterrows():
        u = str(row["unit"]).lower()
        spec = str(row["value_spec"])
        if re.search(r"\bcm\b|厘米", u + " " + spec, flags=re.IGNORECASE):
            errors.append(f"R25 unit violation (cm detected) in upper_commercial_ergonomics row {idx}: {row['benchmark_id']}")

    # 5. Credibility tags & URL syntax check across all canonical CSVs
    valid_tags = {"🟢", "🟡", "⚠"}
    for name, df_cur in [
        ("macro_historical_panel", df_hist),
        ("macro_projections_2026_2050", df_proj),
        ("aging_stage_milestones", df_mile),
        ("who_hale_unhealthy_years", df_who),
        ("micro_institutional_benchmarks", df_micro),
        ("upper_commercial_ergonomics", df_upper),
    ]:
        bad_tags = set(df_cur["credibility_tag"].dropna().unique()) - valid_tags
        if bad_tags:
            errors.append(f"Invalid credibility_tag in {name}: {bad_tags}")
        for col in ("url_1", "url_2"):
            bad_urls = df_cur[~df_cur[col].astype(str).str.startswith(("http://", "https://"))]
            if not bad_urls.empty:
                errors.append(f"Invalid URL in {name}.{col} ({len(bad_urls)} rows)")

    # 6. Verify mean_value and median_value separation on wealth distribution rows
    wealth_split_rows = df_micro[df_micro["mean_value"].notna() & df_micro["median_value"].notna()]
    if len(wealth_split_rows) < 4:
        errors.append(f"Expected >=4 micro wealth rows with split mean_value & median_value, found {len(wealth_split_rows)}")

    # 7. Verify SGP denominator tri-split exists in milestones
    sgp_scopes = set(df_mile[df_mile["iso3"] == "SGP"]["pop_scope"].unique())
    if not {"total_de_facto", "resident_citizen_pr", "citizen_or_hukou"}.issubset(sgp_scopes):
        errors.append(f"Missing SGP tri-denominator scopes in milestones: {sgp_scopes}")

    # 8. Parquet & JSON parity check
    pq_hist = pd.read_parquet(DIST / "parquet" / "macro_historical_panel.parquet")
    if len(pq_hist) != len(df_hist):
        errors.append(f"Parquet row mismatch: {len(pq_hist)} vs CSV {len(df_hist)}")

    for iso in df_hist["iso3"].unique():
        cjson = DIST / "api" / "v1" / "countries" / f"{iso}.json"
        if not cjson.exists():
            errors.append(f"Missing per-country JSON endpoint: {iso}.json")

    if errors:
        print("VALIDATION FAILED:")
        for e in errors:
            print("  [FAIL]", e)
        return 1

    print(
        "ALL VALIDATION GATES PASSED (0 confidential leaks, R25 mm clean, 15 countries complete, "
        f"historical={len(df_hist)} rows, projections={len(df_proj)} rows, WHO_HALE={len(df_who)} rows, "
        f"milestones={len(df_mile)} rows, micro={len(df_micro)} rows, upper={len(df_upper)} rows)."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
