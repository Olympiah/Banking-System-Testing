"""Unit tests for the EAT business date (pipeline/business_date.py, BR-10).

"Setup" where a test docstring has a test case ID means this test has no BK ID: no case in the
workbook (BK-001 to BK-089) matches it. It is a supporting unit test for the pipeline code.
"""

from datetime import date, datetime

import pytest

from pipeline.business_date import eat_business_date


@pytest.mark.unit
def test_verify_morning_posting_keeps_its_utc_date():
    """Verify a posting at 07:30 UTC keeps the same business date. Setup | R7"""
    assert eat_business_date(datetime(2026, 3, 12, 7, 30, 0)) == date(2026, 3, 12)


@pytest.mark.unit
def test_verify_posting_one_second_before_21_00_utc_stays_on_the_same_day():
    """Verify a posting at 20:59:59 UTC stays on the same business date. Setup | R7"""
    actual = eat_business_date(datetime(2026, 3, 15, 20, 59, 59))
    assert actual == date(2026, 3, 15), f"20:59:59 UTC gave {actual}, expected 2026-03-15"


@pytest.mark.unit
def test_verify_posting_at_exactly_21_00_utc_moves_to_the_next_day():
    """Verify a posting at exactly 21:00:00 UTC moves to the next business date. Setup | R7"""
    actual = eat_business_date(datetime(2026, 3, 13, 21, 0, 0))
    assert actual == date(2026, 3, 14), f"21:00:00 UTC gave {actual}, expected 2026-03-14"


@pytest.mark.unit
def test_verify_posting_at_23_59_59_utc_moves_to_the_next_day():
    """Verify a posting at 23:59:59 UTC moves to the next business date. Setup | R7"""
    assert eat_business_date(datetime(2026, 3, 12, 23, 59, 59)) == date(2026, 3, 13)


@pytest.mark.unit
@pytest.mark.parametrize(
    ("posted_at_utc", "expected"),
    [
        (datetime(2026, 3, 31, 22, 0, 0), date(2026, 4, 1)),  # month end
        (datetime(2025, 12, 31, 21, 0, 0), date(2026, 1, 1)),  # year end
        (datetime(2026, 2, 28, 21, 30, 0), date(2026, 3, 1)),  # February in a non-leap year
    ],
)
def test_verify_late_posting_on_the_last_day_of_a_period_moves_into_the_next_period(
    posted_at_utc, expected
):
    """Verify a late-night posting on a month or year end moves to the first of the next
    period. Setup | R7"""
    actual = eat_business_date(posted_at_utc)
    assert actual == expected, f"{posted_at_utc} UTC gave {actual}, expected {expected}"
