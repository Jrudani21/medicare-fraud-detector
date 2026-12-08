"""Logistic regression and XGBoost challengers to the total-spend ranking.

python scripts/train.py TRAIN.parquet TEST.parquet LEIE.csv

Each half of providers (by NPI hash) is scored by a model trained on the other half
in the earlier year. Prints aggregate numbers only.
"""
import sys

import duckdb
import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from xgboost import XGBClassifier

import screen

FEATURES = ["ln(1 + total_spend)", "volume", "repeat", "markup"]


def table(con, parquet, leie):
    screen.score(con, parquet)
    screen.label(con, leie)
    cols = ", ".join(f"{f} AS f{i}" for i, f in enumerate(FEATURES))
    d = con.execute(f"SELECT {cols}, total_spend, fraud, ascii(md5(npi)) % 2 AS half "
                    "FROM labelled ORDER BY npi").fetchnumpy()
    x = np.column_stack([d[f"f{i}"] for i in range(len(FEATURES))])
    return x, np.asarray(d["fraud"]), np.asarray(d["half"]), np.asarray(d["total_spend"])


MODELS = {
    "logistic": lambda: make_pipeline(StandardScaler(), LogisticRegression(max_iter=1000)),
    # fixed before seeing test results; do not tune against the test year
    "xgboost": lambda: XGBClassifier(n_estimators=200, max_depth=3, learning_rate=0.05,
                                     min_child_weight=5, subsample=0.8, random_state=0),
}


def out_of_half(train, test, make):
    x, y, half, _ = train
    x2, _, half2, _ = test
    scores = np.zeros(len(x2))
    for h in (0, 1):
        model = make()
        model.fit(x[half != h], y[half != h])
        scores[half2 == h] = model.predict_proba(x2[half2 == h])[:, 1]
    return scores


def negatives_above(scores, y):
    neg = np.sort(scores[y == 0])
    return len(neg) - np.searchsorted(neg, scores[y == 1], side="right")


def average_precision(above):
    above = np.sort(above)
    hits = np.arange(1, len(above) + 1)
    return float(np.mean(hits / (hits + above)))


def interval(model_above, base_above, reps=2000):
    """95% bootstrap range of the AP difference, resampling the fraud cases."""
    rng = np.random.default_rng(0)
    n = len(model_above)
    diffs = []
    for _ in range(reps):
        i = rng.integers(0, n, n)
        diffs.append(average_precision(model_above[i]) - average_precision(base_above[i]))
    return np.percentile(diffs, [2.5, 97.5])


if __name__ == "__main__":
    train_path, test_path, leie = sys.argv[1:]
    con = duckdb.connect()
    train = table(con, train_path, leie)
    test = table(con, test_path, leie)
    y, spend = test[1], test[3]
    print(f"train fraud labels: {train[1].sum()} | test: {len(y):,} providers, {y.sum()} fraud")
    scores = {"total_spend": spend}
    scores.update({name: out_of_half(train, test, make) for name, make in MODELS.items()})
    base = negatives_above(spend, y)
    for name, s in scores.items():
        order = np.argsort(-s, kind="stable")
        top = [int(y[order[:k]].sum()) for k in (100, 500, 1000)]
        above = negatives_above(s, y)
        line = f"{name:12} AP {average_precision(above):.5f}  top100/500/1000 {top}"
        if name != "total_spend":
            low, high = interval(above, base)
            line += f"  AP minus spend, 95% range {low:+.5f} to {high:+.5f}"
        print(line)
