"""Load config/rules.json and find the project folders.

Paths are worked out from this file's location, not from the current folder,
so the pipeline runs the same way from any working directory.
"""
from __future__ import annotations

import json
import os
from typing import Any, Dict

# The repo root is the folder above src/.
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

DATA_DIR = os.path.join(REPO_ROOT, "data", "raw")
OUTPUT_DIR = os.path.join(REPO_ROOT, "output")
RULES_PATH = os.path.join(REPO_ROOT, "config", "rules.json")


def load_rules(path: str = RULES_PATH) -> Dict[str, Any]:
    """Read the rules file and return it as a plain dictionary."""
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)
