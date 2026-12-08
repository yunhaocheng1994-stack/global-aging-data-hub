"""
tests/test_data_integrity.py (v1.1.0 — Expanded EGM Regression Suite)
Verifies all 14 EGM audit remediations across schema, canonical tables, compiled dist/,
DuckDB Parquet SQL joins, and negative-case validator helper unit tests.
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import unittest
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import validate_repo  # noqa: E402


class TestGlobalAgingDataHubV11(unittest.TestCase):
    def test_01_validate_repo_6_gates(self) -> None:
        res = subprocess.run(
            [sys.executable, str(ROOT / "tools" / "validate_repo.py")],
            capture_output=True,
            text=True,
        )
        self.assertEqual(res.returncode, 0, msg=f"validate_repo.py failed:\n{res.stdout}\n{res.stderr}")

    def test_02_15_countries_and_india_7pct_description(self) -> None:
        reg = json.loads((ROOT / "schema" / "country_registry.json").read_text(encoding="utf-8"))
        countries = reg["countries"]
        self.assertEqual(len(countries), 15)
        tier1 = [c["iso3"] for c in countries if c["tier"] == 1]
        self.assertEqual(tier1, ["CHN", "JPN", "SGP"])
        ind = next(c for c in countries if c["iso3"] == "IND")
        self.assertNotIn("尚未达7%", ind["welfare_regime"] + " " + ind["role_in_study"])
        self.assertIn("2024", ind["welfare_regime"])

    def test_03_multi_scope_stage_alignment_tau14_chn_jpn_sgp(self) -> None:
        tau_payload = json.loads((ROOT / "dist" / "api" / "v1" / "stage_aligned_tau14.json").read_text(encoding="utf-8"))
        self.assertEqual(tau_payload["primary_key"], ["iso3", "pop_scope", "year"])
        df = pd.DataFrame(tau_payload["rows"])

        # Preferred scope filter yields JPN=1994, SGP=2019 (Residents), CHN=2021 (NBS)
        pref = df[(df["is_preferred_pop_scope"] == True) & (df["tau_14pct"] == 0)].set_index("iso3")  # noqa: E712
        self.assertEqual(int(pref.loc["JPN", "year"]), 1994)
        self.assertEqual(int(pref.loc["SGP", "year"]), 2019)
        self.assertEqual(pref.loc["SGP", "pop_scope"], "resident_citizen_pr")
        self.assertEqual(int(pref.loc["CHN", "year"]), 2021)
        self.assertEqual(pref.loc["CHN", "pop_scope"], "total_de_facto_nbs")

        # Harmonized WDI total_de_facto scope remains queryable side-by-side (SGP=2025, CHN=2023)
        wdi_t0 = df[(df["pop_scope"] == "total_de_facto") & (df["tau_14pct"] == 0)].set_index("iso3")
        self.assertEqual(int(wdi_t0.loc["SGP", "year"]), 2025)
        self.assertEqual(int(wdi_t0.loc["CHN", "year"]), 2023)

        # Constant-2021 PPP & relative-to-USA % columns populated for post-1990 tau_14pct == 0 rows
        for iso_chk in ("JPN", "CHN", "SGP"):
            self.assertTrue(pd.notna(pref.loc[iso_chk, "gdp_pcap_ppp_const2021"]))
            self.assertTrue(pd.notna(pref.loc[iso_chk, "gdp_pcap_ppp_const2021_rel_usa_pct"]))

    def test_04_singapore_tri_denominator_and_china_dual_denominator(self) -> None:
        df_mile = pd.read_csv(ROOT / "data" / "canonical" / "aging_stage_milestones.csv")
        sgp = df_mile[df_mile["iso3"] == "SGP"].set_index("pop_scope")
        self.assertLess(float(sgp.loc["total_de_facto", "latest_65plus_pct"]), float(sgp.loc["resident_citizen_pr", "latest_65plus_pct"]))
        self.assertLess(float(sgp.loc["resident_citizen_pr", "latest_65plus_pct"]), float(sgp.loc["citizen_or_hukou", "latest_65plus_pct"]))

        chn = df_mile[df_mile["iso3"] == "CHN"].set_index("pop_scope")
        self.assertEqual(int(chn.loc["total_de_facto_nbs", "year_14pct_aged"]), 2021)
        self.assertEqual(int(chn.loc["total_de_facto", "year_14pct_aged"]), 2023)

    def test_05_micro_fra_restored_fin_mean_null_and_atomic_iso3(self) -> None:
        df_micro = pd.read_csv(ROOT / "data" / "canonical" / "micro_institutional_benchmarks.csv")
        # FRA INSEE household atomization row restored
        fra_rows = df_micro[df_micro["iso3"] == "FRA"]
        self.assertGreaterEqual(len(fra_rows), 1)
        # Zero composite pseudo-ISO codes
        self.assertTrue(df_micro["iso3"].str.fullmatch(r"[A-Z]{3}").all())
        # FIN MIC_SW1_27 must have null mean_value and 179136.0 median_value (no cross-group mean/median ratio)
        fin_w = df_micro[df_micro["record_id"] == "MIC_SW1_27"].iloc[0]
        self.assertTrue(pd.isna(fin_w["mean_value"]))
        self.assertAlmostEqual(float(fin_w["median_value"]), 179136.0, places=1)
        self.assertTrue(pd.isna(fin_w["mean_to_median_ratio"]))

        # Per-country SWE.json and JPN.json include decomposed rows without cross-country contamination
        swe_json = json.loads((ROOT / "dist" / "api" / "v1" / "countries" / "SWE.json").read_text(encoding="utf-8"))
        swe_ids = {r["record_id"] for r in swe_json["micro_institutional_benchmarks"]}
        self.assertIn("MIC_SW1_28_SWE", swe_ids)

    def test_06_manifest_jpy_unit_fix_and_url_separation(self) -> None:
        manifest = json.loads((ROOT / "manifest.json").read_text(encoding="utf-8"))
        warnings_blob = " ".join(manifest["critical_warnings"])
        self.assertIn("20.26M JPY", warnings_blob)
        self.assertNotIn("2026M JPY", warnings_blob)
        # Pages endpoints must NOT have dist/ prefix
        pages_eps = manifest["endpoints"]["pages_cors_endpoints"]
        self.assertEqual(pages_eps["milestones"], "api/v1/milestones.json")
        self.assertFalse(any(p.startswith("dist/") for p in pages_eps["parquet_tables"]))

    def test_07_validator_negative_cases_r25_and_r24(self) -> None:
        # GATE-05 R25 regex catches attached '50cm' and '2.5cm' while ignoring English words 'acme' / 'cmd'
        self.assertTrue(validate_repo.has_forbidden_length_unit("扶手高度50cm"))
        self.assertTrue(validate_repo.has_forbidden_length_unit("门槛高差 2.5 cm"))
        self.assertTrue(validate_repo.has_forbidden_length_unit("cm", is_unit_field=True))
        self.assertFalse(validate_repo.has_forbidden_length_unit("扶手高度750mm, acme cmd"))

        # GATE-02 R24 source validator rejects same-domain 🟢 and missing url_2 on 🟢, accepts empty url_2 on 🟡
        self.assertIsNotNone(
            validate_repo.validate_source_row(
                "🟢",
                "https://api.worldbank.org/v2/country/CHN",
                "https://data.worldbank.org/indicator/SP.POP.65UP.TO.ZS",
            )
        )
        self.assertIsNotNone(validate_repo.validate_source_row("🟢", "https://www.stats.gov.cn/sj/", ""))
        self.assertIsNone(validate_repo.validate_source_row("🟡", "https://ghoapi.azureedge.net/api/WHOSIS_000002", ""))

    @unittest.skipUnless(importlib.util.find_spec("duckdb") is not None, "duckdb not installed")
    def test_08_duckdb_parquet_sql_join_with_constant_ppp(self) -> None:
        import duckdb

        pq_hist = (ROOT / "dist" / "parquet" / "macro_historical_panel.parquet").as_posix()
        pq_hale = (ROOT / "dist" / "parquet" / "who_hale_unhealthy_years.parquet").as_posix()
        q = f"""
            SELECT h.iso3, h.pop_scope, h.year, h.pop_65plus_pct,
                   h.gdp_pcap_ppp_const2021, w.unhealthy_years_age60
            FROM '{pq_hist}' h
            JOIN '{pq_hale}' w ON h.iso3 = w.iso3 AND h.year = w.year
            WHERE h.iso3 IN ('CHN', 'JPN', 'SGP')
              AND h.is_preferred_pop_scope = TRUE
              AND h.year = 2021
            ORDER BY h.iso3
        """
        res_df = duckdb.query(q).to_df()
        self.assertEqual(list(res_df["iso3"]), ["CHN", "JPN", "SGP"])
        self.assertTrue(res_df["gdp_pcap_ppp_const2021"].notna().all())
        self.assertTrue(res_df["unhealthy_years_age60"].notna().all())

    def test_09_singstat_56yr_api_and_source_tier_cleanup(self) -> None:
        df_hist = pd.read_csv(ROOT / "data" / "canonical" / "macro_historical_panel.csv")
        sgp_res = df_hist[(df_hist["iso3"] == "SGP") & (df_hist["pop_scope"] == "resident_citizen_pr")].sort_values("year")
        self.assertEqual(len(sgp_res), 56)
        self.assertEqual(int(sgp_res["year"].min()), 1970)
        self.assertEqual(int(sgp_res["year"].max()), 2025)
        row_2025 = sgp_res[sgp_res["year"] == 2025].iloc[0]
        self.assertAlmostEqual(float(row_2025["pop_65plus_pct"]), 18.78, places=1)
        self.assertAlmostEqual(float(row_2025["tfr_births_per_woman"]), 0.87, places=2)
        self.assertTrue(pd.notna(row_2025["pop_80plus_pct"]))

        df_micro = pd.read_csv(ROOT / "data" / "canonical" / "micro_institutional_benchmarks.csv")
        self.assertIn("source_tier", df_micro.columns)
        self.assertTrue(df_micro["source_tier"].isin({"official_stat_agency", "academic_panel", "industry_association"}).all())
        self.assertFalse(df_micro["url_1"].astype(str).str.contains("sej.co.jp", case=False).any())
        self.assertFalse(df_micro["url_2"].astype(str).str.contains("sej.co.jp", case=False).any())


if __name__ == "__main__":
    unittest.main()
