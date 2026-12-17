"""Pipeline entry point: runs every stage in order.

Run from the repo root:
    python -m src.pipeline --as-of 2026-11-16

The as-of date is an input, never the system clock, so a run is reproducible.
Stages: read -> clean -> reject -> dedupe -> score -> classify -> load.
Row counts are printed and saved to output/run_log.txt after each stage.
"""
from __future__ import annotations

import argparse
import os
import sys
from collections import Counter, OrderedDict
from datetime import date
from typing import Any, Dict, List

from src import classify, clean, dedupe, load, score
from src.config import DATA_DIR, OUTPUT_DIR, RULES_PATH, load_rules
from src.extract import SOURCE_FILES, extract_all

Row = Dict[str, Any]

# Team key in config -> queue file name. One file per team, always all nine.
QUEUE_FILES = OrderedDict([
    ("inside_sales", "inside_sales.csv"),
    ("enterprise_sales", "enterprise_sales.csv"),
    ("onboarding", "customer_success_onboarding.csv"),
    ("service", "service.csv"),
    ("renewals", "renewals.csv"),
    ("win_back", "win_back.csv"),
    ("account_management", "account_management.csv"),
    ("marketing_nurture", "marketing_nurture.csv"),
    ("reactivation", "reactivation.csv"),
])

PRIORITY_ORDER = {"P1": 1, "P2": 2, "P3": 3}


class RunLog:
    """Prints each log line and keeps it so it can be saved to run_log.txt."""

    def __init__(self) -> None:
        self.lines: List[str] = []

    def add(self, text: str) -> None:
        self.lines.append(text)
        print(text)

    def count(self, stage: str, name: str, number: int) -> None:
        self.add("%-10s %-30s %6d" % (stage, name, number))

    def save(self, path: str) -> None:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("\n".join(self.lines) + "\n")


def group_by(rows: List[Row], key: str) -> Dict[str, List[Row]]:
    """Group rows into {key value: [rows]}."""
    groups: Dict[str, List[Row]] = {}
    for row in rows:
        groups.setdefault(row[key], []).append(row)
    return groups


def run_pipeline(as_of: date, data_dir: str = DATA_DIR, output_dir: str = OUTPUT_DIR,
                 rules_path: str = RULES_PATH) -> Dict[str, int]:
    """Run the whole pipeline. Returns the row count written for each loaded table."""
    rules = load_rules(rules_path)
    rules_version = rules["rules_version"]
    as_of_text = as_of.isoformat()
    log = RunLog()
    log.add("CRM lifecycle ETL run | as-of %s | rules version %s" % (as_of_text, rules_version))

    # ---- 1. read the five extracts
    raw = extract_all(data_dir)
    for name, file_name in SOURCE_FILES.items():
        log.count("read", file_name, len(raw[name]))

    # ---- 2. clean each table, collecting rejects with a reason
    leads, lead_rejects = clean.clean_table(raw["leads"], "leads.csv", "lead_id",
                                            lambda row: clean.clean_lead(row, rules))
    rejected_lead_ids = {reject["row_id"] for reject in lead_rejects}
    valid_lead_ids = {lead["lead_id"] for lead in leads}

    activities, activity_rejects = clean.clean_table(raw["activities"], "activities.csv", "activity_id",
                                                     lambda row: clean.clean_activity(row, rules))
    activities, act_parent_rejects = clean.check_parent_links(
        activities, "activities.csv", "activity_id", valid_lead_ids, rejected_lead_ids)
    activities, act_dup_rejects = clean.drop_duplicate_activities(activities)
    activities, act_future_rejects = clean.drop_future_activities(activities, as_of)
    activity_rejects += act_parent_rejects + act_dup_rejects + act_future_rejects

    opportunities, opp_rejects = clean.clean_table(raw["opportunities"], "opportunities.csv", "opp_id",
                                                   lambda row: clean.clean_opportunity(row, rules))
    opportunities, opp_parent_rejects = clean.check_parent_links(
        opportunities, "opportunities.csv", "opp_id", valid_lead_ids, rejected_lead_ids)
    opp_rejects += opp_parent_rejects

    orders, order_rejects = clean.clean_table(raw["orders"], "orders.csv", "order_id",
                                              lambda row: clean.clean_order(row, rules))
    orders, order_parent_rejects = clean.check_parent_links(
        orders, "orders.csv", "order_id", valid_lead_ids, rejected_lead_ids)
    order_rejects += order_parent_rejects

    tickets, ticket_rejects = clean.clean_table(raw["tickets"], "tickets.csv", "ticket_id",
                                                lambda row: clean.clean_ticket(row, rules))
    tickets, ticket_parent_rejects = clean.check_parent_links(
        tickets, "tickets.csv", "ticket_id", valid_lead_ids, rejected_lead_ids)
    ticket_rejects += ticket_parent_rejects

    rejects = lead_rejects + activity_rejects + opp_rejects + order_rejects + ticket_rejects
    log.count("cleaned", "leads.csv", len(leads))
    log.count("cleaned", "activities.csv", len(activities))
    log.count("cleaned", "opportunities.csv", len(opportunities))
    log.count("cleaned", "orders.csv", len(orders))
    log.count("cleaned", "tickets.csv", len(tickets))
    for source_file, source_rejects in [("leads.csv", lead_rejects), ("activities.csv", activity_rejects),
                                        ("opportunities.csv", opp_rejects), ("orders.csv", order_rejects),
                                        ("tickets.csv", ticket_rejects)]:
        log.count("rejected", source_file, len(source_rejects))
    log.count("rejected", "total", len(rejects))

    # ---- 3. de-duplicate leads by email and move child rows to the survivor
    survivors, merge_map = dedupe.dedupe_leads(leads, rules["status_rank"])
    id_map = {row["source_lead_id"]: row["survivor_lead_id"] for row in merge_map}
    activities = dedupe.repoint_children(activities, id_map)
    opportunities = dedupe.repoint_children(opportunities, id_map)
    orders = dedupe.repoint_children(orders, id_map)
    tickets = dedupe.repoint_children(tickets, id_map)
    log.count("deduped", "survivor leads", len(survivors))
    log.count("deduped", "merged duplicate rows", len(merge_map) - len(survivors))

    # ---- 4. score each surviving lead from its activities
    activities_by_lead = group_by(activities, "lead_id")
    scores = score.score_all(survivors, activities_by_lead, as_of, rules["score"])
    log.count("scored", "leads", len(scores))

    # ---- 5. classify and route each lead to one stage and one team
    orders_by_lead = group_by(orders, "lead_id")
    tickets_by_lead = group_by(tickets, "lead_id")
    opps_by_lead = group_by(opportunities, "lead_id")

    lifecycle: List[Row] = []
    queue_rows: List[Row] = []
    for lead in survivors:
        lead_id = lead["lead_id"]
        facts = classify.build_facts(
            lead, as_of,
            orders=orders_by_lead.get(lead_id, []),
            tickets=tickets_by_lead.get(lead_id, []),
            opportunities=opps_by_lead.get(lead_id, []),
            activities=activities_by_lead.get(lead_id, []),
            score=scores[lead_id]["score"],
            rules=rules,
        )
        routed = classify.route_lead(facts, rules)
        lifecycle.append({
            "as_of_date": as_of_text,
            "rules_version": rules_version,
            "lead_id": lead_id,
            "stage": routed["stage"],
            "team": routed["team"],
            "priority": routed["priority"],
            "score": scores[lead_id]["score"],
            "reason": routed["reason"],
        })
        queue_rows.append({
            "lead_id": lead_id,
            "team": routed["team"],
            "priority": routed["priority"],
            "stage": routed["stage"],
            "score": scores[lead_id]["score"],
            "reason": routed["reason"],
            "first_name": lead["first_name"],
            "last_name": lead["last_name"],
            "company": lead["company"],
            "email": lead["email"],
            "company_size": lead["company_size"],
            "country": lead["country"],
            "source": lead["source"],
        })
    log.count("routed", "leads", len(lifecycle))
    stage_counts = Counter(row["stage"] for row in lifecycle)
    for stage_name, number in sorted(stage_counts.items()):
        log.add("%-10s   %-28s %6d" % ("", stage_name, number))

    # ---- 6. write the warehouse and the CSV files
    # One queue file per team, sorted by priority then score (highest first).
    team_names = rules["teams"]
    queue_files: Dict[str, List[Row]] = {key: [] for key in QUEUE_FILES}
    for row in queue_rows:
        team_key = next(key for key, name in team_names.items() if name == row["team"])
        queue_files[team_key].append(row)
    for team_key in queue_files:
        queue_files[team_key].sort(key=lambda r: (PRIORITY_ORDER[r["priority"]], -r["score"], r["lead_id"]))

    clean_leads = sorted(survivors, key=lambda r: r["lead_id"])
    rebuilt = [
        ("clean_leads", load.CLEAN_LEAD_COLUMNS, clean_leads),
        ("clean_activities", load.CLEAN_ACTIVITY_COLUMNS, activities),
        ("clean_opportunities", load.CLEAN_OPPORTUNITY_COLUMNS, opportunities),
        ("clean_orders", load.CLEAN_ORDER_COLUMNS, orders),
        ("clean_tickets", load.CLEAN_TICKET_COLUMNS, tickets),
        ("lead_merge_map", load.MERGE_MAP_COLUMNS, merge_map),
        ("lead_scores", load.LEAD_SCORE_COLUMNS, [
            {"lead_id": lid, "activity_count": s["activity_count"],
             "raw_points": s["raw_points"], "score": s["score"]}
            for lid, s in sorted(scores.items())
        ]),
        ("rejects", load.REJECT_COLUMNS, rejects),
    ]
    lifecycle_sorted = sorted(lifecycle, key=lambda r: r["lead_id"])
    snapshots = [
        ("lead_lifecycle", load.LEAD_LIFECYCLE_COLUMNS, lifecycle_sorted),
    ]
    loaded_counts = {name: len(rows) for name, _, rows in rebuilt + snapshots}
    run_summary = [{"as_of_date": as_of_text, "table_name": name, "row_count": number}
                   for name, number in loaded_counts.items()]
    snapshots.append(("run_summary", load.RUN_SUMMARY_COLUMNS, run_summary))

    load.write_warehouse(os.path.join(output_dir, "warehouse.db"), as_of_text, rebuilt, snapshots)
    for name, number in loaded_counts.items():
        log.count("loaded", name, number)

    queues_dir = os.path.join(output_dir, "queues")
    for team_key, file_name in QUEUE_FILES.items():
        count = load.write_csv(os.path.join(queues_dir, file_name), load.QUEUE_COLUMNS, queue_files[team_key])
        log.count("queue", file_name, count)
    load.write_csv(os.path.join(output_dir, "rejects.csv"), load.REJECT_COLUMNS, rejects)

    log.add("")
    log.add("Leads per team:")
    for team_key in QUEUE_FILES:
        log.add("  %-28s %6d" % (team_names[team_key], len(queue_files[team_key])))
    log.add("Rejects by reason:")
    for reason, number in sorted(Counter(r["reason_code"] for r in rejects).items()):
        log.add("  %-28s %6d" % (reason, number))
    log.save(os.path.join(output_dir, "run_log.txt"))
    return loaded_counts


def main(argv: List[str] = None) -> int:
    parser = argparse.ArgumentParser(description="Run the CRM lifecycle ETL pipeline.")
    parser.add_argument("--as-of", required=True, help="the 'today' date, YYYY-MM-DD, e.g. 2026-11-16")
    parser.add_argument("--data-dir", default=DATA_DIR, help="folder with the five raw CSV files")
    parser.add_argument("--output-dir", default=OUTPUT_DIR, help="folder for the warehouse, queues and logs")
    parser.add_argument("--rules", default=RULES_PATH, help="path to the rules JSON file")
    args = parser.parse_args(argv)
    try:
        as_of = date.fromisoformat(args.as_of)
    except ValueError:
        parser.error("--as-of must be a date in YYYY-MM-DD form")
    run_pipeline(as_of, args.data_dir, args.output_dir, args.rules)
    return 0


if __name__ == "__main__":
    sys.exit(main())
