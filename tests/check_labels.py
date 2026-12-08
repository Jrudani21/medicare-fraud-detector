"""python tests/check_labels.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from count_labels import excluded_npis

rows = [
    {"NPI": npi, "EXCLDATE": date, "EXCLTYPE": "1128a1"}
    for npi, date in [
        ("0000000000", "20200101"),
        ("0", "20200101"),
        ("", "20200101"),
        ("12345", "20200101"),
        ("1234567890", "20230501"),
        ("1234567890", "20190501"),
    ]
]
total, found = excluded_npis(rows)
assert total == 6
assert found == {"1234567890": (2019, "1128a1")}
print("ok")
