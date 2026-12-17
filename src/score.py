"""Stage 4: lead score from activity history.

Each activity earns points: its weight (from config) times a recency factor
based on how old it is compared with the as-of date:
  - last 30 days      -> x1.0
  - 31 to 90 days     -> x0.5
  - older than 90 days -> x0.25

The points of all activities are added together and capped at 100.
"""
from __future__ import annotations

from datetime import date
from typing import Any, Dict, List

Row = Dict[str, Any]


def recency_factor(age_days: int, recency: Dict[str, Any]) -> float:
    """Multiplier for an activity that is `age_days` old."""
    if age_days <= recency["recent_max_days"]:
        return recency["recent_factor"]
    if age_days <= recency["mid_max_days"]:
        return recency["mid_factor"]
    return recency["old_factor"]


def score_activities(activities: List[Row], as_of: date, score_rules: Dict[str, Any]) -> Dict[str, Any]:
    """Score one lead from its activity rows.

    Returns the uncapped points, the capped score, and how many activities were used.
    """
    weights = score_rules["activity_weights"]
    points = 0.0
    for activity in activities:
        activity_day = date.fromisoformat(activity["activity_date"])
        age_days = (as_of - activity_day).days
        points += weights[activity["activity_type"]] * recency_factor(age_days, score_rules["recency"])
    capped = min(points, float(score_rules["cap"]))
    return {
        "raw_points": round(points, 2),
        "score": round(capped, 2),
        "activity_count": len(activities),
    }


def score_all(leads: List[Row], activities_by_lead: Dict[str, List[Row]],
              as_of: date, score_rules: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    """Score every surviving lead. Returns {lead_id: {raw_points, score, activity_count}}."""
    scores = {}
    for lead in leads:
        lead_activities = activities_by_lead.get(lead["lead_id"], [])
        scores[lead["lead_id"]] = score_activities(lead_activities, as_of, score_rules)
    return scores
