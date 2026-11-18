"""Unit tests for reading and cleaning values (pipeline/read.py): exact amounts and dates.

"Setup" where a test docstring has a test case ID means this test has no BK ID: no case in the
workbook (BK-001 to BK-089) matches it. It is a supporting unit test for the pipeline code.
"""

from datetime import date, datetime
from decimal import Decimal

import pytest

from pipeline.read import (
    parse_amount,
    parse_date,
    parse_date_of_birth,
    parse_timestamp,
    read_transactions,
)


@pytest.mark.unit
def test_verify_json_amounts_are_read_as_exact_decimals_not_floats(tmp_path):
    """Verify a JSON number is read as an exact Decimal, never a float. Setup | R13"""
    path = tmp_path / "transactions.json"
    path.write_text('[{"transaction_id": "T0000001", "amount": 33.33, "other": 1171.10}]')

    row = read_transactions(path)[0]

    assert isinstance(row["amount"], Decimal), f"amount is {type(row['amount'])}, not Decimal"
    assert row["amount"] == Decimal("33.33")
    assert str(row["other"]) == "1171.10", f"trailing zero lost: {row['other']!r}"


@pytest.mark.unit
@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (Decimal("59.38"), Decimal("59.38")),
        ("1,250.00", Decimal("1250.00")),  # D10: text with a thousands separator
        ("1,234,567.89", Decimal("1234567.89")),
        ("250.50", Decimal("250.50")),
        (" 99.10 ", Decimal("99.10")),
        ("-5.00", Decimal("-5.00")),  # readable, so "negative" is for the validation rule
        (0, Decimal(0)),
    ],
)
def test_verify_readable_amounts_are_cleaned_to_exact_decimals(value, expected):
    """Verify readable amounts, including text with thousands separators, become exact
    decimals. Setup | R9 | D10"""
    actual = parse_amount(value)
    assert actual == expected, f"{value!r} read as {actual!r}, expected {expected!r}"
    assert str(actual) == str(expected), f"{value!r}: digits changed to {actual!r}"


@pytest.mark.unit
@pytest.mark.parametrize(
    "value",
    ["abc", "", "12,50", "1,25,000.00", "1e3", "NaN", "Infinity", None, True, 12.5, [1], "--5"],
)
def test_verify_unreadable_amounts_give_none(value):
    """Verify an amount that cannot be read as a number gives None, not an error. Setup | R8"""
    assert parse_amount(value) is None, f"{value!r} should not be readable"


@pytest.mark.unit
def test_verify_a_date_in_the_form_yyyy_mm_dd_is_read():
    """Verify a YYYY-MM-DD date is read correctly. Setup | R9"""
    text = "2026-03-12"

    actual = parse_date(text)

    assert actual == date(2026, 3, 12), f"{text!r} read as {actual!r}"


@pytest.mark.unit
@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("1988-04-23", date(1988, 4, 23)),
        ("14/07/1990", date(1990, 7, 14)),  # day first, not month first
    ],
)
def test_verify_a_date_of_birth_in_either_allowed_form_is_read(text, expected):
    """Verify a date of birth as YYYY-MM-DD or DD/MM/YYYY is read correctly.
    Setup | R9 | D10"""
    actual = parse_date_of_birth(text)

    assert actual == expected, f"{text!r} read as {actual!r}, expected {expected!r}"


@pytest.mark.unit
@pytest.mark.parametrize("value", ["2026-02-30", "20260312", "2026-3-5", "12/03/26", "", None])
def test_verify_unreadable_dates_give_none(value):
    """Verify a date that is not real, or not in an allowed shape, gives None. Setup | R9"""
    assert parse_date(value) is None, f"{value!r} should not be a readable date"


@pytest.mark.unit
@pytest.mark.parametrize("value", ["1990-14-07", "31/02/1990", "07-14-1990", "not a date"])
def test_verify_unreadable_dates_of_birth_give_none(value):
    """Verify a date of birth in neither allowed form gives None. Setup | R9"""
    assert parse_date_of_birth(value) is None, f"{value!r} should not be a readable date"


@pytest.mark.unit
def test_verify_a_timestamp_is_read_as_naive_utc():
    """Verify a YYYY-MM-DDTHH:MM:SS timestamp is read, with no time zone attached. Setup | R7"""
    text = "2026-03-12T21:45:00"

    actual = parse_timestamp(text)

    assert actual == datetime(2026, 3, 12, 21, 45, 0), f"{text!r} read as {actual!r}"
    assert actual.tzinfo is None, "the timestamp should carry no time zone (it is UTC)"


@pytest.mark.unit
@pytest.mark.parametrize(
    "value", ["2026-03-12 21:45:00", "2026-03-12T25:00:00", "2026-03-12", None]
)
def test_verify_an_unreadable_timestamp_gives_none(value):
    """Verify a timestamp with a space instead of T, an impossible hour, no time, or no value
    gives None. Setup | R7"""
    # The value comes from the parameter

    actual = parse_timestamp(value)

    assert actual is None, f"{value!r} should not be a readable timestamp, got {actual!r}"
