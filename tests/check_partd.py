""".venv/Scripts/python tests/check_partd.py"""
import sys
import tempfile
from pathlib import Path

import duckdb

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import partd

con = duckdb.connect()
con.execute("CREATE TABLE scores AS SELECT 2019 AS year, '1' AS npi, 'A' AS last, 'B' AS first, "
            "'NY' AS state, 10.0 AS total_spend, 1.0 AS volume, 0.0 AS repeat, 0.0 AS markup")
cols = ["Prscrbr_NPI", "Prscrbr_Last_Org_Name", "Prscrbr_First_Name", "Prscrbr_State_Abrvtn",
        "Prscrbr_Type", "Tot_Drug_Cst", "Opioid_Prscrbr_Rate", "Opioid_LA_Prscrbr_Rate",
        "Brnd_Tot_Drug_Cst", "Bene_Avg_Risk_Scre", "Tot_Benes", "Tot_Clms"]
rows = [("1", "A", "B", "NY", "GP", "100", "", "", "50", "1.0", "20", "40"),
        ("2", "C", "D", "NY", "GP", "300", "5", "", "", "", "", "9")]
with tempfile.TemporaryDirectory() as d:
    path = Path(d) / "rx.parquet"
    values = ", ".join(str(r) for r in rows)
    con.execute(f"COPY (SELECT * FROM (VALUES {values}) t({', '.join(cols)})) "
                f"TO {partd.screen.lit(path)} (FORMAT parquet)")
    partd.merge(con, path)
got = con.execute("SELECT npi, year, total_spend, drug_cost, brand_share, z_opioid FROM scores ORDER BY npi").fetchall()
assert got == [("1", 2019, 10.0, 100.0, 0.5, 0.0), ("2", 2019, 0.0, 300.0, 0.0, 0.0)], got
print("ok")
