"""Stage 3: merge duplicate leads that share an email address.

Two lead rows are the same person when their normalised (trimmed, lower-case)
email matches. One row is kept as the "survivor" and the others are merged
into it. The rule for picking the survivor is in docs/decisions.md:

  1. most advanced lead status (Converted > Qualified > Working > New > Lost/Disqualified),
  2. then the earliest created_date,
  3. then the smallest lead_id (a final tie-break so the result is always the same).

Child rows (activities, opportunities, orders, tickets) are re-pointed to the
survivor. The original id is kept in `source_lead_id`, so every move is traceable.
"""
from __future__ import annotations

from typing import Any, Dict, List, Tuple

Row = Dict[str, Any]


def pick_survivor(group: List[Row], status_rank: Dict[str, int]) -> Row:
    """Return the lead that should survive from a group of duplicates."""
    return min(
        group,
        key=lambda lead: (
            -status_rank[lead["lead_status"]],  # higher rank first, so negate
            lead["created_date"],               # earlier date wins (ISO text sorts correctly)
            lead["lead_id"],                    # stable final tie-break
        ),
    )


def dedupe_leads(leads: List[Row], status_rank: Dict[str, int]) -> Tuple[List[Row], List[Row]]:
    """Group leads by email and keep one survivor per group.

    Returns (survivors, merge_map):
      survivors - one clean lead per person
      merge_map - one row per ORIGINAL lead saying which survivor it maps to
    """
    # Make sure lead_id is unique before we rely on it as a key.
    ids = [lead["lead_id"] for lead in leads]
    if len(ids) != len(set(ids)):
        raise RuntimeError("lead_id values are not unique in the cleaned leads")

    groups: Dict[str, List[Row]] = {}
    for lead in leads:
        groups.setdefault(lead["email"], []).append(lead)

    survivors: List[Row] = []
    merge_map: List[Row] = []
    for email in sorted(groups):
        group = groups[email]
        survivor = pick_survivor(group, status_rank)
        survivors.append(survivor)
        for lead in sorted(group, key=lambda row: row["lead_id"]):
            is_survivor = lead["lead_id"] == survivor["lead_id"]
            merge_map.append({
                "source_lead_id": lead["lead_id"],
                "survivor_lead_id": survivor["lead_id"],
                "email": email,
                "is_survivor": is_survivor,
                "reason": ("kept as survivor of %d row(s)" % len(group)) if is_survivor
                          else "duplicate email, merged into %s" % survivor["lead_id"],
            })

    survivors.sort(key=lambda lead: lead["lead_id"])
    merge_map.sort(key=lambda row: row["source_lead_id"])
    return survivors, merge_map


def repoint_children(rows: List[Row], id_map: Dict[str, str]) -> List[Row]:
    """Move each child row to its survivor lead. Keeps the original id in source_lead_id."""
    moved: List[Row] = []
    for row in rows:
        new_row = dict(row)
        new_row["source_lead_id"] = row["lead_id"]
        new_row["lead_id"] = id_map[row["lead_id"]]
        moved.append(new_row)
    return moved
