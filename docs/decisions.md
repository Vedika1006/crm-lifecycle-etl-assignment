# Decisions, assumptions and trade-offs

This is the honest log of what I found in the data, what I decided, and why.
All counts are for the `--as-of 2026-11-16` run.

## 1. Data problems found (with counts)

I profiled the five files before writing any pipeline code. Problems found:

### leads.csv (259 rows)
- **5 leads with a blank email** (`L8000`–`L8004`, "Anon Visitor" rows). Rejected
  — no reliable person identifier, so they cannot be matched or routed.
- **4 leads with a malformed email** (`L8500`–`L8503`: `john.doe@@mail.com`,
  `no-at-sign.com`, `a@b`, `x y@z.com`). Rejected as `invalid_email`.
- **10 duplicate people by email** (`L9000`–`L9009` each share an email with an
  existing `L00xx` lead). Merged, not rejected.
- **Mixed email casing and padding**: 10 upper-cased, 5 space-padded. Trimmed and
  lower-cased.
- **Country in 8 spellings**: USA / US / United States, India / india / IN,
  UK / United Kingdom, plus Germany and UAE; 5 blank. Mapped to one value each.
- **lead_status in 17 casings** (New / new / NEW, etc.). Normalised to 6 values.
- **created_date in 3 formats**: `YYYY-MM-DD` (241), `DD/MM/YYYY` (11),
  `DD-Mon-YYYY` (7). All parsed; `DD/MM` read day-first per the dictionary.
- **Phones**: 82 blank, 66 placeholder (`12345`, repeated digits), 111 usable.
  Incomplete ones blanked and flagged, never rejected (phone is not needed to route).
- **company_size blank** for 18 rows → stored as NULL (not a reject).

### activities.csv (963 rows)
- **6 exact-duplicate rows** (repeated `activity_id`). First kept, rest rejected.
- **6 rows pointing at a non-existent lead** (`L7771`–`L7776`). Rejected `unknown_lead_id`.
- **4 activities dated after the as-of date** (demo requests in Dec 2026).
  Rejected `activity_after_as_of` — they cannot have happened yet.
- **5 activities belonging to rejected leads** → rejected `parent_lead_rejected`.
- Date formats: same three as leads.

### opportunities.csv (99 rows)
- Amounts with `$` and commas (9 rows). Stripped to numbers. No bad links.

### orders.csv (68 rows)
- **2 orders pointing at a non-existent lead** (`L7771`, `L7772`). Rejected.
- Amounts with `$`/commas (11), dates in 3 formats, contract end dates in 3 formats.

### tickets.csv (82 rows)
- **1 ticket on a non-existent lead** (`L7773`). Rejected.

**Reject totals:** 9 leads + 21 activities + 2 orders + 1 ticket = **33 rows**,
every one written to `output/rejects.csv` with a source file, row id, reason code
and message. Nothing is dropped silently — `tests/test_pipeline.py` reconciles
every raw row as loaded, merged, or rejected.

## 2. Cleaning decisions

- **Email is the identity key**, so a bad email is the only lead-level reject.
  Everything else (bad phone, blank size, blank country) is kept with a NULL or a
  flag, because it does not stop us routing the lead.
- **Phones** are reduced to digits; fewer than 10 digits, or a single repeated
  digit, is treated as incomplete, blanked, and flagged in `phone_quality`.
- **Dates**: three known formats are tried in turn. `DD/MM/YYYY` is day-first.
  Anything unparseable is a reject (none occurred in this data).
- **Amounts**: `$` and commas stripped; negatives and non-numbers rejected.
- **Checked vocabularies** (activity_type, opportunity stage, ticket status,
  severity, lead_status) are validated against `config/rules.json`; an unknown
  value is a reject rather than a silent pass.

## 3. De-duplication decision

Leads are merged when their normalised email matches. **Survivor rule:**
1. most advanced `lead_status` (Converted > Qualified > Working > New > Lost/Disqualified),
2. then earliest `created_date`,
3. then smallest `lead_id` (a stable final tie-break so the result never changes).

Rationale: the most advanced record carries the most business meaning (a
Converted record should not be discarded in favour of a New one). Earliest
created date keeps the original capture. In this dataset all 10 survivors were
the original `L00xx` record, because they share status with the `L9xxx`
duplicate but were created earlier.

Child rows (activities, opportunities, orders, tickets) are re-pointed to the
survivor, and the original `lead_id` is kept in `source_lead_id`. The full
mapping is stored in `lead_merge_map` so every merge is traceable. After the
merge, 240 survivors remain from 250 clean leads.

## 4. Scoring decision

Weights (web_visit 1, email_open 1, form_submit 5, call 8, meeting 15,
demo_request 25) and the recency bands come from `config/rules.json`. The
weights rank activities by buying intent: a demo request is worth 25 passive web
visits. Recency matters because a lead hot six months ago may be cold now, so
old activity is discounted (×0.5 at 31–90 days, ×0.25 beyond). The score is
capped at 100 so one very active lead cannot dominate. Observed range this run:
0 to 64.5, mean 14.5; 28 survivors have no activity and score 0.

## 5. Routing decisions

The precedence and team ownership are explained in `docs/lifecycle_design.md`.
Two decisions worth calling out here:

- **Order defines "customer", not `lead_status`.** All 240 routes use orders as
  the test. Two leads were "Converted" with no order; they route by score, not as
  customers.
- **No-activity leads are Subscribers, not Dormant** (see assumption 2 in Part A).
  This changes rule j from the brief's literal wording, and is documented as an
  intentional, defensible change.
- **Unknown company_size routes to Inside Sales**, not Enterprise — we do not
  escalate to the enterprise motion without evidence the account is large.

## 6. Idempotency

Running the pipeline twice produces byte-identical CSV files, an identical run
log, and an identical SQL dump of every warehouse table (verified by diffing two
runs). The clean/scores/rejects/merge tables are dropped and rebuilt inside one
transaction; `lead_lifecycle` and `run_summary` are dated snapshots where only
the current `as_of_date` is replaced, so re-running one day never touches another
day's history and never duplicates rows.

## 7. Part D: operations

### Running nightly in production
- Schedule `python -m src.pipeline --as-of <date>` once a night (cron, Airflow,
  or a cloud scheduler), passing **yesterday's date** explicitly — never the
  system clock — so a late run or a backfill is deterministic and repeatable.
- Land raw extracts in a dated folder (`data/raw/2026-11-16/`) and point
  `--data-dir` at it, so each night's inputs are preserved for audit and reruns.
- Treat the run as atomic: the warehouse write is already one transaction. On a
  non-zero exit, alert and keep the previous night's outputs.

### Detecting a bad run
- `run_summary` stores row counts per table per `as_of_date`. A monitor compares
  tonight's counts with the trailing average and **alerts if any count drops or
  rises sharply** (e.g. leads fall >20%, or rejects jump >3×) — the usual sign of
  a broken or truncated extract.
- Alert if the reject rate crosses a threshold, or if a new `reason_code` appears.
- A few cheap assertions (every lead routed exactly once; every child row has a
  valid survivor lead) can fail the run before it publishes.

### Changing a rule without rewriting history (e.g. SQL 60 → 70)
- All thresholds live in `config/rules.json`, which carries a `rules_version`.
  Change the value and bump the version.
- `lead_lifecycle` stores the `rules_version` and `as_of_date` on every row, and
  old snapshots are never recomputed. So last week's leads keep the stage they
  had under v1.0.0, and tomorrow's run records v1.1.0 — history is preserved and
  the change is auditable. Re-scoring the past is then a deliberate, separate
  backfill, not an accident.

## 8. Trade-offs and what I'd do with more time

- **Full-reload, not incremental.** The dataset is tiny, so the pipeline rebuilds
  everything each run. The snapshot design already supports incremental loads;
  with more time I would load only changed source rows keyed on a watermark.
- **Email is the only identity key.** Real CRMs also match on name + company or a
  fuzzy match. I kept exact normalised-email matching because it is explainable
  and safe (no false merges). Fuzzy matching would need a review step.
- **No surrogate keys / foreign keys in SQLite.** For a production warehouse I'd
  add proper keys, indexes and a staging-vs-mart split.
- **Score weights are assumptions**, not fitted to outcomes. With conversion data
  I would calibrate them against which activities actually predict a win.
- **Daily stage-movement snapshots** (the stretch goal) are supported by the
  schema but I only ran one date; a scheduled run would accumulate the history.
