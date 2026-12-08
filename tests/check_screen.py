""".venv/Scripts/python tests/check_screen.py"""
import csv
import sys
import tempfile
from pathlib import Path

import duckdb

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import screen

header = list(screen.TEXT) + screen.NUMBERS


def line(npi, last, srvcs, code="00100"):
    return [npi, last, "A", "NY", "00501", "Cardiology", code, "O", 20, srvcs, 20, 100, 50, 40]


rows = [line(f"10000000{i:02}", f"N{i}", 20 + i % 3) for i in range(20)]
rows.append(line("2000000001", "OUTLIER", 400))
rows.append(line("2000000002", "LATER", 21))
rows.append(line("2000000003", "BEFORE", 21))
rows.append(line("2000000004", "NAMESAKE", 21))
rows.append(line("2000000005", "LONELY", 999, code="99999"))

leie_header = ["LASTNAME", "FIRSTNAME", "STATE", "NPI", "EXCLTYPE", "EXCLDATE"]
leie = [["OUTLIER", "A", "NY", "2000000001", "1128a1", "20230101"],
        ["LATER", "A", "NY", "2000000002", "1128b4", "20230101"],
        ["BEFORE", "A", "NY", "2000000003", "1128a1", "20210601"],
        ["NAMESAKE", "A", "NY", "0000000000", "1128a1", "20230101"]]

with tempfile.TemporaryDirectory() as d:
    def write(name, head, body):
        path = Path(d) / name
        with open(path, "w", newline="") as f:
            csv.writer(f).writerows([head, *body])
        return path

    con = duckdb.connect()
    out = Path(d) / "out.parquet"
    assert screen.load(con, write("cms.csv", header, rows), 2021, out) == len(rows)
    assert con.execute(f"SELECT DISTINCT zip5, hcpcs FROM read_parquet({screen.lit(out)}) "
                       "WHERE hcpcs = '00100'").fetchone() == ("00501", "00100")
    screen.score(con, out)
    scores = dict(con.execute("SELECT npi, volume FROM scores").fetchall())
    assert scores["2000000001"] > 3, "outlier should stand out"
    assert scores["2000000005"] == 0, "a peer group under 10 gives no score"
    screen.label(con, write("leie.csv", leie_header, leie))
    labels = dict(con.execute("SELECT npi, fraud FROM labelled").fetchall())
    assert labels["2000000001"] == 1
    assert not {"2000000002", "2000000003", "2000000004"} & labels.keys()
    ap, top = screen.evaluate(con, "volume", ks=(1,))
    assert ap == 1.0 and top == [1]
    screen.label(con, Path(d) / "leie.csv", until=2022)
    known = dict(con.execute("SELECT npi, fraud FROM labelled").fetchall())
    assert known["2000000001"] == 0, "a 2023 exclusion is unknown in 2022"
print("ok")
