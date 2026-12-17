"""Tests for the cleaning rules: dates, emails, amounts, phones, country and status."""
from datetime import date

import pytest

from src.clean import (CleanError, clean_country, clean_email, clean_lead, clean_phone,
                       clean_status, parse_amount, parse_date)
from src.config import load_rules

RULES = load_rules()


# ---- dates

def test_parses_iso_date():
    assert parse_date("2026-04-09") == date(2026, 4, 9)


def test_parses_day_first_slash_date():
    # 01/09/2026 is 1 September, not 9 January (DD/MM per the data dictionary).
    assert parse_date("01/09/2026") == date(2026, 9, 1)


def test_parses_day_month_name_date():
    assert parse_date("30-Mar-2026") == date(2026, 3, 30)


def test_strips_spaces_around_date():
    assert parse_date("  2026-04-09 ") == date(2026, 4, 9)


def test_unparseable_date_is_a_clean_error():
    with pytest.raises(CleanError) as info:
        parse_date("2026/13/45")
    assert info.value.code == "unparseable_date"


def test_blank_date_is_a_clean_error():
    with pytest.raises(CleanError) as info:
        parse_date("   ")
    assert info.value.code == "unparseable_date"


# ---- emails

def test_email_is_trimmed_and_lower_cased():
    assert clean_email("  NOAH.LEE@ZEN-FOODS-47.EXAMPLE.COM ") == "noah.lee@zen-foods-47.example.com"


def test_blank_email_is_missing():
    with pytest.raises(CleanError) as info:
        clean_email("")
    assert info.value.code == "missing_email"


@pytest.mark.parametrize("bad", ["john.doe@@mail.com", "no-at-sign.com", "a@b", "x y@z.com"])
def test_malformed_email_is_invalid(bad):
    with pytest.raises(CleanError) as info:
        clean_email(bad)
    assert info.value.code == "invalid_email"


# ---- amounts

def test_amount_with_dollar_and_commas():
    assert parse_amount("$24,000") == 24000.0


def test_plain_amount():
    assert parse_amount("5000") == 5000.0


def test_amount_text_is_a_clean_error():
    with pytest.raises(CleanError) as info:
        parse_amount("lots")
    assert info.value.code == "unparseable_amount"


def test_negative_amount_is_rejected():
    with pytest.raises(CleanError):
        parse_amount("-5")


# ---- country

@pytest.mark.parametrize("raw, expected", [
    ("USA", "United States"),
    ("US", "United States"),
    ("United States", "United States"),
    ("India", "India"),
    ("india", "India"),
    ("IN", "India"),
    ("UK", "United Kingdom"),
    ("United Kingdom", "United Kingdom"),
    ("UAE", "UAE"),
])
def test_country_spellings_map_to_one_value(raw, expected):
    assert clean_country(raw, RULES["country_aliases"]) == expected


def test_blank_country_is_none():
    assert clean_country("  ", RULES["country_aliases"]) is None


# ---- phone

def test_phone_digits_are_kept():
    assert clean_phone("(885) 555-6147") == ("8855556147", "ok")


def test_phone_plus_sign_is_kept():
    assert clean_phone("+91 9877834855") == ("+919877834855", "ok")


def test_placeholder_phone_is_blanked_but_flagged():
    assert clean_phone("12345") == (None, "incomplete")


def test_blank_phone_is_missing():
    assert clean_phone("") == (None, "missing")


# ---- status and lead row

def test_status_casing_is_fixed():
    assert clean_status("CONVERTED", RULES["valid_values"]["lead_status"]) == "Converted"
    assert clean_status("working", RULES["valid_values"]["lead_status"]) == "Working"


def test_unknown_status_is_rejected():
    with pytest.raises(CleanError) as info:
        clean_status("Maybe", RULES["valid_values"]["lead_status"])
    assert info.value.code == "unknown_status"


def _lead_row(**overrides):
    row = {
        "lead_id": "L0001", "first_name": " Emma ", "last_name": "Roy",
        "email": " Emma.Roy@Example.com ", "phone": "(885) 555-6147", "company": "Zen Studio 41",
        "company_size": "150", "industry": "Healthcare", "country": "USA", "source": "Paid Search",
        "lead_status": "converted", "created_date": "09-Apr-2026", "owner": "",
        "_line": 2,
    }
    row.update(overrides)
    return row


def test_clean_lead_applies_every_rule():
    lead = clean_lead(_lead_row(), RULES)
    assert lead["first_name"] == "Emma"
    assert lead["email"] == "emma.roy@example.com"
    assert lead["country"] == "United States"
    assert lead["lead_status"] == "Converted"
    assert lead["created_date"] == "2026-04-09"
    assert lead["company_size"] == 150
    assert lead["owner"] is None


def test_clean_lead_blank_company_size_becomes_none():
    assert clean_lead(_lead_row(company_size=""), RULES)["company_size"] is None


def test_clean_lead_without_email_is_rejected():
    with pytest.raises(CleanError) as info:
        clean_lead(_lead_row(email=""), RULES)
    assert info.value.code == "missing_email"
