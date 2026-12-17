# CRM Lifecycle ETL (Furnishka assignment)

A nightly ETL pipeline that cleans five messy CRM extracts, works out where each
lead sits in the customer lifecycle, and routes it to exactly one team with a
priority and a plain-English reason. Built with **Python 3.9+ standard library
and `sqlite3` only** (no pandas); `pytest` is used only for the tests.

- **Part A** (lifecycle design): [`docs/lifecycle_design.md`](docs/lifecycle_design.md)
- **Part B** (pipeline): [`src/`](src/)
- **Part C** (analytics, with results): [`sql/analytics.sql`](sql/analytics.sql)
- **Part D** (tests + operations): [`tests/`](tests/) and [`docs/decisions.md`](docs/decisions.md)
- Data problems, assumptions, trade-offs: [`docs/decisions.md`](docs/decisions.md)

## Setup and run (Windows PowerShell)

> **Note on the data:** the five raw CSVs are intentionally **not included** in
> this repository, because the brief says the synthetic data must not be
> published. Before running the pipeline, a reviewer should copy the five files
> (`leads.csv`, `activities.csv`, `opportunities.csv`, `orders.csv`,
> `tickets.csv`) into `data/raw/`.

From a clean checkout, in the project root:

```powershell
# 1. Create and activate a virtual environment
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# 2. Install pytest (the only third-party dependency, for tests only)
pip install pytest

# 3. Run the pipeline. 2026-11-16 is "today" for this dataset.
python -m src.pipeline --as-of 2026-11-16

# 4. Run the tests
python -m pytest
```

The pipeline reads from `data/raw/` and writes everything to `output/`. It never
reads the system clock — the `--as-of` date is always passed in, so every run is
reproducible.

> On macOS / Linux the only difference is activating the venv with
> `source .venv/bin/activate`.

## What it produces (in `output/`)

| Path | Contents |
|---|---|
| `warehouse.db` | SQLite warehouse: clean tables, `lead_merge_map`, `lead_scores`, `lead_lifecycle` (dated snapshot), `rejects`, `run_summary` |
| `queues/*.csv` | One work-queue file per team (all 9, even if empty), sorted by priority then score |
| `rejects.csv` | Every quarantined row with source file, row id, reason code and message |
| `run_log.txt` | Row counts at every stage, plus leads-per-team and rejects-by-reason |

## How it works

```
read → clean → reject → de-duplicate → score → classify/route → load
```

1. **Extract** — read the five CSVs as text (`src/extract.py`).
2. **Clean** — validate and normalise emails, phones, dates (3 formats,
   day-first), amounts, country and status; bad rows become rejects with a
   reason (`src/clean.py`).
3. **De-duplicate** — merge leads sharing an email, keep one survivor, re-point
   child rows, keep a mapping table (`src/dedupe.py`).
4. **Score** — weight activities by intent and recency, cap at 100 (`src/score.py`).
5. **Classify** — first-match-wins routing to one stage and team (`src/classify.py`).
6. **Load** — write the warehouse (one transaction) and the CSV files (`src/load.py`).

All thresholds, weights and team names live in **`config/rules.json`**, which
carries a `rules_version` stamped onto every lifecycle snapshot — so a rule can
change without rewriting history (see `docs/decisions.md`, Part D).

## Idempotency

Running the pipeline twice gives byte-identical CSVs, run log and warehouse
contents. Rebuilt tables are dropped and recreated in one transaction; snapshot
tables replace only the current `as_of_date`. This is proven by
`tests/test_pipeline.py`.

## Run on a different date or inputs

```powershell
python -m src.pipeline --as-of 2026-11-16 --data-dir data\raw --output-dir output --rules config\rules.json
```

## Data handling

The data in `data/raw/` is synthetic. Do not upload it or this solution to any
public service, and keep credentials out of the repository.
