# [🏥 Medicare Cross-Country Provider Fraud Detector](https://medicare-fraud-detector.streamlit.app/)

> **Can SQL alone identify providers billing Medicare from two countries at the same time?**  
> Overlap detection, risk scoring, and charge benchmarking across 9,936 synthetic CMS claims surfaced in a live Streamlit dashboard.

The dashboard is a **synthetic demo**. On real public CMS data, no method here detects fraud reliably: see [Real data results](#real-data-results).

![The dashboard running on synthetic data: 2,000 providers, 200 flagged, 136 high risk, with bar charts of flagged providers by foreign country and average charge inflation by country](docs/img/dashboard.png)

*Synthetic claims: the counts describe the generated data, not real providers.*

---

## 📋 Table of Contents
- [Problem](#problem)
- [Data](#data)
- [Methods](#methods)
- [Key Results](#key-results)
- [Real data results](#real-data-results)
- [Business Insights](#business-insights)
- [How to Reproduce](#how-to-reproduce)
- [What I'd Do Next](#what-id-do-next)

---

## Problem

This demo models an **illustrative pattern**: one provider billing from a US address and a foreign country during **overlapping date windows**. [Medicare generally does not pay for care outside the US](https://www.medicare.gov/publications/11037-medicare-coverage-outside-the-united-states.pdf), but I found no official report describing this exact scheme.

This project detects that pattern end-to-end:

1. Flag every NPI with overlapping US and foreign billing windows (SQL self-join)
2. Score each flagged provider on severity   overlap pairs, overlap days, charge inflation, payment volume
3. Benchmark foreign charges against the US average for the same HCPCS code and specialty
4. Surface all findings in an interactive 5-tab Streamlit dashboard with Plotly charts

---

## Data

| Property | Detail |
|---|---|
| **Source** | [CMS Medicare Physician & Other Practitioners by Provider and Service (PUF)](https://data.cms.gov/provider-summary-by-type-of-service/medicare-physician-other-practitioners/medicare-physician-other-practitioners-by-provider-and-service) |
| **Included dataset** | Synthetic   9,936 claims · 2,000 NPIs (`data/claims.csv`) |
| **Generator** | `data/generate.py`   real HCPCS codes, NPI format, CMS-benchmarked payment amounts |
| **Storage** | SQLite (`data/claims.db`) |
| **Synthetic only** | The public CMS file has no claim ID or claim dates, so these claim-level queries cannot run on it. The synthetic table adds `clm_id`, `clm_from_dt` and `clm_thru_dt` |

### Schema (`queries/01_schema.sql`)

| Column | Type | Description |
|---|---|---|
| `rndrng_npi` | TEXT | 10-digit National Provider Identifier |
| `rndrng_prvdr_cntry` | TEXT | Country of provider address (US or ISO code) |
| `rndrng_prvdr_state_abrvtn` | TEXT | US state (blank for foreign claims) |
| `rndrng_prvdr_type` | TEXT | Provider specialty |
| `hcpcs_cd` | TEXT | Procedure code billed |
| `clm_from_dt` / `clm_thru_dt` | DATE | Claim date window |
| `avg_sbmtd_chrg` | REAL | Average submitted charge ($) |
| `avg_mdcr_alowd_amt` | REAL | Average Medicare allowed amount ($) |
| `avg_mdcr_pymt_amt` | REAL | Average Medicare payment ($) |

---

## Methods

### SQL Pipeline (`queries/`)

| File | What It Does |
|---|---|
| `01_schema.sql` | Create `cms_claims` table with CMS PUF column names and indexes on NPI, country, and dates |
| `02_overlap_detection.sql` | Self-join on same NPI   one US claim, one foreign claim   with overlapping `clm_from_dt / clm_thru_dt` windows |
| `03_risk_scoring.sql` | Score every flagged NPI: +3 per pair · +1 per overlap day (cap 15) · +2 if charge ratio > 5× · +2 if payments > $10k · +3 if 3+ countries |
| `04_country_pair_summary.sql` | Aggregate fraud signals by foreign country   flagged providers, overlap instances, charge inflation, $ at risk |
| `05_specialty_benchmark.sql` | Compare foreign payments to the US average for the same HCPCS + specialty; flag anything ≥ 2× as INFLATED |
| `06_peer_outliers.sql` | Rule-free screen: z-score of each provider's average charge ratio against peers in the same specialty |

**Core fraud detection logic** (`02_overlap_detection.sql`):

```sql
SELECT a.rndrng_npi, a.rndrng_prvdr_last_org_name AS provider_name,
       b.rndrng_prvdr_cntry AS foreign_country,
       (MIN(a.clm_thru_dt, b.clm_thru_dt) -
        MAX(a.clm_from_dt, b.clm_from_dt)) AS overlap_days,
       ROUND(b.avg_sbmtd_chrg / NULLIF(b.avg_mdcr_alowd_amt, 0), 2) AS foreign_charge_ratio
FROM cms_claims AS a
JOIN cms_claims AS b
    ON  a.rndrng_npi         = b.rndrng_npi   -- same provider
    AND a.clm_id             < b.clm_id        -- avoid duplicate pairs
    AND a.rndrng_prvdr_cntry = 'US'            -- one side US
    AND b.rndrng_prvdr_cntry != 'US'           -- other side foreign
    AND a.clm_from_dt        <= b.clm_thru_dt  -- date overlap
    AND b.clm_from_dt        <= a.clm_thru_dt
ORDER BY overlap_days DESC, foreign_charge_ratio DESC;
```

**Risk score formula** (`03_risk_scoring.sql`):

```
Score = (pairs × 3)
      + MIN(total_overlap_days, 15)
      + 2  if max_charge_ratio > 5.0
      + 2  if total_suspicious_payment > $10,000
      + 3  if distinct_countries ≥ 3

HIGH   ≥ 12  →  OIG referral recommended
MEDIUM  6–11  →  Enhanced monitoring
LOW    < 6   →  Flag for review
```

### Streamlit Dashboard (`app.py`)

| Tab | Content |
|---|---|
| 🌍 **Foreign Country Risk** | Side-by-side bar charts   flagged providers and avg charge inflation ratio by country |
| 👤 **Flagged Providers** | Filterable NPI-level risk table   risk level, score, $ at risk, overlap days, foreign countries |
| 📋 **Claim Pairs** | Drill into overlapping US ↔ foreign claim pairs; Plotly timeline per NPI |
| 📊 **Charge Benchmarks** | INFLATED claims table   foreign payment vs US specialty average for same HCPCS |
| 📈 **Risk Distribution** | Pie chart by risk level · score histogram · suspicious $ at risk by specialty |

Sidebar filters: **Risk Level** · **Specialty** · **Min Overlap Days**

---

## Key Results

### Detection Summary (Synthetic Data)

| Metric | Result |
|---|---|
| Providers analysed | 2,000 NPIs |
| **Flagged as suspicious** | **200 NPIs (10%)**, every one a planted fraud provider |
| HIGH risk (OIG referral level) | 136 NPIs (MEDIUM 42, LOW 22) |
| **Total Medicare $ at risk** | **$854,792** across flagged providers |
| Highest charge inflation | 5–6× the Medicare allowed amount |
| Most inflated foreign countries | India · Nigeria · Ghana |

### Risk Score Breakdown

| Risk Level | Threshold | Action |
|---|---|---|
| **HIGH** | Score ≥ 12 | OIG referral recommended |
| **MEDIUM** | Score 6–11 | Enhanced monitoring |
| **LOW** | Score < 6 | Flag for review |

### Charge Benchmarking

Foreign claims billed at **≥ 2× the US specialty average** for the same HCPCS code are flagged as INFLATED. Top charge ratios by country (query 04):

| Country | Avg Charge Ratio (Submitted ÷ Allowed) |
|---|---|
| India | 5.55× |
| Nigeria | 5.54× |
| Ghana | 5.44× |

---

## Business Insights

| Finding | Implication |
|---|---|
| Date overlap is physically impossible | On claim-level data a self-join gives a strong lead; shared or mistaken identifiers can still cause false positives |
| Charge ratio amplifies signal | Foreign claims inflated > 5× alongside date overlap is a near-certain phantom billing indicator |
| Country-level aggregation enables triage | Investigators can prioritise by country, not NPI-by-NPI |
| Risk score enables ranked investigation | Sort HIGH → MEDIUM → LOW; allocate OIG resources accordingly |
| Public CMS files are annual summaries | Real-data screening needs peer comparison, not date overlap |

---

## How to Reproduce

### 1. Install dependencies
```bash
pip install -r requirements.txt
```

### 2. Load data into SQLite
```bash
sqlite3 data/claims.db
.mode csv
.import data/claims.csv cms_claims
.quit
```

Or rebuild the database from the CSV in one step (keeps `claims.db` and `claims.csv` in sync):
```bash
python data/build_db.py
```

### 3. Run a query
```bash
sqlite3 data/claims.db < queries/02_overlap_detection.sql
```

### 3b. Run the checks
```bash
python tests/check.py
```

### 4. Launch the dashboard
```bash
streamlit run app.py
```

### 5. Real CMS data
The dashboard and `queries/` run on synthetic data only: the [public CMS file](https://data.cms.gov/provider-summary-by-type-of-service/medicare-physician-other-practitioners/medicare-physician-other-practitioners-by-provider-and-service) has no claim ID or dates ([data dictionary](https://data.cms.gov/sites/default/files/2025-03/bbb1e50e-5ba8-42ed-b072-18368b6f37f9/MUP_PHY_RY25_20250312_DD_PRV_SVC_508.pdf)). Real data is handled by the separate scripts described under [Real data results](#real-data-results).

---

## Real data results

**Question:** can public annual CMS data find providers who are later excluded for fraud?
**Answer:** only weakly. Not well enough to act on.

**Data:** CMS Physician & Other Practitioners (by Provider and Service), CMS Part D Prescribers (by Provider), and the
[OIG exclusion list](https://oig.hhs.gov/exclusions/) (LEIE), downloaded in December 2026.

**Fraud label:** excluded after the billing year under
[authority](https://oig.hhs.gov/exclusions/authorities.asp) 1128(a)(1), (a)(3), (b)(1), (b)(6) or (b)(7), matched by NPI.
Other possible matches are removed rather than counted as clean.

### 2021 billing only (1,120,035 providers, 260 fraud labels)

Models learn from 2020 on one half of providers and score 2021 for the other half.

| Ranked by | Found in top 100 | Top 500 | Top 1,000 | Average precision |
|---|---|---|---|---|
| Total Medicare spend | 3 | 4 | 4 | 0.00104 |
| Peer z-score, services per patient | 1 | 1 | 2 | 0.00075 |
| Peer z-score, charge markup | 0 | 0 | 0 | 0.00021 |
| Peer z-scores combined | 0 | 1 | 2 | 0.00048 |
| Logistic regression | 1 | 2 | 5 | 0.00116 |
| XGBoost | 0 | 1 | 2 | 0.00080 |
| Random order | | | | 0.00023 |

Neither model measurably beat ranking by spend, even though their training labels included later exclusions, which if anything favours them.

### 2022 with Part D added (1,707,674 providers, 310 fraud labels)

Six setups were compared on 2019 and 2020; the best one was then tested on 2022.
Training uses only exclusions dated by 2022.

| Ranked by | Found in top 100 | Top 500 | Top 1,000 | Average precision |
|---|---|---|---|---|
| Billing spend | 0 | 0 | 1 | 0.00027 |
| Billing plus drug spend | 0 | 0 | 0 | 0.00027 |
| XGBoost with Part D features | 1 | 1 | 1 | 0.00102 |
| Random order | | | | 0.00018 |

The model scores above spend, but the gain rests on very few cases and its 95% bootstrap range starts at about zero.

### Limits

- Exclusion is a narrow label. Providers never excluded are not proven clean.
- Most exclusion records have no NPI (8,844 distinct valid NPIs in 84,224 rows).
- One current exclusion file is used, so reinstated providers are missing.
- CMS removes small patient counts, and the files cover Original Medicare and Part D summaries, not claims.
- The bootstrap resamples fraud cases only, so its range is probably too narrow.
- 2022 was evaluated twice (the second time to remove future labels from training). Further work needs a new year.
- A score is a lead for human review, never evidence of fraud. No real provider is named here.

### Reproduce

Put the CMS and LEIE files under `data/real/` (git-ignored), then:

```bash
pip install -r requirements-analysis.txt
python scripts/screen.py load <by_provider_and_service.csv> <year> data/real/cms/svc_<year>.parquet
python scripts/partd.py load <partd_by_provider.csv> <year>
python scripts/screen.py eval data/real/cms/svc_2021.parquet data/real/leie/UPDATED.csv
python scripts/train.py data/real/cms/svc_2020.parquet data/real/cms/svc_2021.parquet data/real/leie/UPDATED.csv
python scripts/partd.py dev
python scripts/partd.py final xgb01-bd
```

---

## Evaluation and corrections

The data generator also writes `data/labels.csv` (the planted fraud NPIs), so detection can be scored.
`tests/check.py` prints these numbers and asserts the invariants behind them.

| Detector | Flagged | Precision | Recall |
|---|---|---|---|
| Overlap rule (queries 02/03) | 200 | 1.00 | 1.00 |
| Peer-outlier screen, z ≥ 1.0 | 201 | 0.83 | 0.83 |
| Peer-outlier screen, z ≥ 2.0 | 107 | 0.99 | 0.53 |
| Peer-outlier screen, z ≥ 3.0 | 49 | 1.00 | 0.24 |

**Read this with care.** The overlap rule scores perfectly because the generator plants exactly that pattern, so
it is a test of the plumbing, not of real-world accuracy. The peer-outlier screen never looks at country or dates,
so its 0.83 / 0.83 at z ≥ 1 is the more honest signal that the charge-ratio feature carries information.

Corrections made when this was re-run:
- `overlap_days` was always 0. SQLite subtracted two ISO date strings as numbers, which compares only the year. It now uses `julianday()`, so the "+1 per overlap day" score term works.
- `claims.db` was older than `claims.csv` (9,976 claims against 9,936) and the dashboard reads the database. It is rebuilt with `data/build_db.py`.
- The headline numbers above (previously 18 flagged, 7 HIGH, $46,000+) came from that stale database and the broken overlap term, and are replaced.

## How the field approaches this

- **Outlier-first screening.** Program-integrity units describe a first pass that finds providers who are statistical outliers among their peers, then investigators gather evidence ([Texas HHSC OIG](https://oig.hhs.texas.gov/about-us/news/data-analytics-strengthens-oig-process)). Query 06 is a small version of that.
- **Impossible days.** Services adding up to more than 24 hours on one date of service are a standard red flag; this data has no units or times, so it is not testable here.
- **Supervised models need labels.** Published Part B work labels providers from the OIG exclusion list (LEIE) and handles extreme class imbalance by undersampling; Random Forest reached an AUC of 0.873 at a 90:10 class mix ([Part B study on PMC](https://pmc.ncbi.nlm.nih.gov/articles/PMC6120851)). Excluded providers tend to be prosecuted for overt fraud, so those labels can miss subtler schemes.
- **Predictive analytics at CMS.** The Fraud Prevention System's savings were disputed: CMS reported a 5:1 return, while OIG's adjusted figure was $1.34 per dollar ([OIG, 2017](https://www.oversight.gov/sites/default/files/oig-reports/11500509.pdf)). Whatever the model, track outcomes.

## What I'd Do Next
- Get claim-level data (dates and patients), which date-overlap and impossible-day checks need
- If annual data is used again, add history and shared-address features and test on a year not yet used
- Check the CMS preclusion list as a second source of labels
- Add a **geospatial choropleth** mapping suspicious $ at risk by US state and foreign country
- Build a **PDF investigation report** export directly from the dashboard per flagged NPI

---

*The two-country pattern is illustrative. Data: synthetic for the dashboard; public CMS and OIG files for the real-data results.*
