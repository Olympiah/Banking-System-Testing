"""Unit tests for step 4, the business date column (pipeline/business_step.py, BR-10, F4).

"Setup" where a test docstring has a test case ID means this test has no BK ID: no case in the
workbook (BK-001 to BK-089) matches it. It is a supporting unit test for the pipeline code.
"""

from datetime import date, datetime
from decimal import Decimal

import pytest

from pipeline.business_step import add_business_date
from pipeline.config import FAULT_IDS, Config


def config(**faults_on: bool) -> Config:
    """A config with every fault off, except the ones given (for example F4=True).

    config(**faults_on) builds a Config object with every fault id in FAULT_IDS set to False.
    If you pass F4=True, only that one fault is switched on. In most tests nothing is passed,
    so the pipeline runs with no faults on. A test builds its own Config this way instead of
    reading pipeline_config.yaml, so it never depends on what is in that file.
    """
    faults = {fault_id: False for fault_id in FAULT_IDS}
    # {**faults, **faults_on}: start from all-off, then let the given switches override it.
    return Config(rejection_threshold=Decimal("0.05"), faults={**faults, **faults_on})


def transaction_row(posted_at: datetime, **changes) -> dict:
    """An accepted transaction row, as step 3 hands it on: posted_at is a datetime in UTC.

    Only the columns step 4 needs are filled in. **changes overrides any of them, for example
    transaction_row(when, transaction_id="T0000002").
    """
    row = {"transaction_id": "T0000001", "amount": Decimal("100.00"), "posted_at": posted_at}
    return {**row, **changes}


@pytest.mark.unit
def test_verify_a_posting_at_21_00_utc_gets_the_next_day_as_business_date():
    """Verify a posting at 21:00:00 UTC gets the next calendar day as its business date.
    Setup | R7"""
    rows = [transaction_row(datetime(2026, 3, 13, 21, 0, 0))]

    result = add_business_date(rows, config())

    assert result[0]["business_date"] == date(2026, 3, 14), f"row: {result[0]}"


@pytest.mark.unit
def test_verify_a_posting_at_20_59_59_utc_keeps_its_utc_date_as_business_date():
    """Verify a posting at 20:59:59 UTC keeps its UTC date as its business date. Setup | R7"""
    rows = [transaction_row(datetime(2026, 3, 13, 20, 59, 59))]

    result = add_business_date(rows, config())

    assert result[0]["business_date"] == date(2026, 3, 13), f"row: {result[0]}"


@pytest.mark.unit
def test_verify_a_posting_at_23_59_59_utc_gets_the_next_day_as_business_date():
    """Verify a posting at 23:59:59 UTC gets the next calendar day as its business date.
    Setup | R7"""
    rows = [transaction_row(datetime(2026, 3, 13, 23, 59, 59))]

    result = add_business_date(rows, config())

    assert result[0]["business_date"] == date(2026, 3, 14), f"row: {result[0]}"


@pytest.mark.unit
def test_verify_a_late_posting_at_the_end_of_a_month_gets_the_first_of_the_next_month():
    """Verify a posting at 22:00:00 UTC on 31 March gets 1 April as its business date.
    Setup | R7"""
    rows = [transaction_row(datetime(2026, 3, 31, 22, 0, 0))]

    result = add_business_date(rows, config())

    assert result[0]["business_date"] == date(2026, 4, 1), f"row: {result[0]}"


@pytest.mark.unit
def test_verify_the_step_keeps_every_row_and_its_order():
    """Verify the step returns the same number of rows in the same order. Setup | R7"""
    rows = [
        transaction_row(datetime(2026, 3, 13, 9, 0, 0), transaction_id="T0000001"),
        transaction_row(datetime(2026, 3, 13, 22, 0, 0), transaction_id="T0000002"),
        transaction_row(datetime(2026, 3, 12, 8, 0, 0), transaction_id="T0000003"),
    ]

    result = add_business_date(rows, config())

    assert [row["transaction_id"] for row in result] == ["T0000001", "T0000002", "T0000003"]


@pytest.mark.unit
def test_verify_the_step_leaves_the_other_columns_unchanged():
    """Verify the step changes no column other than adding business_date. Setup | R7"""
    row = transaction_row(datetime(2026, 3, 13, 22, 0, 0))

    result = add_business_date([row], config())

    assert {k: v for k, v in result[0].items() if k != "business_date"} == row


@pytest.mark.unit
def test_verify_the_step_does_not_change_the_rows_it_is_given():
    """Verify the input rows have no business_date after the step has run. Setup | R7"""
    row = transaction_row(datetime(2026, 3, 13, 22, 0, 0))

    add_business_date([row], config())

    assert "business_date" not in row, f"input row was changed: {row}"


@pytest.mark.unit
def test_verify_with_f4_on_a_posting_at_21_00_utc_keeps_its_utc_date():
    """Verify with fault F4 on, a posting at 21:00:00 UTC keeps its UTC date, the wrong day.
    Setup | R7 | F4"""
    rows = [transaction_row(datetime(2026, 3, 13, 21, 0, 0))]

    result = add_business_date(rows, config(F4=True))

    assert result[0]["business_date"] == date(2026, 3, 13), f"row: {result[0]}"


@pytest.mark.unit
def test_verify_with_f4_on_a_posting_at_23_59_59_utc_keeps_its_utc_date():
    """Verify with fault F4 on, a posting at 23:59:59 UTC keeps its UTC date, the wrong day.
    Setup | R7 | F4"""
    rows = [transaction_row(datetime(2026, 3, 13, 23, 59, 59))]

    result = add_business_date(rows, config(F4=True))

    assert result[0]["business_date"] == date(2026, 3, 13), f"row: {result[0]}"


@pytest.mark.unit
def test_verify_with_f4_on_a_morning_posting_is_unaffected():
    """Verify with fault F4 on, a posting at 07:30 UTC still gets its UTC date, which is
    also its EAT date. Setup | R7 | F4"""
    rows = [transaction_row(datetime(2026, 3, 13, 7, 30, 0))]

    result = add_business_date(rows, config(F4=True))

    assert result[0]["business_date"] == date(2026, 3, 13), f"row: {result[0]}"
