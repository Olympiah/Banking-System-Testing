"""Golden dataset: the business date, the date in EAT (UTC+3) (BK-026 to BK-029, BK-031).

Each test reads the warehouse that the golden_run fixture (tests/conftest.py) built from
tests/fixtures/golden/. Expected values are typed in from docs/04-expected-results.md.
"""

from datetime import date

import duckdb
import pytest


def query(golden_run, sql: str) -> list[tuple]:
    """Run one SQL query on the golden warehouse and return all result rows.

    Each row is a tuple, for example [(date(2026, 3, 13),)] is one row with one date column.
    """
    # golden_run.warehouse is the DuckDB file the fixture wrote. read_only: a test only looks.
    # "with" closes the file again when the block ends.
    with duckdb.connect(str(golden_run.warehouse), read_only=True) as db:
        return db.execute(sql).fetchall()  # fetchall() gives every row as a list of tuples


@pytest.mark.integration
def test_verify_a_posting_at_2145_utc_is_booked_on_the_next_business_date(golden_run):
    """Verify a transaction posted at 21:45 UTC is booked on the next business date.
    BK-026 | R7 | E1"""
    rows = query(
        golden_run,
        "SELECT business_date FROM fact_transaction WHERE transaction_id = 'T0000002'",
    )

    # EX-05: posted 12 March 21:45 UTC, which is 13 March 00:45 in EAT.
    expected = [(date(2026, 3, 13),)]  # one row, one column; the comma makes it a tuple

    assert rows == expected, f"T0000002 (business_date): {rows}"


@pytest.mark.integration
def test_verify_a_posting_at_exactly_2100_utc_is_booked_on_the_next_business_date(golden_run):
    """Verify a transaction posted at exactly 21:00:00 UTC is booked on the next business date.
    BK-027 | R7 | E1"""
    rows = query(
        golden_run,
        "SELECT business_date FROM fact_transaction WHERE transaction_id = 'T0000012'",
    )

    # EX-15: posted 13 March 21:00:00 UTC, which is 14 March 00:00:00 in EAT.
    expected = [(date(2026, 3, 14),)]

    assert rows == expected, f"T0000012 (business_date): {rows}"


@pytest.mark.integration
def test_verify_a_posting_at_205959_utc_stays_on_the_same_business_date(golden_run):
    """Verify a transaction posted at 20:59:59 UTC stays on the same business date.
    BK-028 | R7 | E1"""
    rows = query(
        golden_run,
        "SELECT business_date FROM fact_transaction WHERE transaction_id = 'T0000011'",
    )

    # EX-14: posted 15 March 20:59:59 UTC, which is 15 March 23:59:59 in EAT.
    expected = [(date(2026, 3, 15),)]

    assert rows == expected, f"T0000011 (business_date): {rows}"


@pytest.mark.integration
def test_verify_a_sunday_2330_utc_posting_is_booked_on_monday(golden_run):
    """Verify a Sunday 23:30 UTC posting is booked on Monday.
    BK-029 | R7 | E1"""
    rows = query(
        golden_run,
        "SELECT business_date FROM fact_transaction WHERE transaction_id = 'T0000010'",
    )

    # EX-13: posted Sunday 15 March 23:30 UTC, which is Monday 16 March 02:30 in EAT.
    expected = [(date(2026, 3, 16),)]

    assert rows == expected, f"T0000010 (business_date): {rows}"


@pytest.mark.integration
def test_verify_a_customer_change_at_2215_utc_starts_on_the_next_eat_date(golden_run):
    """Verify a customer change recorded at 22:15 UTC starts the new version on the next EAT date.
    BK-031 | R7 | E1, E3"""
    # C00001 has two versions; the city picks the new one (the move to Mombasa).
    rows = query(
        golden_run,
        "SELECT valid_from FROM dim_customer WHERE customer_id = 'C00001' AND city = 'Mombasa'",
    )

    # EX-17: updated 13 March 22:15 UTC, which is 14 March 01:15 in EAT.
    expected = [(date(2026, 3, 14),)]

    assert rows == expected, f"C00001 Mombasa version (valid_from): {rows}"
