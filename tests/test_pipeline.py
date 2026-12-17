"""End-to-end tests: idempotency (running twice gives identical output) and reject accounting."""
import csv
import os
import sqlite3
from datetime import date

import pytest

from src.config import DATA_DIR, RULES_PATH
from src.extract import extract_all
from src.pipeline import run_pipeline

AS_OF = date(2026, 11, 16)


def _table_rows(db_path, table):
    """All rows of a table, sorted, so two runs can be compared exactly."""
    conn = sqlite3.connect(db_path)
    try:
        return sorted(conn.execute("SELECT * FROM %s" % table).fetchall(), key=repr)
    finally:
        conn.close()


def _read_bytes(path):
    with open(path, "rb") as handle:
        return handle.read()


@pytest.fixture(scope="module")
def two_runs(tmp_path_factory):
    """Run the pipeline twice into the same output folder."""
    out = str(tmp_path_factory.mktemp("output"))
    run_pipeline(AS_OF, DATA_DIR, out, RULES_PATH)
    first_db = os.path.join(out, "warehouse.db")
    first_snapshot = {
        "lead_lifecycle": _table_rows(first_db, "lead_lifecycle"),
        "clean_leads": _table_rows(first_db, "clean_leads"),
        "rejects": _table_rows(first_db, "rejects"),
    }
    first_files = {name: _read_bytes(os.path.join(out, name)) for name in ["rejects.csv"]}
    first_files["queues/service.csv"] = _read_bytes(os.path.join(out, "queues", "service.csv"))
    first_files["queues/win_back.csv"] = _read_bytes(os.path.join(out, "queues", "win_back.csv"))
    run_pipeline(AS_OF, DATA_DIR, out, RULES_PATH)
    return out, first_snapshot, first_files


def test_second_run_gives_identical_tables(two_runs):
    out, first, _ = two_runs
    db = os.path.join(out, "warehouse.db")
    assert _table_rows(db, "lead_lifecycle") == first["lead_lifecycle"]
    assert _table_rows(db, "clean_leads") == first["clean_leads"]
    assert _table_rows(db, "rejects") == first["rejects"]


def test_second_run_does_not_duplicate_lifecycle_rows(two_runs):
    out, _, _ = two_runs
    conn = sqlite3.connect(os.path.join(out, "warehouse.db"))
    try:
        count, distinct = conn.execute(
            "SELECT COUNT(*), COUNT(DISTINCT lead_id) FROM lead_lifecycle WHERE as_of_date = ?",
            (AS_OF.isoformat(),)).fetchone()
    finally:
        conn.close()
    assert count == distinct == 240


def test_second_run_gives_identical_csv_files(two_runs):
    out, _, first_files = two_runs
    assert _read_bytes(os.path.join(out, "rejects.csv")) == first_files["rejects.csv"]
    assert _read_bytes(os.path.join(out, "queues", "service.csv")) == first_files["queues/service.csv"]
    assert _read_bytes(os.path.join(out, "queues", "win_back.csv")) == first_files["queues/win_back.csv"]


def test_all_nine_queue_files_exist(two_runs):
    out, _, _ = two_runs
    names = sorted(os.listdir(os.path.join(out, "queues")))
    assert len(names) == 9


def test_every_source_row_is_accounted_for(two_runs):
    """Nothing is dropped silently: each raw row is loaded, merged, or in rejects.csv with a reason."""
    out, _, _ = two_runs
    raw = extract_all(DATA_DIR)
    with open(os.path.join(out, "rejects.csv"), newline="", encoding="utf-8") as handle:
        rejects = list(csv.DictReader(handle))
    assert all(row["reason_code"] and row["reason"] for row in rejects)

    def rejected(source):
        return sum(1 for row in rejects if row["source_file"] == source)

    db = os.path.join(out, "warehouse.db")
    survivors = len(_table_rows(db, "clean_leads"))
    merged = sum(1 for row in _table_rows(db, "lead_merge_map") if row[3] == 0)  # is_survivor = 0
    assert len(raw["leads"]) == survivors + merged + rejected("leads.csv")
    assert len(raw["activities"]) == len(_table_rows(db, "clean_activities")) + rejected("activities.csv")
    assert len(raw["orders"]) == len(_table_rows(db, "clean_orders")) + rejected("orders.csv")
    assert len(raw["tickets"]) == len(_table_rows(db, "clean_tickets")) + rejected("tickets.csv")
    assert len(raw["opportunities"]) == len(_table_rows(db, "clean_opportunities")) + rejected("opportunities.csv")
