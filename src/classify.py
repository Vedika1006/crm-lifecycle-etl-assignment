"""Stage 5: decide each lead's lifecycle stage, team and priority.

The rules are checked in order and the FIRST one that matches wins, so every
lead ends up in exactly one stage and one team. The order is the business
precedence (see docs/lifecycle_design.md):

  a. Customer with a risky ticket            -> Customer at risk  (Service, P1)
  b. Customer whose contract ends in 90 days -> Renewal window    (Renewals, P1 if <=30 days else P2)
  c. Customer whose contract has ended       -> Lapsed customer   (Win-back, P2)
  d. Customer whose first order is <=30 days -> Onboarding        (Customer Success, P2)
  e. Any other customer                      -> Active customer   (Account Management, P3)
  f. Open opportunity (not a customer)       -> Opportunity       (Enterprise Sales if size >=200 else Inside Sales, P1)
  g. Status Disqualified                     -> Disqualified      (Marketing Nurture, P3)
  g. Status Lost, or only Closed Lost deals  -> Lost              (Win-back, P3)
  h. Score >= SQL threshold                  -> SQL               (Enterprise/Inside Sales, P1 if score >=80 else P2)
  i. Score >= MQL threshold                  -> MQL               (Marketing Nurture, P2)
  j. Has had activity, but none in 90 days   -> Dormant           (Reactivation, P3)
  k. Everything else                         -> Subscriber        (Marketing Nurture, P3)

Customer = the lead has at least one order. Route functions take plain facts
(a dictionary), not database rows, so tests can call them directly.
"""
from __future__ import annotations

from datetime import date
from typing import Any, Dict, List, Optional

Row = Dict[str, Any]

# Lifecycle stage names. The SQL file uses the same names.
CUSTOMER_AT_RISK = "Customer at risk"
RENEWAL_WINDOW = "Renewal window"
LAPSED_CUSTOMER = "Lapsed customer"
ONBOARDING = "Onboarding"
ACTIVE_CUSTOMER = "Active customer"
OPPORTUNITY = "Opportunity"
LOST = "Lost"
DISQUALIFIED = "Disqualified"
SQL = "SQL"
MQL = "MQL"
DORMANT = "Dormant"
SUBSCRIBER = "Subscriber"

# Stages that count as "SQL or better" in the analytics (see sql/analytics.sql).
SQL_OR_BETTER = [SQL, OPPORTUNITY, CUSTOMER_AT_RISK, RENEWAL_WINDOW,
                 LAPSED_CUSTOMER, ONBOARDING, ACTIVE_CUSTOMER]


def has_risky_ticket(tickets: List[Row], ticket_rules: Dict[str, Any]) -> bool:
    """True if any ticket is Escalated (any severity), or Open/Pending with High severity."""
    for ticket in tickets:
        if ticket_rules["escalated_any_severity"] and ticket["status"] == "Escalated":
            return True
        if ticket["status"] in ticket_rules["open_statuses"] and ticket["severity"] == ticket_rules["severity"]:
            return True
    return False


def build_facts(lead: Row, as_of: date, orders: List[Row], tickets: List[Row],
                opportunities: List[Row], activities: List[Row], score: float,
                rules: Dict[str, Any]) -> Dict[str, Any]:
    """Gather everything the routing rules need about one lead, as plain values."""
    routing = rules["routing"]
    stages = [opp["stage"] for opp in opportunities]
    has_open = any(stage in routing["open_opportunity_stages"] for stage in stages)
    only_closed_lost = bool(stages) and all(stage == routing["closed_lost_stage"] for stage in stages)

    last_activity: Optional[date] = None
    if activities:
        last_activity = max(date.fromisoformat(a["activity_date"]) for a in activities)

    max_contract_end: Optional[date] = None
    first_order: Optional[date] = None
    customer_value = 0.0
    for order in orders:
        end = date.fromisoformat(order["contract_end_date"])
        start = date.fromisoformat(order["order_date"])
        max_contract_end = end if max_contract_end is None else max(max_contract_end, end)
        first_order = start if first_order is None else min(first_order, start)
        customer_value += order["amount"]

    return {
        "as_of": as_of,
        "status": lead["lead_status"],
        "company_size": lead["company_size"],
        "is_customer": len(orders) > 0,
        "has_risky_ticket": has_risky_ticket(tickets, routing["risky_ticket"]),
        "max_contract_end": max_contract_end,
        "first_order_date": first_order,
        "customer_value": round(customer_value, 2),
        "has_open_opportunity": has_open,
        "only_closed_lost": only_closed_lost,
        "score": score,
        "last_activity_date": last_activity,
    }


def _team_for_sales(facts: Dict[str, Any], rules: Dict[str, Any]) -> str:
    """Enterprise Sales for companies of 200+ employees, otherwise Inside Sales. Unknown size goes to Inside Sales."""
    size = facts["company_size"] or 0
    if size >= rules["routing"]["enterprise_min_company_size"]:
        return rules["teams"]["enterprise_sales"]
    return rules["teams"]["inside_sales"]


def route_lead(facts: Dict[str, Any], rules: Dict[str, Any]) -> Row:
    """Return {stage, team, priority, reason} for one lead. Exactly one answer, first match wins."""
    teams = rules["teams"]
    routing = rules["routing"]
    thresholds = rules["thresholds"]
    as_of: date = facts["as_of"]

    # ---- customers (a to e)
    if facts["is_customer"]:
        if facts["has_risky_ticket"]:
            return _result(CUSTOMER_AT_RISK, teams["service"], "P1",
                           "Customer has an escalated ticket or an open/pending high-severity ticket")

        days_to_end = (facts["max_contract_end"] - as_of).days
        if 0 < days_to_end <= routing["renewal_window_days"]:
            priority = "P1" if days_to_end <= routing["renewal_p1_within_days"] else "P2"
            return _result(RENEWAL_WINDOW, teams["renewals"], priority,
                           "Contract ends in %d days (renewal window)" % days_to_end)

        if days_to_end <= 0:
            return _result(LAPSED_CUSTOMER, teams["win_back"], "P2",
                           "Contract ended %s" % facts["max_contract_end"].isoformat())

        days_since_first = (as_of - facts["first_order_date"]).days
        if days_since_first <= routing["onboarding_within_days"]:
            return _result(ONBOARDING, teams["onboarding"], "P2",
                           "First order %d days ago, still onboarding" % days_since_first)

        return _result(ACTIVE_CUSTOMER, teams["account_management"], "P3",
                       "Active customer, contract runs to %s" % facts["max_contract_end"].isoformat())

    # ---- open deals (f)
    if facts["has_open_opportunity"]:
        return _result(OPPORTUNITY, _team_for_sales(facts, rules), "P1",
                       "Open opportunity in progress")

    # ---- lost or disqualified (g)
    if facts["status"] == "Disqualified":
        return _result(DISQUALIFIED, teams["marketing_nurture"], "P3",
                       "Lead status is Disqualified")
    if facts["status"] == "Lost" or facts["only_closed_lost"]:
        reason = "Lead status is Lost" if facts["status"] == "Lost" else "Only closed-lost opportunities"
        return _result(LOST, teams["win_back"], "P3", reason)

    # ---- score bands (h, i)
    score = facts["score"]
    if score >= thresholds["sql_min_score"]:
        priority = "P1" if score >= thresholds["sql_p1_min_score"] else "P2"
        return _result(SQL, _team_for_sales(facts, rules), priority,
                       "Score %.1f is at or above the SQL threshold %d" % (score, thresholds["sql_min_score"]))
    if score >= thresholds["mql_min_score"]:
        return _result(MQL, teams["marketing_nurture"], "P2",
                       "Score %.1f is at or above the MQL threshold %d" % (score, thresholds["mql_min_score"]))

    # ---- quiet leads (j, k)
    last = facts["last_activity_date"]
    if last is not None and (as_of - last).days > routing["dormant_after_days"]:
        return _result(DORMANT, teams["reactivation"], "P3",
                       "Last activity %s, more than %d days ago" % (last.isoformat(), routing["dormant_after_days"]))

    return _result(SUBSCRIBER, teams["marketing_nurture"], "P3",
                   "Captured lead with no recent engagement")


def _result(stage: str, team: str, priority: str, reason: str) -> Row:
    """Build the routing answer in one standard shape."""
    return {"stage": stage, "team": team, "priority": priority, "reason": reason}
