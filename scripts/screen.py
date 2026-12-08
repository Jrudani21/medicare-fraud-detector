"""Peer-outlier screen on the CMS by Provider and Service file, checked against LEIE.

python scripts/screen.py load CMS.csv YEAR OUT.parquet
python scripts/screen.py eval OUT.parquet LEIE.csv

Prints aggregate numbers only, never provider names or NPIs.
"""
import sys

import duckdb

TEXT = {"Rndrng_NPI": "npi", "Rndrng_Prvdr_Last_Org_Name": "last", "Rndrng_Prvdr_First_Name": "first",
        "Rndrng_Prvdr_State_Abrvtn": "state", "Rndrng_Prvdr_Zip5": "zip5",
        "Rndrng_Prvdr_Type": "specialty", "HCPCS_Cd": "hcpcs", "Place_Of_Srvc": "place"}
NUMBERS = ["Tot_Benes", "Tot_Srvcs", "Tot_Bene_Day_Srvcs", "Avg_Sbmtd_Chrg",
           "Avg_Mdcr_Alowd_Amt", "Avg_Mdcr_Stdzd_Amt"]
# Social Security Act 1128 exclusion types tied to fraud or program crimes
FRAUD_TYPES = ("1128a1", "1128a3", "1128b1", "1128b6", "1128b7")
SIGNALS = ["volume", "repeat", "markup"]
MIN_PEERS = 10


def lit(path):
    return "'" + str(path).replace("'", "''") + "'"


def load(con, csv, year, out):
    cols = [f'"{k}" AS {v}' for k, v in TEXT.items()]
    cols += [f'CAST("{c}" AS DOUBLE) AS {c.lower()}' for c in NUMBERS]
    source = f"read_csv({lit(csv)}, header=true, all_varchar=true)"
    con.execute(f"COPY (SELECT {int(year)} AS year, {', '.join(cols)} FROM {source}) "
                f"TO {lit(out)} (FORMAT parquet)")
    rows_in = con.execute(f"SELECT count(*) FROM {source}").fetchone()[0]
    rows_out = con.execute(f"SELECT count(*) FROM read_parquet({lit(out)})").fetchone()[0]
    assert rows_in == rows_out, (rows_in, rows_out)
    return rows_out


def score(con, parquet):
    """One row per provider: spend-weighted share of how far above peers each signal is."""
    peer = "PARTITION BY year, specialty, hcpcs, place"
    z = ", ".join(
        f"CASE WHEN count(*) OVER w >= {MIN_PEERS} AND stddev_samp({s}) OVER w > 0 "
        f"THEN greatest(({s} - avg({s}) OVER w) / stddev_samp({s}) OVER w, 0) END AS z_{s}"
        for s in SIGNALS)
    agg = ", ".join(
        f"coalesce(sum(z_{s} * spend) / nullif(sum(spend) FILTER (z_{s} IS NOT NULL), 0), 0) AS {s}"
        for s in SIGNALS)
    con.execute(f"""
        CREATE OR REPLACE TABLE scores AS
        WITH lines AS (
            SELECT year, npi, last, first, state, specialty, hcpcs, place,
                   tot_srvcs * avg_mdcr_stdzd_amt AS spend,
                   ln(nullif(tot_srvcs / nullif(tot_benes, 0), 0)) AS volume,
                   ln(nullif(tot_srvcs / nullif(tot_bene_day_srvcs, 0), 0)) AS repeat,
                   ln(nullif(avg_sbmtd_chrg / nullif(avg_mdcr_alowd_amt, 0), 0)) AS markup
            FROM read_parquet({lit(parquet)})
        ), z AS (
            SELECT *, {z} FROM lines WINDOW w AS ({peer})
        )
        SELECT year, npi, any_value(last) AS last, any_value(first) AS first,
               any_value(state) AS state, sum(spend) AS total_spend, {agg}
        FROM z GROUP BY year, npi
    """)
    con.execute("ALTER TABLE scores ADD COLUMN combined DOUBLE")
    con.execute(f"UPDATE scores SET combined = ({' + '.join(SIGNALS)}) / {len(SIGNALS)}")


def label(con, leie, until=9999):
    """fraud = 1: excluded after the billing year for a fraud type. Other possible matches are dropped.

    until: ignore exclusions dated after this year, so training only knows what was known then.
    """
    con.execute(f"""
        CREATE OR REPLACE TABLE leie AS
        SELECT trim(NPI) AS npi, upper(trim(LASTNAME)) AS last, upper(trim(FIRSTNAME)) AS first,
               upper(trim(STATE)) AS state, trim(EXCLTYPE) AS type,
               CAST(substr(EXCLDATE, 1, 4) AS INTEGER) AS excl_year
        FROM read_csv({lit(leie)}, header=true, all_varchar=true)
        WHERE CAST(substr(EXCLDATE, 1, 4) AS INTEGER) <= {int(until)}
    """)
    types = ", ".join(f"'{t}'" for t in FRAUD_TYPES)
    con.execute(f"""
        CREATE OR REPLACE TABLE labelled AS
        WITH by_npi AS (
            SELECT npi, min(excl_year) AS excl_year, arg_min(type, excl_year) AS type
            FROM leie WHERE regexp_full_match(npi, '[0-9]{{10}}') AND npi <> '0000000000'
            GROUP BY npi
        ), by_name AS (
            SELECT DISTINCT last, first, state FROM leie
            WHERE NOT regexp_full_match(npi, '[1-9][0-9]{{9}}') AND last <> ''
        )
        SELECT s.*, coalesce(n.excl_year > s.year AND n.type IN ({types}), false)::INTEGER AS fraud
        FROM scores s
        LEFT JOIN by_npi n USING (npi)
        WHERE (n.npi IS NOT NULL AND n.excl_year > s.year AND n.type IN ({types}))
           OR (n.npi IS NULL AND NOT EXISTS (
                SELECT 1 FROM by_name b WHERE b.last = upper(s.last)
                  AND b.first = upper(s.first) AND b.state = s.state))
    """)


def evaluate(con, column, ks=(100, 500, 1000)):
    """Average precision and hits in the top K. Ties break on a hash so reruns match."""
    ranked = (f"SELECT fraud, row_number() OVER (ORDER BY {column} DESC, md5(npi)) AS pos "
              "FROM labelled")
    ap = con.execute(f"""
        SELECT avg(hits / pos) FROM (
            SELECT fraud, pos, sum(fraud) OVER (ORDER BY pos) AS hits FROM ({ranked})
        ) WHERE fraud = 1
    """).fetchone()[0]
    top = [con.execute(f"SELECT sum(fraud) FROM ({ranked}) WHERE pos <= {k}").fetchone()[0]
           for k in ks]
    return ap, top


if __name__ == "__main__":
    con = duckdb.connect()
    command, *args = sys.argv[1:]
    if command == "load":
        print(f"rows: {load(con, *args):,}")
    else:
        parquet, leie = args
        score(con, parquet)
        label(con, leie)
        total, fraud = con.execute("SELECT count(*), sum(fraud) FROM labelled").fetchone()
        print(f"providers: {total:,} | fraud labels: {fraud:,} | random AP: {fraud / total:.5f}")
        print("score         AP       lift  top100 top500 top1000")
        for column in ["total_spend", *SIGNALS, "combined"]:
            ap, top = evaluate(con, column)
            print(f"{column:12} {ap:.5f} {ap / (fraud / total):6.1f}x "
                  + " ".join(f"{h:6}" for h in top))
