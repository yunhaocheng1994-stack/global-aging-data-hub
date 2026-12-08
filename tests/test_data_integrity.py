"""
tests/test_data_integrity.py
Unit test suite verifying schema compliance, stage alignment (tau_14pct),
Singapore tri-denominator separation, projection isolation, R25 mm compliance,
DuckDB Parquet query compatibility, and Public repo confidentiality hygiene.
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


class TestGlobalAgingDataHub(unittest.TestCase):
    def test_validate_repo_gate(self) -> None:
        res = subprocess.run([sys.executable, str(ROOT / "tools" / "validate_repo.py")], capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, msg=f"validate_repo.py failed:\n{res.stdout}\n{res.stderr}")

    def test_15_countries_and_tiers(self) -> None:
        reg = json.loads((ROOT / "schema" / "country_registry.json").read_text(encoding="utf-8"))
        countries = reg["countries"]
        self.assertEqual(len(countries), 15)
        tier1 = [c["iso3"] for c in countries if c["tier"] == 1]
        self.assertEqual(tier1, ["CHN", "JPN", "SGP"])

    def test_stage_alignment_tau14_china_japan(self) -> None:
        tau_payload = json.loads((ROOT / "dist" / "api" / "v1" / "stage_aligned_tau14.json").read_text(encoding="utf-8"))
        df = pd.DataFrame(tau_payload["rows"])
        jpn_t0 = df[(df["iso3"] == "JPN") & (df["tau_14pct"] == 0)]
        self.assertFalse(jpn_t0.empty)
        self.assertEqual(int(jpn_t0.iloc[0]["year"]), 1994)

    def test_singapore_denominator_tri_split(self) -> None:
        df_mile = pd.read_csv(ROOT / "data" / "canonical" / "aging_stage_milestones.csv")
        sgp = df_mile[df_mile["iso3"] == "SGP"].set_index("pop_scope")
        self.assertLess(float(sgp.loc["total_de_facto", "latest_65plus_pct"]), float(sgp.loc["resident_citizen_pr", "latest_65plus_pct"]))
        self.assertLess(float(sgp.loc["resident_citizen_pr", "latest_65plus_pct"]), float(sgp.loc["citizen_or_hukou", "latest_65plus_pct"]))

    @unittest.skipUnless(importlib.util.find_spec("duckdb") is not None, "duckdb not installed")
    def test_duckdb_parquet_sql_join(self) -> None:
        import duckdb

        pq_hist = (ROOT / "dist" / "parquet" / "macro_historical_panel.parquet").as_posix()
        pq_hale = (ROOT / "dist" / "parquet" / "who_hale_unhealthy_years.parquet").as_posix()
        q = f"""
            SELECT h.iso3, h.year, h.pop_65plus_pct, w.unhealthy_years_age60
            FROM '{pq_hist}' h
            JOIN '{pq_hale}' w ON h.iso3 = w.iso3 AND h.year = w.year
            WHERE h.iso3 IN ('CHN', 'JPN', 'SGP') AND h.year = 2023
            ORDER BY h.iso3
        """
        res_df = duckdb.query(q).to_df()
        self.assertEqual(list(res_df["iso3"]), ["CHN", "JPN", "SGP"])
        self.assertTrue(res_df["unhealthy_years_age60"].notna().all())


if __name__ == "__main__":
    unittest.main()
