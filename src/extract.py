"""Stage 1: read the five raw CSV extracts.

Every value is read as text, exactly as delivered. Cleaning happens later.
Each row also gets a `_line` number (its line in the file) so a rejected row
can always be traced back to the source, even if its id is blank.
"""
from __future__ import annotations

import csv
import os
from typing import Dict, List

# The five extracts, keyed by the short name used everywhere else in the code.
SOURCE_FILES = {
    "leads": "leads.csv",
    "activities": "activities.csv",
    "opportunities": "opportunities.csv",
    "orders": "orders.csv",
    "tickets": "tickets.csv",
}


def read_csv(path: str) -> List[Dict[str, str]]:
    """Read one CSV file (UTF-8, header row) into a list of dictionaries."""
    rows = []
    with open(path, newline="", encoding="utf-8") as handle:
        for line_number, row in enumerate(csv.DictReader(handle), start=2):
            row["_line"] = line_number  # line 1 is the header
            rows.append(row)
    return rows


def extract_all(data_dir: str) -> Dict[str, List[Dict[str, str]]]:
    """Read all five extracts. Returns {"leads": [...], "activities": [...], ...}."""
    tables = {}
    for name, file_name in SOURCE_FILES.items():
        tables[name] = read_csv(os.path.join(data_dir, file_name))
    return tables
