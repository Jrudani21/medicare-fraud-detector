"""Count how many OIG exclusion (LEIE) records can label CMS providers.

python scripts/count_labels.py LEIE.csv [CMS.csv YEAR]
"""
import csv
import sys
from collections import Counter


def read(path):
    with open(path, newline="", encoding="utf-8-sig", errors="replace") as f:
        yield from csv.DictReader(f)


def excluded_npis(rows):
    """Return (total rows, {npi: (earliest exclusion year, type)})."""
    total, found = 0, {}
    for row in rows:
        total += 1
        npi = row["NPI"].strip()
        if len(npi) != 10 or not npi.isdigit() or not int(npi):
            continue
        entry = (int(row["EXCLDATE"][:4]), row["EXCLTYPE"].strip())
        found[npi] = min(entry, found.get(npi, entry))
    return total, found


def main(leie, cms=None, year=None):
    total, found = excluded_npis(read(leie))
    print(f"LEIE rows: {total:,}")
    print(f"distinct valid NPIs: {len(found):,}")
    if cms:
        year = int(year)
        seen = {r["Rndrng_NPI"] for r in read(cms)}
        usable = [found[n] for n in seen & found.keys() if found[n][0] > year]
        print(f"CMS {year} providers: {len(seen):,}")
        print(f"excluded after {year} and billing in {year}: {len(usable):,}")
        for kind, n in Counter(t for _, t in usable).most_common():
            print(f"  {kind}: {n:,}")


if __name__ == "__main__":
    main(*sys.argv[1:])
