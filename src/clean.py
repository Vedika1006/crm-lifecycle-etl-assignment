"""Stage 2: clean and validate every field.

Each cleaning function either returns a clean value or raises CleanError with
a short reason code. The table helpers below turn a CleanError into a row in
the rejects list, so no row is ever dropped without a reason.
"""
from __future__ import annotations

import math
import re
from datetime import date, datetime
from typing import Any, Callable, Dict, Iterable, List, Optional, Set, Tuple

Row = Dict[str, Any]


class CleanError(Exception):
    """A value could not be cleaned. `code` is a short reason, `message` is for people."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


# A plausible email: local part, an @, a domain with at least one dot,
# and a top-level part of 2+ letters. Input is lower-cased before this check.
EMAIL_PATTERN = re.compile(r"^[a-z0-9._%+-]+@[a-z0-9-]+(\.[a-z0-9-]+)*\.[a-z]{2,}$")

# The three date formats in the extracts. DD/MM/YYYY is day-first (see DATA_DICTIONARY).
DATE_FORMATS = ("%Y-%m-%d", "%d/%m/%Y", "%d-%b-%Y")


# ---------------------------------------------------------------- field helpers

def clean_text(raw: Optional[str]) -> Optional[str]:
    """Remove leading and trailing spaces. A blank value becomes None."""
    if raw is None:
        return None
    value = raw.strip()
    return value if value else None


def clean_email(raw: Optional[str]) -> str:
    """Trim, lower-case and check the shape of an email address."""
    value = clean_text(raw)
    if value is None:
        raise CleanError("missing_email", "email is blank")
    value = value.lower()
    if not EMAIL_PATTERN.match(value):
        raise CleanError("invalid_email", "email '%s' is not a valid address" % raw.strip())
    return value


def clean_phone(raw: Optional[str]) -> Tuple[Optional[str], str]:
    """Keep the digits of a phone number. Returns (phone, quality).

    quality is "ok", "missing" (blank) or "incomplete" (too few digits or a
    placeholder such as 12345 or 99999). Incomplete phones are blanked out but
    the lead is kept, because the phone is not needed to route the lead.
    """
    value = clean_text(raw)
    if value is None:
        return None, "missing"
    digits = re.sub(r"\D", "", value)
    # Fewer than 10 digits, or one digit repeated, is not a usable phone number.
    if len(digits) < 10 or len(set(digits)) == 1:
        return None, "incomplete"
    prefix = "+" if value.startswith("+") else ""
    return prefix + digits, "ok"


def parse_date(raw: Optional[str]) -> date:
    """Read a date written as YYYY-MM-DD, DD/MM/YYYY or DD-Mon-YYYY."""
    value = clean_text(raw)
    if value is None:
        raise CleanError("unparseable_date", "date is blank")
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            continue  # try the next format
    raise CleanError("unparseable_date", "date '%s' is not in a known format" % value)


def parse_amount(raw: Optional[str]) -> float:
    """Turn '$24,000' or '5000' into a number."""
    value = clean_text(raw)
    if value is None:
        raise CleanError("unparseable_amount", "amount is blank")
    number_text = value.replace("$", "").replace(",", "").strip()
    try:
        number = float(number_text)
    except ValueError:
        raise CleanError("unparseable_amount", "amount '%s' is not a number" % value)
    if not math.isfinite(number) or number < 0:
        raise CleanError("unparseable_amount", "amount '%s' is not a valid amount" % value)
    return round(number, 2)


def clean_country(raw: Optional[str], aliases: Dict[str, str]) -> Optional[str]:
    """Map spelling variants (USA, US, united states) to one name. Unknown names are kept as typed."""
    value = clean_text(raw)
    if value is None:
        return None
    return aliases.get(value.lower(), value)


def clean_status(raw: Optional[str], valid_statuses: List[str]) -> str:
    """Fix the casing of a lead status ('NEW' -> 'New'). Anything else is rejected."""
    value = clean_text(raw)
    if value is None:
        raise CleanError("unknown_status", "lead status is blank")
    for valid in valid_statuses:
        if valid.lower() == value.lower():
            return valid
    raise CleanError("unknown_status", "lead status '%s' is not a known status" % value)


def clean_checked_value(raw: Optional[str], valid_values: List[str], code: str, label: str) -> str:
    """Trim a value and check it is in the allowed list (activity type, stage, status...)."""
    value = clean_text(raw)
    if value is None or value not in valid_values:
        raise CleanError(code, "%s '%s' is not recognised" % (label, value or ""))
    return value


def clean_company_size(raw: Optional[str]) -> Optional[int]:
    """Employee count as an integer. Blank or non-numeric becomes None (not a reject)."""
    value = clean_text(raw)
    if value is None:
        return None
    try:
        return int(value)
    except ValueError:
        return None


# ------------------------------------------------------------- row cleaners

def clean_lead(row: Row, rules: Dict[str, Any]) -> Row:
    """Clean one lead row. Raises CleanError if the email, status or date is unusable."""
    lead_id = clean_text(row.get("lead_id"))
    if lead_id is None:
        raise CleanError("missing_lead_id", "lead_id is blank")
    phone, phone_quality = clean_phone(row.get("phone"))
    return {
        "lead_id": lead_id,
        "first_name": clean_text(row.get("first_name")),
        "last_name": clean_text(row.get("last_name")),
        "email": clean_email(row.get("email")),
        "phone": phone,
        "phone_quality": phone_quality,
        "company": clean_text(row.get("company")),
        "company_size": clean_company_size(row.get("company_size")),
        "industry": clean_text(row.get("industry")),
        "country": clean_country(row.get("country"), rules["country_aliases"]),
        "source": clean_text(row.get("source")),
        "lead_status": clean_status(row.get("lead_status"), rules["valid_values"]["lead_status"]),
        "created_date": parse_date(row.get("created_date")).isoformat(),
        "owner": clean_text(row.get("owner")),
    }


def clean_activity(row: Row, rules: Dict[str, Any]) -> Row:
    """Clean one activity row."""
    return {
        "activity_id": clean_text(row.get("activity_id")),
        "lead_id": clean_text(row.get("lead_id")),
        "activity_type": clean_checked_value(
            row.get("activity_type"), rules["valid_values"]["activity_type"],
            "unknown_activity_type", "activity type"),
        "activity_date": parse_date(row.get("activity_date")).isoformat(),
    }


def clean_opportunity(row: Row, rules: Dict[str, Any]) -> Row:
    """Clean one opportunity row."""
    return {
        "opp_id": clean_text(row.get("opp_id")),
        "lead_id": clean_text(row.get("lead_id")),
        "stage": clean_checked_value(
            row.get("stage"), rules["valid_values"]["opportunity_stage"],
            "unknown_stage", "opportunity stage"),
        "amount": parse_amount(row.get("amount")),
        "close_date": parse_date(row.get("close_date")).isoformat(),
    }


def clean_order(row: Row, rules: Dict[str, Any]) -> Row:
    """Clean one order row."""
    return {
        "order_id": clean_text(row.get("order_id")),
        "lead_id": clean_text(row.get("lead_id")),
        "order_date": parse_date(row.get("order_date")).isoformat(),
        "amount": parse_amount(row.get("amount")),
        "contract_end_date": parse_date(row.get("contract_end_date")).isoformat(),
    }


def clean_ticket(row: Row, rules: Dict[str, Any]) -> Row:
    """Clean one support ticket row."""
    return {
        "ticket_id": clean_text(row.get("ticket_id")),
        "lead_id": clean_text(row.get("lead_id")),
        "opened_date": parse_date(row.get("opened_date")).isoformat(),
        "status": clean_checked_value(
            row.get("status"), rules["valid_values"]["ticket_status"], "unknown_ticket_status", "ticket status"),
        "severity": clean_checked_value(
            row.get("severity"), rules["valid_values"]["severity"], "unknown_severity", "severity"),
    }


# ------------------------------------------------------------- table helpers

def make_reject(source_file: str, row: Row, id_column: str, error: CleanError) -> Row:
    """Build one rejects.csv line: which file, which row, and why."""
    row_id = clean_text(row.get(id_column)) or "line %s" % row.get("_line", "?")
    return {
        "source_file": source_file,
        "row_id": row_id,
        "reason_code": error.code,
        "reason": error.message,
    }


def clean_table(rows: Iterable[Row], source_file: str, id_column: str,
                cleaner: Callable[[Row], Row]) -> Tuple[List[Row], List[Row]]:
    """Run one cleaner over every row. Returns (clean_rows, rejects)."""
    clean_rows: List[Row] = []
    rejects: List[Row] = []
    for row in rows:
        try:
            clean_rows.append(cleaner(row))
        except CleanError as error:
            rejects.append(make_reject(source_file, row, id_column, error))
    return clean_rows, rejects


def check_parent_links(rows: List[Row], source_file: str, id_column: str,
                       valid_lead_ids: Set[str], rejected_lead_ids: Set[str]) -> Tuple[List[Row], List[Row]]:
    """Keep child rows whose lead_id exists in the cleaned leads.

    A child whose lead was itself rejected gets reason parent_lead_rejected.
    A child pointing at a lead that does not exist at all gets unknown_lead_id.
    """
    kept: List[Row] = []
    rejects: List[Row] = []
    for row in rows:
        if row["lead_id"] in valid_lead_ids:
            kept.append(row)
            continue
        if row["lead_id"] in rejected_lead_ids:
            error = CleanError("parent_lead_rejected", "lead '%s' was rejected" % row["lead_id"])
        else:
            error = CleanError("unknown_lead_id", "lead_id '%s' does not exist in leads" % row["lead_id"])
        rejects.append(make_reject(source_file, row, id_column, error))
    return kept, rejects


def drop_duplicate_activities(rows: List[Row]) -> Tuple[List[Row], List[Row]]:
    """Keep the first row for each activity_id. Later repeats are rejected."""
    first_seen: Dict[str, Row] = {}
    kept: List[Row] = []
    rejects: List[Row] = []
    for row in rows:
        activity_id = row["activity_id"]
        if activity_id not in first_seen:
            first_seen[activity_id] = row
            kept.append(row)
            continue
        if first_seen[activity_id] == row:
            message = "exact duplicate of an earlier row with activity_id %s" % activity_id
        else:
            message = "activity_id %s is reused with different values" % activity_id
        rejects.append({
            "source_file": "activities.csv",
            "row_id": activity_id,
            "reason_code": "duplicate_activity_id",
            "reason": message,
        })
    return kept, rejects


def drop_future_activities(rows: List[Row], as_of: date) -> Tuple[List[Row], List[Row]]:
    """Reject activities dated after the as-of date (they cannot have happened yet)."""
    kept: List[Row] = []
    rejects: List[Row] = []
    for row in rows:
        if date.fromisoformat(row["activity_date"]) > as_of:
            rejects.append({
                "source_file": "activities.csv",
                "row_id": row["activity_id"],
                "reason_code": "activity_after_as_of",
                "reason": "activity dated %s is after the as-of date %s" % (row["activity_date"], as_of.isoformat()),
            })
        else:
            kept.append(row)
    return kept, rejects
