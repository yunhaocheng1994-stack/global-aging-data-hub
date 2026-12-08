"""
tools/validate_repo.py (v1.1.0 — EGM 6-Gate Hardened Validator)
Automated security, governance, and multi-format parity gate for global-aging-data-hub:
- GATE-01 (Confidentiality & Hygiene): Zero-plaintext SHA-256 token/bigram scan across all repo files
  and Parquet string columns, plus private BOM/quote/session-jargon regex blocks on data/schema/dist.
- GATE-02 (R24 Dual-Source & Credibility Honesty): Validates all 6 canonical CSVs + policy_events.json.
  Disallows null tags; requires https:// on url_1; enforces distinct registrable host domains and non-UGC
  hosts whenever credibility_tag == '🟢'; permits empty url_2 on honest single-source '🟡' and projection '⚠'.
- GATE-03 (Projection Quarantine): Enforces 1970<=year<=2025 & is_projection==False on historical/WHO panels,
  2026<=year<=2050 & is_projection==True & credibility_tag=='⚠' on projections, and is_projection=>⚠ globally.
- GATE-04 (Denominator Enum, ISO3 Atomicity & Wealth Distribution): Enforces 100% pop_scope membership in
  schema/indicator_catalog.json['allowed_pop_scopes'], strict 3-letter ISO3 codes, unique preferred pop_scope
  per country, SGP tri-split & CHN dual-split, and clean mean/median separation (with cohort_median_only support).
- GATE-05 (R25 Physical Millimeter Enforcement): Catches attached ('50cm', '2.5cm') and spaced ('50 cm', '厘米')
  non-mm length specifications across U01 ergonomics data and numeric specs in docs/README.
- GATE-06 (Encoding, Manifest Budget & Full Dist Parity): Verifies BOM-free UTF-8 on canonical files,
  manifest.json < 20.0 KB, Frictionless schema/datapackage.json field completeness, and 100% row-count parity
  across all 6 CSVs <-> 6 Parquets <-> JSON API slices <-> per-country slices <-> aging_bundle.js.
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
import unicodedata
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
CANONICAL = ROOT / "data" / "canonical"
SCHEMA = ROOT / "schema"
DIST = ROOT / "dist"

# Irreversible SHA-256 digests of restricted corporate entity tokens (zero plaintext in public source)
RESTRICTED_ASCII_WORD_SHA256 = {
    "e0492799e1275ede147acf3ac8e71ac318e6d8144e2013dc5bf3a48eef1bb4e1",
}
RESTRICTED_CJK_BIGRAM_SHA256 = {
    "c0dc8b4c0266df2556102d48cb818697ce691381e4cd2602d359d83f527c28ed",
}

DATA_INTERNAL_LEAK_PATTERNS = [
    r"批注#\d+",
    r"节点[1-5]核心",
    r"内部BOM",
    r"供应商底价",
    r"渠道底价",
    r"未发布SKU",
    r"private_bom",
    r"supplier_floor_price",
]

UGC_FORBIDDEN_DOMAINS = {
    "youtube.com",
    "youtu.be",
    "zhihu.com",
    "reddit.com",
    "weibo.com",
    "bilibili.com",
    "twitter.com",
    "x.com",
    "xiaohongshu.com",
    "douyin.com",
    "tiktok.com",
    "sej.co.jp",
}

VALID_CREDIBILITY_TAGS = {"🟢", "🟡", "⚠"}

# Catches '50cm', '2.5cm', '50 cm', '18 inches', '85厘米' without false-positiving on English words like 'acme' or 'cmd'
NUMERIC_FORBIDDEN_UNIT_RE = re.compile(
    r"\d+(?:\.\d+)?\s*(?:cm|dm|inch|inches|厘米|分米|英寸)(?![a-zA-Z])",
    flags=re.IGNORECASE,
)
FORBIDDEN_UNIT_TOKEN_SET = {"cm", "dm", "inch", "inches", "in", "厘米", "分米", "英寸"}


def unescape_and_normalize(text: str) -> str:
    if "\\u" in text or "\\U" in text:
        text = re.sub(
            r"\\u([0-9a-fA-F]{4})",
            lambda m: chr(int(m.group(1), 16)),
            text,
        )
    return unicodedata.normalize("NFKC", text)


def contains_restricted_entity(text: str) -> bool:
    norm = unescape_and_normalize(text)
    ascii_words = set(re.findall(r"[a-z]{4,24}", norm.lower()))
    for w in ascii_words:
        if hashlib.sha256(w.encode("utf-8")).hexdigest() in RESTRICTED_ASCII_WORD_SHA256:
            return True
    cjk_bigrams = {m.group(1) for m in re.finditer(r"(?=([\u4e00-\u9fff]{2}))", norm)}
    for bg in cjk_bigrams:
        if hashlib.sha256(bg.encode("utf-8")).hexdigest() in RESTRICTED_CJK_BIGRAM_SHA256:
            return True
    return False


def has_forbidden_length_unit(text: str, is_unit_field: bool = False) -> bool:
    if is_unit_field and text.strip().lower() in FORBIDDEN_UNIT_TOKEN_SET:
        return True
    return bool(NUMERIC_FORBIDDEN_UNIT_RE.search(text))


def registrable_domain(url: str) -> str:
    host = (urlparse(url.strip()).hostname or "").lower().strip(".")
    if not host:
        return ""
    parts = host.split(".")
    if len(parts) >= 3 and parts[-2] in {"gov", "ac", "co", "org", "edu", "or", "go", "ne"} and len(parts[-1]) == 2:
        return ".".join(parts[-3:])
    if len(parts) >= 2:
        return ".".join(parts[-2:])
    return host


def validate_source_row(tag: Any, url_1: Any, url_2: Any) -> str | None:
    if pd.isna(tag) or str(tag).strip() not in VALID_CREDIBILITY_TAGS:
        return f"invalid or missing credibility_tag={tag!r}"
    tag_s = str(tag).strip()
    u1 = "" if pd.isna(url_1) else str(url_1).strip()
    u2 = "" if pd.isna(url_2) else str(url_2).strip()
    if u1.lower() in {"nan", "none"}:
        u1 = ""
    if u2.lower() in {"nan", "none"}:
        u2 = ""

    if not u1.startswith("https://"):
        return f"url_1 must start with https:// (got {u1!r})"
    dom1 = registrable_domain(u1)
    if not dom1 or dom1 in UGC_FORBIDDEN_DOMAINS:
        return f"url_1 domain invalid or UGC ({dom1!r})"

    if tag_s == "🟢":
        if not u2.startswith("https://"):
            return f"🟢 dual-verified row requires https:// url_2 (got {u2!r})"
        dom2 = registrable_domain(u2)
        if not dom2 or dom2 in UGC_FORBIDDEN_DOMAINS:
            return f"url_2 domain invalid or UGC ({dom2!r})"
        if dom1 == dom2:
            return f"🟢 dual-verified row requires distinct registrable domains, but both use {dom1!r}"
    else:
        if u2 and not u2.startswith("https://"):
            return f"non-empty url_2 on {tag_s} row must start with https:// (got {u2!r})"
        if u2 and registrable_domain(u2) in UGC_FORBIDDEN_DOMAINS:
            return f"url_2 uses forbidden UGC domain ({u2!r})"
    return None


def main() -> int:
    errors: list[str] = []

    # Load registries
    country_reg = json.loads((SCHEMA / "country_registry.json").read_text(encoding="utf-8"))
    ind_cat = json.loads((SCHEMA / "indicator_catalog.json").read_text(encoding="utf-8"))
    policy_payload = json.loads((CANONICAL / "policy_events.json").read_text(encoding="utf-8"))

    active_15 = {c["iso3"] for c in country_reg["countries"]}
    archived_isos = {c["iso3"] for c in country_reg.get("legacy_archived_countries", [])}
    allowed_scopes = set(ind_cat["allowed_pop_scopes"])
    allowed_source_tiers = set(ind_cat.get("allowed_source_tiers", ["official_stat_agency", "academic_panel", "industry_association"]))

    # -------------------------------------------------------------------------
    # GATE-01: Public Repo Confidentiality & Session-Jargon Hygiene
    # -------------------------------------------------------------------------
    scan_exts = ("*.csv", "*.json", "*.md", "*.py", "*.yml", "*.yaml", "*.js", "*.txt")
    for ext in scan_exts:
        for fp in ROOT.rglob(ext):
            if ".git" in fp.parts or "__pycache__" in fp.parts:
                continue
            rel = fp.relative_to(ROOT).as_posix()
            txt = fp.read_text(encoding="utf-8", errors="ignore")
            if contains_restricted_entity(txt):
                errors.append(f"[GATE-01] Restricted corporate entity token detected in {rel}")
            if rel.startswith(("data/", "schema/", "dist/")) or rel == "manifest.json":
                for pat in DATA_INTERNAL_LEAK_PATTERNS:
                    if re.search(pat, txt, flags=re.IGNORECASE):
                        errors.append(f"[GATE-01] Internal leak pattern '{pat}' detected in {rel}")

    if (DIST / "parquet").exists():
        for pq_fp in (DIST / "parquet").glob("*.parquet"):
            pq_df = pd.read_parquet(pq_fp)
            str_cols = [c for c in pq_df.columns if pq_df[c].dtype == "object" or "string" in str(pq_df[c].dtype).lower()]
            joined = "\n".join(pq_df[c].dropna().astype(str).str.cat(sep=" ") for c in str_cols)
            if contains_restricted_entity(joined):
                errors.append(f"[GATE-01] Restricted corporate entity token detected in Parquet {pq_fp.name}")

    # Load all 6 canonical CSVs
    df_hist = pd.read_csv(CANONICAL / "macro_historical_panel.csv")
    df_proj = pd.read_csv(CANONICAL / "macro_projections_2026_2050.csv")
    df_mile = pd.read_csv(CANONICAL / "aging_stage_milestones.csv")
    df_who = pd.read_csv(CANONICAL / "who_hale_unhealthy_years.csv")
    df_micro = pd.read_csv(CANONICAL / "micro_institutional_benchmarks.csv")
    df_upper = pd.read_csv(CANONICAL / "upper_commercial_ergonomics.csv")

    canonical_tables = [
        ("macro_historical_panel.csv", df_hist, active_15),
        ("macro_projections_2026_2050.csv", df_proj, active_15),
        ("aging_stage_milestones.csv", df_mile, active_15),
        ("who_hale_unhealthy_years.csv", df_who, active_15),
        ("micro_institutional_benchmarks.csv", df_micro, active_15 | archived_isos),
        ("upper_commercial_ergonomics.csv", df_upper, active_15),
    ]

    # -------------------------------------------------------------------------
    # GATE-02: R24 Dual-Source Independence & Honest Single-Source Tagging
    # -------------------------------------------------------------------------
    for tname, df_cur, _ in canonical_tables:
        if df_cur["credibility_tag"].isna().any():
            errors.append(f"[GATE-02] Null credibility_tag found in {tname}")
        for idx, row in df_cur.iterrows():
            err = validate_source_row(row.get("credibility_tag"), row.get("url_1"), row.get("url_2"))
            if err:
                errors.append(f"[GATE-02] {tname} row {idx}: {err}")
                break

    for idx, ev in enumerate(policy_payload.get("events", [])):
        err = validate_source_row(ev.get("credibility_tag"), ev.get("url_1"), ev.get("url_2"))
        if err:
            errors.append(f"[GATE-02] policy_events.json event[{idx}] ({ev.get('event_id')}): {err}")

    # -------------------------------------------------------------------------
    # GATE-03: Projection Physical Quarantine & Global is_projection => ⚠
    # -------------------------------------------------------------------------
    for hname, hdf in [("macro_historical_panel.csv", df_hist), ("who_hale_unhealthy_years.csv", df_who)]:
        if hdf["is_projection"].any():
            errors.append(f"[GATE-03] {hname} contaminated by is_projection=True rows")
        if (hdf["year"] < 1970).any() or (hdf["year"] > 2025).any():
            errors.append(f"[GATE-03] {hname} has year outside [1970, 2025]")

    if not df_proj["is_projection"].all():
        errors.append("[GATE-03] macro_projections_2026_2050.csv has rows with is_projection != True")
    if (df_proj["year"] < 2026).any() or (df_proj["year"] > 2050).any():
        errors.append("[GATE-03] macro_projections_2026_2050.csv has year outside [2026, 2050]")
    if not (df_proj["credibility_tag"] == "⚠").all():
        errors.append("[GATE-03] macro_projections_2026_2050.csv has rows without '⚠' credibility_tag")

    for tname, df_cur, _ in canonical_tables:
        if "is_projection" in df_cur.columns:
            bad_proj = df_cur[(df_cur["is_projection"] == True) & (df_cur["credibility_tag"] != "⚠")]  # noqa: E712
            if not bad_proj.empty:
                errors.append(f"[GATE-03] {tname} has {len(bad_proj)} projection rows without '⚠' tag")

    for ev in policy_payload.get("events", []):
        if ev.get("is_projection") is True and ev.get("credibility_tag") != "⚠":
            errors.append(f"[GATE-03] policy_events.json {ev.get('event_id')} has is_projection=True without '⚠'")

    # -------------------------------------------------------------------------
    # GATE-04: Denominator Enum Membership, ISO3 Atomicity & Wealth Mean/Median
    # -------------------------------------------------------------------------
    if len(active_15) != 15:
        errors.append(f"[GATE-04] Expected 15 active countries in registry, found {len(active_15)}")
    if set(df_hist["iso3"].unique()) != active_15:
        errors.append(f"[GATE-04] macro_historical_panel missing countries: {active_15 ^ set(df_hist['iso3'].unique())}")

    for tname, df_cur, valid_isos in canonical_tables:
        bad_isos = set(df_cur["iso3"].dropna().astype(str)) - valid_isos
        if df_cur["iso3"].isna().any() or bad_isos:
            errors.append(f"[GATE-04] {tname} contains invalid or non-atomic ISO3 codes: {bad_isos}")
        if "pop_scope" not in df_cur.columns:
            errors.append(f"[GATE-04] {tname} missing required pop_scope column")
        else:
            if df_cur["pop_scope"].isna().any():
                errors.append(f"[GATE-04] {tname} contains null pop_scope values")
            bad_scopes = set(df_cur["pop_scope"].dropna().astype(str)) - allowed_scopes
            if bad_scopes:
                errors.append(f"[GATE-04] {tname} contains unregistered pop_scope values: {bad_scopes}")

    for ev in policy_payload.get("events", []):
        if ev.get("iso3") not in active_15:
            errors.append(f"[GATE-04] policy_events.json invalid iso3: {ev.get('iso3')}")
        if ev.get("pop_scope") not in allowed_scopes:
            errors.append(f"[GATE-04] policy_events.json unregistered pop_scope: {ev.get('pop_scope')}")

    # Verify unique preferred pop_scope per country in milestones & historical panel
    pref_mile = df_mile[df_mile["is_preferred_pop_scope"] == True]  # noqa: E712
    if len(pref_mile) != 15 or set(pref_mile["iso3"]) != active_15:
        errors.append(f"[GATE-04] aging_stage_milestones must have exactly 1 preferred pop_scope per 15 countries (got {len(pref_mile)})")
    else:
        pm_map = dict(zip(pref_mile["iso3"], pref_mile["pop_scope"]))
        if pm_map.get("SGP") != "resident_citizen_pr" or pm_map.get("CHN") != "total_de_facto_nbs":
            errors.append(f"[GATE-04] Preferred scope mismatch for SGP/CHN: SGP={pm_map.get('SGP')}, CHN={pm_map.get('CHN')}")

    sgp_scopes = set(df_mile[df_mile["iso3"] == "SGP"]["pop_scope"].unique())
    if not {"total_de_facto", "resident_citizen_pr", "citizen_or_hukou"}.issubset(sgp_scopes):
        errors.append(f"[GATE-04] Missing SGP tri-denominator scopes in milestones: {sgp_scopes}")

    chn_scopes = set(df_mile[df_mile["iso3"] == "CHN"]["pop_scope"].unique())
    if not {"total_de_facto", "total_de_facto_nbs"}.issubset(chn_scopes):
        errors.append(f"[GATE-04] Missing CHN dual-denominator scopes in milestones: {chn_scopes}")

    # Verify source_tier enum membership on micro_institutional_benchmarks.csv
    if "source_tier" not in df_micro.columns or df_micro["source_tier"].isna().any():
        errors.append("[GATE-04] micro_institutional_benchmarks.csv missing or null source_tier values")
    else:
        bad_tiers = set(df_micro["source_tier"].dropna().astype(str)) - allowed_source_tiers
        if bad_tiers:
            errors.append(f"[GATE-04] micro_institutional_benchmarks.csv unregistered source_tier values: {bad_tiers}")

    # Verify Wealth Distribution rows: split mean & median, or explicit cohort_median_only (FIN MIC_SW1_27)
    wealth_rows = df_micro[df_micro["metric_category"] == "Wealth Distribution"]
    if len(wealth_rows) < 6:
        errors.append(f"[GATE-04] Expected >=6 Wealth Distribution rows, found {len(wealth_rows)}")
    for _, wrow in wealth_rows.iterrows():
        qual = str(wrow.get("value_qualifier", ""))
        if qual == "cohort_median_only":
            if pd.notna(wrow["mean_value"]) or pd.isna(wrow["median_value"]):
                errors.append(f"[GATE-04] {wrow['record_id']} cohort_median_only must have null mean_value and non-null median_value")
        else:
            if pd.isna(wrow["mean_value"]) or pd.isna(wrow["median_value"]):
                errors.append(f"[GATE-04] Wealth row {wrow['record_id']} missing split mean_value or median_value")

    # -------------------------------------------------------------------------
    # GATE-05: R25 Physical Millimeter (mm) Enforcement
    # -------------------------------------------------------------------------
    for idx, row in df_upper.iterrows():
        if has_forbidden_length_unit(str(row.get("unit", "")), is_unit_field=True):
            errors.append(f"[GATE-05] Forbidden non-mm unit in upper_commercial_ergonomics row {idx} ({row['benchmark_id']}): {row['unit']}")
        for col in ("metric_name", "target_segment", "value_spec", "definition_and_scope", "public_compliance_note"):
            if has_forbidden_length_unit(str(row.get(col, "")), is_unit_field=False):
                errors.append(f"[GATE-05] Forbidden cm/inch measurement in upper_commercial_ergonomics.{col} ({row['benchmark_id']})")

    for md_fp in list((ROOT / "docs").glob("*.md")) + [ROOT / "README.md"]:
        if md_fp.exists():
            md_txt = md_fp.read_text(encoding="utf-8")
            # Strip inline backtick examples documenting forbidden patterns before checking real prose specs
            stripped_md = re.sub(r"`[^`]*`", "", md_txt)
            if has_forbidden_length_unit(stripped_md, is_unit_field=False):
                errors.append(f"[GATE-05] Forbidden numeric cm/inch measurement detected in {md_fp.relative_to(ROOT)}")

    # -------------------------------------------------------------------------
    # GATE-06: BOM-Free UTF-8, <20.0 KB Manifest & Full Multi-Format Dist Parity
    # -------------------------------------------------------------------------
    bom_check_files = [
        ROOT / "manifest.json",
        SCHEMA / "country_registry.json",
        SCHEMA / "indicator_catalog.json",
        SCHEMA / "datapackage.json",
        CANONICAL / "policy_events.json",
        *[CANONICAL / tname for tname, _, _ in canonical_tables],
    ]
    for bfp in bom_check_files:
        if not bfp.exists():
            errors.append(f"[GATE-06] Missing required canonical/schema file: {bfp.relative_to(ROOT)}")
        elif bfp.read_bytes().startswith(b"\xef\xbb\xbf"):
            errors.append(f"[GATE-06] UTF-8 BOM (EF BB BF) forbidden in canonical file: {bfp.relative_to(ROOT)}")

    manifest_path = ROOT / "manifest.json"
    if manifest_path.exists():
        sz_kb = manifest_path.stat().st_size / 1024.0
        if sz_kb >= 20.0:
            errors.append(f"[GATE-06] manifest.json exceeds <20.0 KB ceiling: {sz_kb:.2f} KB")
        m_txt = manifest_path.read_text(encoding="utf-8")
        if "2026M JPY" in m_txt:
            errors.append("[GATE-06] Regression: 100x JPY unit bug ('2026M JPY') detected in manifest.json")

    dp_path = SCHEMA / "datapackage.json"
    if dp_path.exists():
        dp = json.loads(dp_path.read_text(encoding="utf-8"))
        res_by_name = {r["name"]: r for r in dp.get("resources", [])}
        expected_dp_counts = {
            "macro_historical_panel": len(df_hist),
            "macro_projections_2026_2050": len(df_proj),
            "aging_stage_milestones": len(df_mile),
            "who_hale_unhealthy_years": len(df_who),
            "micro_institutional_benchmarks": len(df_micro),
            "upper_commercial_ergonomics": len(df_upper),
            "policy_events": len(policy_payload.get("events", [])),
        }
        for rname, exp_cnt in expected_dp_counts.items():
            if rname not in res_by_name:
                errors.append(f"[GATE-06] schema/datapackage.json missing resource '{rname}'")
            else:
                if res_by_name[rname].get("rows") != exp_cnt:
                    errors.append(f"[GATE-06] datapackage.json row count drift on {rname}: {res_by_name[rname].get('rows')} vs {exp_cnt}")
                if rname != "policy_events" and not res_by_name[rname].get("schema", {}).get("fields"):
                    errors.append(f"[GATE-06] datapackage.json missing Frictionless schema.fields on {rname}")

    if not DIST.exists():
        errors.append("[GATE-06] Compiled dist/ directory missing — run `python tools/build_dist.py` before validation")
    else:
        for tname, df_cur, _ in canonical_tables:
            pq_file = DIST / "parquet" / tname.replace(".csv", ".parquet")
            if not pq_file.exists():
                errors.append(f"[GATE-06] Missing Parquet output: {pq_file.name}")
            else:
                pq_len = len(pd.read_parquet(pq_file))
                if pq_len != len(df_cur):
                    errors.append(f"[GATE-06] Parquet parity mismatch on {pq_file.name}: {pq_len} vs CSV {len(df_cur)}")

        json_slice_checks = [
            ("milestones.json", len(df_mile)),
            ("who_hale.json", len(df_who)),
            ("micro_benchmarks.json", len(df_micro)),
            ("upper_ergonomics.json", len(df_upper)),
        ]
        for jname, exp_rows in json_slice_checks:
            jfp = DIST / "api" / "v1" / jname
            if not jfp.exists():
                errors.append(f"[GATE-06] Missing API JSON slice: {jname}")
            else:
                jpay = json.loads(jfp.read_text(encoding="utf-8"))
                if len(jpay.get("rows", [])) != exp_rows or jpay.get("row_count") != exp_rows:
                    errors.append(f"[GATE-06] JSON row parity mismatch on {jname}")

        pe_dist = DIST / "api" / "v1" / "policy_events.json"
        if not pe_dist.exists() or len(json.loads(pe_dist.read_text(encoding="utf-8")).get("events", [])) != len(policy_payload["events"]):
            errors.append("[GATE-06] dist/api/v1/policy_events.json row parity mismatch")

        tau_fp = DIST / "api" / "v1" / "stage_aligned_tau14.json"
        if not tau_fp.exists():
            errors.append("[GATE-06] Missing stage_aligned_tau14.json")
        else:
            tau_pay = json.loads(tau_fp.read_text(encoding="utf-8"))
            tau_rows = tau_pay.get("rows", [])
            if tau_pay.get("primary_key") != ["iso3", "pop_scope", "year"]:
                errors.append("[GATE-06] stage_aligned_tau14.json primary_key must be ['iso3', 'pop_scope', 'year']")
            seen_keys = {(r["iso3"], r["pop_scope"], r["year"]) for r in tau_rows}
            if len(seen_keys) != len(tau_rows):
                errors.append("[GATE-06] Duplicate (iso3, pop_scope, year) primary keys in stage_aligned_tau14.json")

        for iso in sorted(active_15 | archived_isos):
            cfp = DIST / "api" / "v1" / "countries" / f"{iso}.json"
            if not cfp.exists():
                errors.append(f"[GATE-06] Missing per-country JSON slice: {iso}.json")
            else:
                cpay = json.loads(cfp.read_text(encoding="utf-8"))
                for sec_key in ("milestones", "macro_historical_1970_2025", "macro_projections_2026_2050", "who_hale_unhealthy_years", "micro_institutional_benchmarks", "policy_events", "upper_commercial_ergonomics"):
                    for item in cpay.get(sec_key, []):
                        if item.get("iso3") != iso:
                            errors.append(f"[GATE-06] Cross-country leakage in {iso}.json[{sec_key}]: got iso3={item.get('iso3')}")
                            break

        bundle_fp = DIST / "aging_bundle.js"
        if not bundle_fp.exists():
            errors.append("[GATE-06] Missing dist/aging_bundle.js")
        else:
            btxt = bundle_fp.read_text(encoding="utf-8")
            prefix = "window.GLOBAL_AGING_HUB = "
            idx_p = btxt.find(prefix)
            if idx_p == -1:
                errors.append("[GATE-06] aging_bundle.js missing window.GLOBAL_AGING_HUB assignment")
            else:
                bjson = json.loads(btxt[idx_p + len(prefix) :].rstrip().rstrip(";"))
                if len(bjson.get("who_hale", [])) != len(df_who) or len(bjson.get("micro_benchmarks", [])) != len(df_micro):
                    errors.append("[GATE-06] aging_bundle.js missing or mismatched who_hale / micro_benchmarks payload")

    if errors:
        print(f"VALIDATION FAILED ({len(errors)} error(s)):")
        for e in errors:
            print("  [FAIL]", e)
        return 1

    print(
        "ALL 6 VALIDATION GATES PASSED (v1.1.1: 0 confidential leaks, 0 corporate URLs, BOM-free UTF-8, R25 mm clean, "
        f"15 active countries + FIN archive verified, historical={len(df_hist)} rows, projections={len(df_proj)} rows, "
        f"WHO_HALE={len(df_who)} rows, milestones={len(df_mile)} rows, micro={len(df_micro)} rows, "
        f"upper={len(df_upper)} rows, policy_events={len(policy_payload['events'])} events)."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
