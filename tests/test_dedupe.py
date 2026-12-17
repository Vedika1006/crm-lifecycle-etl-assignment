"""Tests for de-duplication: survivor choice, merge map and re-pointing child rows."""
import pytest

from src.config import load_rules
from src.dedupe import dedupe_leads, pick_survivor, repoint_children

RANK = load_rules()["status_rank"]


def _lead(lead_id, status, created, email="same@example.com"):
    return {"lead_id": lead_id, "lead_status": status, "created_date": created, "email": email}


def test_most_advanced_status_wins():
    group = [_lead("L1", "New", "2025-01-01"), _lead("L2", "Converted", "2026-01-01")]
    assert pick_survivor(group, RANK)["lead_id"] == "L2"


def test_earliest_created_date_breaks_a_status_tie():
    group = [_lead("L1", "New", "2026-05-01"), _lead("L2", "New", "2025-02-01")]
    assert pick_survivor(group, RANK)["lead_id"] == "L2"


def test_smallest_lead_id_is_the_final_tie_break():
    group = [_lead("L9", "New", "2025-02-01"), _lead("L3", "New", "2025-02-01")]
    assert pick_survivor(group, RANK)["lead_id"] == "L3"


def test_lost_loses_to_new_even_if_older():
    group = [_lead("L1", "Lost", "2020-01-01"), _lead("L2", "New", "2026-01-01")]
    assert pick_survivor(group, RANK)["lead_id"] == "L2"


def test_dedupe_groups_by_email_and_maps_every_original_row():
    leads = [
        _lead("L0027", "New", "2025-06-01", email="a@x.com"),
        _lead("L9004", "Converted", "2026-11-12", email="a@x.com"),
        _lead("L0100", "New", "2025-01-01", email="b@x.com"),
    ]
    survivors, merge_map = dedupe_leads(leads, RANK)
    assert sorted(s["lead_id"] for s in survivors) == ["L0100", "L9004"]
    mapping = {m["source_lead_id"]: m["survivor_lead_id"] for m in merge_map}
    assert mapping == {"L0027": "L9004", "L9004": "L9004", "L0100": "L0100"}
    assert len(merge_map) == 3  # every original row is traceable


def test_child_rows_are_repointed_and_keep_the_source_id():
    rows = [{"activity_id": "A1", "lead_id": "L0027"}]
    moved = repoint_children(rows, {"L0027": "L9004"})
    assert moved[0]["lead_id"] == "L9004"
    assert moved[0]["source_lead_id"] == "L0027"
    assert rows[0]["lead_id"] == "L0027"  # the input list is not changed


def test_duplicate_lead_ids_are_refused():
    with pytest.raises(RuntimeError):
        dedupe_leads([_lead("L1", "New", "2025-01-01", "a@x.com"),
                      _lead("L1", "New", "2025-01-01", "b@x.com")], RANK)
