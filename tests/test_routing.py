"""Tests for the scoring rules and every routing rule (a to k), plus precedence."""
from datetime import date

import pytest

from src import classify
from src.classify import build_facts, route_lead
from src.config import load_rules
from src.score import recency_factor, score_activities

RULES = load_rules()
AS_OF = date(2026, 11, 16)
TEAMS = RULES["teams"]


def facts(**overrides):
    """A plain, non-customer lead with no activity. Override only what a test needs."""
    base = {
        "as_of": AS_OF,
        "status": "New",
        "company_size": 50,
        "is_customer": False,
        "has_risky_ticket": False,
        "max_contract_end": None,
        "first_order_date": None,
        "customer_value": 0.0,
        "has_open_opportunity": False,
        "only_closed_lost": False,
        "score": 0.0,
        "last_activity_date": None,
    }
    base.update(overrides)
    return base


def customer(**overrides):
    """A customer whose contract ends well after the window, first ordered long ago, with no risky ticket."""
    base = facts(is_customer=True, max_contract_end=date(2027, 12, 1), first_order_date=date(2025, 1, 1))
    base.update(overrides)
    return base


def days_from_as_of(n):
    return date.fromordinal(AS_OF.toordinal() + n)


# ---------------------------------------------------------------- rule a

def test_a_customer_with_escalated_ticket_goes_to_service_p1():
    result = route_lead(customer(has_risky_ticket=True), RULES)
    assert (result["stage"], result["team"], result["priority"]) == ("Customer at risk", TEAMS["service"], "P1")


def test_a_risky_ticket_wins_over_renewal():
    result = route_lead(customer(has_risky_ticket=True, max_contract_end=days_from_as_of(10)), RULES)
    assert result["stage"] == "Customer at risk"


def test_ticket_rule_flags_escalated_any_severity_and_open_high_only():
    assert classify.has_risky_ticket([{"status": "Escalated", "severity": "Low"}], RULES["routing"]["risky_ticket"])
    assert classify.has_risky_ticket([{"status": "Open", "severity": "High"}], RULES["routing"]["risky_ticket"])
    assert classify.has_risky_ticket([{"status": "Pending", "severity": "High"}], RULES["routing"]["risky_ticket"])
    assert not classify.has_risky_ticket([{"status": "Open", "severity": "Medium"}], RULES["routing"]["risky_ticket"])
    assert not classify.has_risky_ticket([{"status": "Closed", "severity": "High"}], RULES["routing"]["risky_ticket"])


# ---------------------------------------------------------------- rule b

def test_b_contract_ending_in_10_days_is_renewal_p1():
    result = route_lead(customer(max_contract_end=days_from_as_of(10)), RULES)
    assert (result["stage"], result["team"], result["priority"]) == ("Renewal window", TEAMS["renewals"], "P1")


def test_b_contract_ending_in_30_days_is_still_p1():
    result = route_lead(customer(max_contract_end=days_from_as_of(30)), RULES)
    assert result["priority"] == "P1"


def test_b_contract_ending_in_31_days_is_p2():
    result = route_lead(customer(max_contract_end=days_from_as_of(31)), RULES)
    assert (result["stage"], result["priority"]) == ("Renewal window", "P2")


def test_b_contract_ending_in_90_days_is_in_window():
    result = route_lead(customer(max_contract_end=days_from_as_of(90)), RULES)
    assert result["stage"] == "Renewal window"


def test_b_contract_ending_in_91_days_is_not_in_window():
    result = route_lead(customer(max_contract_end=days_from_as_of(91)), RULES)
    assert result["stage"] != "Renewal window"


# ---------------------------------------------------------------- rule c

def test_c_contract_that_already_ended_is_lapsed_win_back_p2():
    result = route_lead(customer(max_contract_end=days_from_as_of(-1)), RULES)
    assert (result["stage"], result["team"], result["priority"]) == ("Lapsed customer", TEAMS["win_back"], "P2")


def test_c_contract_ending_today_counts_as_ended():
    result = route_lead(customer(max_contract_end=AS_OF), RULES)
    assert result["stage"] == "Lapsed customer"


# ---------------------------------------------------------------- rule d

def test_d_first_order_within_30_days_is_onboarding():
    result = route_lead(customer(first_order_date=days_from_as_of(-20)), RULES)
    assert (result["stage"], result["team"], result["priority"]) == ("Onboarding", TEAMS["onboarding"], "P2")


def test_d_first_order_exactly_30_days_ago_is_onboarding():
    result = route_lead(customer(first_order_date=days_from_as_of(-30)), RULES)
    assert result["stage"] == "Onboarding"


def test_d_first_order_31_days_ago_is_not_onboarding():
    result = route_lead(customer(first_order_date=days_from_as_of(-31)), RULES)
    assert result["stage"] == "Active customer"


# ---------------------------------------------------------------- rule e

def test_e_other_customer_is_active_account_management_p3():
    result = route_lead(customer(), RULES)
    assert (result["stage"], result["team"], result["priority"]) == ("Active customer", TEAMS["account_management"], "P3")


# ---------------------------------------------------------------- rule f

def test_f_open_opportunity_big_company_is_enterprise_sales_p1():
    result = route_lead(facts(has_open_opportunity=True, company_size=200), RULES)
    assert (result["stage"], result["team"], result["priority"]) == ("Opportunity", TEAMS["enterprise_sales"], "P1")


def test_f_open_opportunity_small_company_is_inside_sales_p1():
    result = route_lead(facts(has_open_opportunity=True, company_size=199), RULES)
    assert (result["team"], result["priority"]) == (TEAMS["inside_sales"], "P1")


def test_f_open_opportunity_with_unknown_size_is_inside_sales():
    result = route_lead(facts(has_open_opportunity=True, company_size=None), RULES)
    assert result["team"] == TEAMS["inside_sales"]


# ---------------------------------------------------------------- rule g

def test_g_disqualified_goes_to_marketing_nurture_p3():
    result = route_lead(facts(status="Disqualified"), RULES)
    assert (result["stage"], result["team"], result["priority"]) == ("Disqualified", TEAMS["marketing_nurture"], "P3")


def test_g_lost_status_goes_to_win_back_p3():
    result = route_lead(facts(status="Lost"), RULES)
    assert (result["stage"], result["team"], result["priority"]) == ("Lost", TEAMS["win_back"], "P3")


def test_g_only_closed_lost_opportunities_is_lost():
    result = route_lead(facts(only_closed_lost=True, status="New"), RULES)
    assert (result["stage"], result["team"]) == ("Lost", TEAMS["win_back"])


# ---------------------------------------------------------------- rule h

def test_h_score_at_sql_threshold_is_sql_p2_inside_sales():
    result = route_lead(facts(score=60, company_size=10), RULES)
    assert (result["stage"], result["team"], result["priority"]) == ("SQL", TEAMS["inside_sales"], "P2")


def test_h_score_at_80_is_sql_p1():
    result = route_lead(facts(score=80, company_size=10), RULES)
    assert result["priority"] == "P1"


def test_h_big_company_sql_is_enterprise_sales():
    result = route_lead(facts(score=65, company_size=500), RULES)
    assert result["team"] == TEAMS["enterprise_sales"]


def test_h_score_just_below_sql_is_not_sql():
    result = route_lead(facts(score=59.9, last_activity_date=AS_OF), RULES)
    assert result["stage"] == "MQL"


# ---------------------------------------------------------------- rule i

def test_i_score_at_mql_threshold_is_mql_marketing_nurture_p2():
    result = route_lead(facts(score=30, last_activity_date=AS_OF), RULES)
    assert (result["stage"], result["team"], result["priority"]) == ("MQL", TEAMS["marketing_nurture"], "P2")


def test_i_score_below_mql_is_not_mql():
    result = route_lead(facts(score=29.9, last_activity_date=AS_OF), RULES)
    assert result["stage"] == "Subscriber"


# ---------------------------------------------------------------- rule j

def test_j_activity_but_none_for_90_days_is_dormant_reactivation_p3():
    result = route_lead(facts(last_activity_date=days_from_as_of(-91), score=5), RULES)
    assert (result["stage"], result["team"], result["priority"]) == ("Dormant", TEAMS["reactivation"], "P3")


def test_j_activity_exactly_90_days_ago_is_not_dormant():
    result = route_lead(facts(last_activity_date=days_from_as_of(-90), score=5), RULES)
    assert result["stage"] == "Subscriber"


def test_j_lead_with_no_activity_ever_is_not_dormant():
    # A lead that was never engaged is a Subscriber, not a churned customer.
    result = route_lead(facts(last_activity_date=None), RULES)
    assert result["stage"] == "Subscriber"


# ---------------------------------------------------------------- rule k

def test_k_everything_else_is_subscriber_marketing_nurture_p3():
    result = route_lead(facts(last_activity_date=AS_OF, score=2), RULES)
    assert (result["stage"], result["team"], result["priority"]) == ("Subscriber", TEAMS["marketing_nurture"], "P3")


# ---------------------------------------------------------------- precedence

def test_precedence_customer_rules_beat_open_opportunity():
    result = route_lead(customer(has_open_opportunity=True), RULES)
    assert result["stage"] == "Active customer"


def test_precedence_open_opportunity_beats_disqualified_and_score():
    result = route_lead(facts(has_open_opportunity=True, status="Disqualified", score=90), RULES)
    assert result["stage"] == "Opportunity"


def test_precedence_disqualified_beats_high_score():
    result = route_lead(facts(status="Disqualified", score=90), RULES)
    assert result["stage"] == "Disqualified"


def test_precedence_lost_beats_sql_score():
    result = route_lead(facts(status="Lost", score=90), RULES)
    assert result["stage"] == "Lost"


def test_every_lead_gets_exactly_one_answer_with_a_reason():
    result = route_lead(facts(), RULES)
    assert set(result) == {"stage", "team", "priority", "reason"}
    assert result["reason"]


# ---------------------------------------------------------------- facts from rows

def test_build_facts_reads_customer_from_orders():
    orders = [{"order_date": "2026-11-01", "contract_end_date": "2027-01-01", "amount": 100.0},
              {"order_date": "2025-01-01", "contract_end_date": "2026-01-01", "amount": 50.0}]
    lead = {"lead_status": "Converted", "company_size": 10}
    built = build_facts(lead, AS_OF, orders, [], [], [], 0.0, RULES)
    assert built["is_customer"] is True
    assert built["max_contract_end"] == date(2027, 1, 1)
    assert built["first_order_date"] == date(2025, 1, 1)
    assert built["customer_value"] == 150.0


def test_build_facts_detects_only_closed_lost():
    lead = {"lead_status": "New", "company_size": 10}
    opps = [{"stage": "Closed Lost"}, {"stage": "Closed Lost"}]
    built = build_facts(lead, AS_OF, [], [], opps, [], 0.0, RULES)
    assert built["only_closed_lost"] is True
    assert built["has_open_opportunity"] is False


# ---------------------------------------------------------------- scoring

@pytest.mark.parametrize("age, factor", [(0, 1.0), (30, 1.0), (31, 0.5), (90, 0.5), (91, 0.25), (400, 0.25)])
def test_recency_bands(age, factor):
    assert recency_factor(age, RULES["score"]["recency"]) == factor


def test_score_weights_and_recency_combine():
    acts = [
        {"activity_type": "demo_request", "activity_date": "2026-11-01"},  # 15 days old: 25 x 1.0
        {"activity_type": "meeting", "activity_date": "2026-09-01"},      # 76 days old: 15 x 0.5
        {"activity_type": "web_visit", "activity_date": "2025-01-01"},    # old: 1 x 0.25
    ]
    result = score_activities(acts, AS_OF, RULES["score"])
    assert result["raw_points"] == pytest.approx(25 + 7.5 + 0.25)
    assert result["score"] == pytest.approx(32.75)
    assert result["activity_count"] == 3


def test_score_is_capped_at_100():
    acts = [{"activity_type": "demo_request", "activity_date": "2026-11-10"}] * 10  # 250 raw points
    result = score_activities(acts, AS_OF, RULES["score"])
    assert result["raw_points"] == 250.0
    assert result["score"] == 100.0


def test_no_activities_scores_zero():
    assert score_activities([], AS_OF, RULES["score"])["score"] == 0.0
