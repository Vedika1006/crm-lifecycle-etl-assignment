"""Stage 6: write the results to SQLite and to CSV files.

Two kinds of table:
  - rebuilt tables (clean data, merge map, scores, rejects): dropped and
    recreated on every run, so a rerun can never leave duplicates behind.
  - snapshot tables (lead_lifecycle, run_summary): rows for the same as_of
    date are deleted and inserted again, and rows for other dates are kept.
    That is what lets you compare stages over time.

Everything for one run is written in ONE transaction. If anything fails, the
database is rolled back to its state before the run.
"""
from __future__ import annotations

import csv
import os
import sqlite3
from typing import Any, Dict, Iterable, List, Sequence, Tuple

Row = Dict[str, Any]
Table = Tuple[str, Sequence[str], List[Row]]  # (table name, column names, rows)

# Column lists are fixed here so tables and CSV files keep the same columns
# even when they have no rows.
CLEAN_LEAD_COLUMNS = ["lead_id", "first_name", "last_name", "email", "phone", "phone_quality",
                      "company", "company_size", "industry", "country", "source", "lead_status",
                      "created_date", "owner"]
CLEAN_ACTIVITY_COLUMNS = ["activity_id", "lead_id", "source_lead_id", "activity_type", "activity_date"]
CLEAN_OPPORTUNITY_COLUMNS = ["opp_id", "lead_id", "source_lead_id", "stage", "amount", "close_date"]
CLEAN_ORDER_COLUMNS = ["order_id", "lead_id", "source_lead_id", "order_date", "amount", "contract_end_date"]
CLEAN_TICKET_COLUMNS = ["ticket_id", "lead_id", "source_lead_id", "opened_date", "status", "severity"]
MERGE_MAP_COLUMNS = ["source_lead_id", "survivor_lead_id", "email", "is_survivor", "reason"]
LEAD_SCORE_COLUMNS = ["lead_id", "activity_count", "raw_points", "score"]
LEAD_LIFECYCLE_COLUMNS = ["as_of_date", "rules_version", "lead_id", "stage", "team", "priority", "score", "reason"]
REJECT_COLUMNS = ["source_file", "row_id", "reason_code", "reason"]
RUN_SUMMARY_COLUMNS = ["as_of_date", "table_name", "row_count"]
QUEUE_COLUMNS = ["lead_id", "team", "priority", "stage", "score", "reason", "first_name", "last_name",
                 "company", "email", "company_size", "country", "source"]


def _insert_rows(conn: sqlite3.Connection, name: str, columns: Sequence[str], rows: Iterable[Row]) -> None:
    """Insert rows; missing keys become NULL."""
    placeholders = ", ".join("?" for _ in columns)
    sql = "INSERT INTO %s (%s) VALUES (%s)" % (name, ", ".join(columns), placeholders)
    conn.executemany(sql, [tuple(row.get(column) for column in columns) for row in rows])


def write_warehouse(db_path: str, as_of_text: str, rebuilt: List[Table], snapshots: List[Table]) -> None:
    """Write all tables for one run in a single transaction."""
    os.makedirs(os.path.dirname(db_path), exist_ok=True)
    # isolation_level=None turns off Python's automatic transactions,
    # so the BEGIN / COMMIT below are the only transaction boundaries.
    conn = sqlite3.connect(db_path, isolation_level=None)
    try:
        conn.execute("BEGIN")
        for name, columns, rows in rebuilt:
            conn.execute("DROP TABLE IF EXISTS %s" % name)
            conn.execute("CREATE TABLE %s (%s)" % (name, ", ".join(columns)))
            _insert_rows(conn, name, columns, rows)
        for name, columns, rows in snapshots:
            conn.execute("CREATE TABLE IF NOT EXISTS %s (%s)" % (name, ", ".join(columns)))
            # Replace only this as-of date's snapshot; other dates stay as history.
            conn.execute("DELETE FROM %s WHERE as_of_date = ?" % name, (as_of_text,))
            _insert_rows(conn, name, columns, rows)
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()


def write_csv(path: str, columns: Sequence[str], rows: Iterable[Row]) -> int:
    """Write rows to a CSV file, replacing any earlier file. Returns the row count."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    count = 0
    # newline="" stops Windows from adding extra blank lines between rows.
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(columns), extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow(row)
            count += 1
    return count
