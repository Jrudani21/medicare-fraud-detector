"""Add Part D prescribing features. Choose a setup on early years, then test it once.

python scripts/partd.py load CSV YEAR  # convert a Part D by Provider file
python scripts/partd.py dev            # train 2019, score 2020: all candidates
python scripts/partd.py final NAME     # train 2020, score 2022: the chosen one only
"""
import sys

import duckdb
import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from xgboost import XGBClassifier

import screen
import train

DATA = "data/real/cms"
LEIE = "data/real/leie/UPDATED.csv"
PART_B = ["ln(1 + total_spend)", "volume", "repeat", "markup"]
PART_D = ["ln(1 + drug_cost)", "z_opioid", "z_cost_per_bene", "z_claims_per_bene",
          "opioid_rate", "la_opioid_rate", "brand_share", "risk_score", "has_partd"]
FEATURE_SETS = {"b": PART_B, "bd": PART_B + PART_D}


def xgb(min_child_weight):
    return lambda: XGBClassifier(n_estimators=200, max_depth=3, learning_rate=0.05,
                                 min_child_weight=min_child_weight, subsample=0.8, random_state=0)


MODELS = {
    "logistic": lambda: make_pipeline(StandardScaler(), LogisticRegression(max_iter=1000)),
    "xgb5": xgb(5),
    "xgb01": xgb(0.1),
}


def merge(con, partd):
    """Replace `scores` (Part B) with one row per provider across Part B and Part D."""
    def num(c):
        return f"try_cast({c} AS DOUBLE)"

    peers = ", ".join(
        f"CASE WHEN count({s}) OVER w >= {screen.MIN_PEERS} AND stddev_samp({s}) OVER w > 0 "
        f"THEN ({s} - avg({s}) OVER w) / stddev_samp({s}) OVER w END AS z_{s}"
        for s in ["opioid", "cost_per_bene", "claims_per_bene"])
    con.execute(f"""
        CREATE OR REPLACE TABLE rx AS
        WITH base AS (
            SELECT Prscrbr_NPI AS npi, Prscrbr_Last_Org_Name AS last, Prscrbr_First_Name AS first,
                   Prscrbr_State_Abrvtn AS state, Prscrbr_Type AS specialty,
                   {num('Tot_Drug_Cst')} AS drug_cost,
                   {num('Opioid_Prscrbr_Rate')} AS opioid_rate,
                   {num('Opioid_LA_Prscrbr_Rate')} AS la_opioid_rate,
                   {num('Brnd_Tot_Drug_Cst')} / nullif({num('Tot_Drug_Cst')}, 0) AS brand_share,
                   {num('Bene_Avg_Risk_Scre')} AS risk_score,
                   {num('Opioid_Prscrbr_Rate')} AS opioid,
                   ln(nullif({num('Tot_Drug_Cst')} / nullif({num('Tot_Benes')}, 0), 0)) AS cost_per_bene,
                   ln(nullif({num('Tot_Clms')} / nullif({num('Tot_Benes')}, 0), 0)) AS claims_per_bene
            FROM read_parquet({screen.lit(partd)})
        )
        SELECT *, {peers} FROM base WINDOW w AS (PARTITION BY specialty)
    """)
    con.execute("""
        CREATE OR REPLACE TABLE scores AS
        SELECT coalesce(b.year, (SELECT max(year) FROM scores)) AS year,
               coalesce(b.npi, d.npi) AS npi, coalesce(b.last, d.last) AS last,
               coalesce(b.first, d.first) AS first, coalesce(b.state, d.state) AS state,
               coalesce(b.total_spend, 0) AS total_spend, coalesce(b.volume, 0) AS volume,
               coalesce(b.repeat, 0) AS repeat, coalesce(b.markup, 0) AS markup,
               coalesce(d.drug_cost, 0) AS drug_cost, coalesce(d.z_opioid, 0) AS z_opioid,
               coalesce(d.z_cost_per_bene, 0) AS z_cost_per_bene,
               coalesce(d.z_claims_per_bene, 0) AS z_claims_per_bene,
               coalesce(d.opioid_rate, 0) AS opioid_rate,
               coalesce(d.la_opioid_rate, 0) AS la_opioid_rate,
               coalesce(d.brand_share, 0) AS brand_share,
               coalesce(d.risk_score, 0) AS risk_score,
               (d.npi IS NOT NULL)::INTEGER AS has_partd
        FROM scores b FULL OUTER JOIN rx d USING (npi)
    """)


def load_year(con, year, until=9999):
    screen.score(con, f"{DATA}/svc_{year}.parquet")
    merge(con, f"{DATA}/partd_{year}.parquet")
    screen.label(con, LEIE, until)
    cols = ", ".join(f"{f} AS f{i}" for i, f in enumerate(PART_B + PART_D))
    d = con.execute(f"SELECT {cols}, total_spend, total_spend + drug_cost AS all_spend, fraud, "
                    "ascii(md5(npi)) % 2 AS half FROM labelled ORDER BY npi").fetchnumpy()
    x = np.column_stack([np.asarray(d[f"f{i}"], dtype=float) for i in range(len(PART_B + PART_D))])
    return {"x": x, "y": np.asarray(d["fraud"]), "half": np.asarray(d["half"]),
            "billing_spend": np.asarray(d["total_spend"]), "all_spend": np.asarray(d["all_spend"])}


def candidate(name, tr, te):
    model, features = name.split("-")
    n = len(FEATURE_SETS[features])  # Part B columns come first
    return train.out_of_half((tr["x"][:, :n], tr["y"], tr["half"], None),
                             (te["x"][:, :n], te["y"], te["half"], None), MODELS[model])


def report(name, s, y):
    order = np.argsort(-s, kind="stable")
    top = [int(y[order[:k]].sum()) for k in (100, 500, 1000)]
    ap = train.average_precision(train.negatives_above(s, y))
    print(f"{name:14} AP {ap:.5f}  top100/500/1000 {top}")
    return ap


if __name__ == "__main__":
    mode = sys.argv[1]
    if mode == "load":
        source = f"read_csv({screen.lit(sys.argv[2])}, header=true, all_varchar=true)"
        duckdb.execute(f"COPY (SELECT * FROM {source}) TO "
                       f"{screen.lit(f'{DATA}/partd_{int(sys.argv[3])}.parquet')} (FORMAT parquet)")
        sys.exit()
    names = [f"{m}-{f}" for m in MODELS for f in FEATURE_SETS] if mode == "dev" else [sys.argv[2]]
    train_year, test_year = (2019, 2020) if mode == "dev" else (2020, 2022)
    con = duckdb.connect()
    # the final run trains only on exclusions known by the test year
    until = test_year if mode == "final" else 9999
    tr, te = load_year(con, train_year, until), load_year(con, test_year)
    y = te["y"]
    print(f"train {train_year}: {tr['y'].sum()} fraud | test {test_year}: {len(y):,} providers, {y.sum()} fraud")
    for base in ("billing_spend", "all_spend"):
        report(base, te[base], y)
    for name in names:
        s = candidate(name, tr, te)
        report(name, s, y)
        if mode == "final":
            for base in ("billing_spend", "all_spend"):
                low, high = train.interval(train.negatives_above(s, y), train.negatives_above(te[base], y))
                print(f"AP minus {base}, 95% range {low:+.5f} to {high:+.5f}")
