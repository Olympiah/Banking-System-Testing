"""Golden dataset: conversion to KES and rounding (BK-032 to BK-036, BK-040).

Each test reads the warehouse that the golden_run fixture (tests/conftest.py) built from
tests/fixtures/golden/. Expected values are typed in from docs/04-expected-results.md.
"""

from datetime import date
from decimal import Decimal

import duckdb
import pytest


def query(golden_run, sql: str) -> list[tuple]:
    """Run one SQL query on the golden warehouse and return all result rows.

    Each row is a tuple, for example [(Decimal("4682.87"),)] is one row with one money column.
    """
    # golden_run.warehouse is the DuckDB file the fixture wrote. read_only: a test only looks.
    # "with" closes the file again when the block ends.
    with duckdb.connect(str(golden_run.warehouse), read_only=True) as db:
        return db.execute(sql).fetchall()  # fetchall() gives every row as a list of tuples


def conversion_of(golden_run, transaction_id: str) -> list[tuple]:
    """The conversion columns of one transaction: [(fx_rate, fx_rate_date, amount_kes)].

    For example, conversion_of(golden_run, "T0000003") looks up Amina's 250.00 USD deposit.
    """
    # The ? is filled with transaction_id by DuckDB, so the ID is not pasted into the SQL text.
    with duckdb.connect(str(golden_run.warehouse), read_only=True) as db:
        return db.execute(
            "SELECT fx_rate, fx_rate_date, amount_kes FROM fact_transaction "
            "WHERE transaction_id = ?",
            [transaction_id],  # the list of values for the ? marks, in order
        ).fetchall()


@pytest.mark.integration
def test_verify_a_weekday_usd_transaction_is_converted_with_that_days_rate(golden_run):
    """Verify a weekday USD transaction is converted with that day's rate.
    BK-032 | R4 | none"""
    rows = conversion_of(golden_run, "T0000003")

    # EX-06: Thursday 12 March, USD 129.4000; 250.00 x 129.4000 = 32,350.00.
    expected = [(Decimal("129.4000"), date(2026, 3, 12), Decimal("32350.00"))]

    assert rows == expected, f"T0000003 (fx_rate, fx_rate_date, amount_kes): {rows}"


@pytest.mark.integration
def test_verify_a_saturday_transaction_uses_fridays_exchange_rate(golden_run):
    """Verify a Saturday transaction uses Friday's exchange rate.
    BK-033 | R4 | E4"""
    rows = conversion_of(golden_run, "T0000004")

    # EX-07: Saturday 14 March has no rate, so Friday 13 March's USD 129.5000 is used;
    # 2.50 x 129.5000 = 323.75.
    expected = [(Decimal("129.5000"), date(2026, 3, 13), Decimal("323.75"))]

    assert rows == expected, f"T0000004 (fx_rate, fx_rate_date, amount_kes): {rows}"


@pytest.mark.integration
def test_verify_a_kes_transaction_uses_a_rate_of_one(golden_run):
    """Verify KES transactions use a rate of 1.0000.
    BK-034 | R4 | none"""
    rows = conversion_of(golden_run, "T0000001")

    # EX-04: KES on Thursday 12 March; 5,000.00 x 1.0000 = 5,000.00.
    expected = [(Decimal("1.0000"), date(2026, 3, 12), Decimal("5000.00"))]

    assert rows == expected, f"T0000001 (fx_rate, fx_rate_date, amount_kes): {rows}"


@pytest.mark.integration
def test_verify_a_weekend_kes_transaction_records_fridays_date_as_its_rate_date(golden_run):
    """Verify a weekend KES transaction records Friday's date as its rate date.
    BK-035 | R4 | E4"""
    rows = conversion_of(golden_run, "T0000011")

    # EX-14: business date Sunday 15 March, rate date Friday 13 March; 12.35 x 1.0000 = 12.35.
    expected = [(Decimal("1.0000"), date(2026, 3, 13), Decimal("12.35"))]

    assert rows == expected, f"T0000011 (fx_rate, fx_rate_date, amount_kes): {rows}"


@pytest.mark.integration
def test_verify_a_sunday_night_utc_posting_uses_mondays_rate(golden_run):
    """Verify a Monday transaction posted on Sunday night UTC uses Monday's rate.
    BK-036 | R4 | none"""
    rows = conversion_of(golden_run, "T0000010")

    # EX-13: business date Monday 16 March, GBP 164.2500; 1,250.00 x 164.2500 = 205,312.50.
    expected = [(Decimal("164.2500"), date(2026, 3, 16), Decimal("205312.50"))]

    assert rows == expected, f"T0000010 (fx_rate, fx_rate_date, amount_kes): {rows}"


@pytest.mark.integration
def test_verify_a_kes_amount_ending_in_half_a_cent_is_rounded_up(golden_run):
    """Verify a KES amount ending in exactly half a cent is rounded up.
    BK-040 | R13 | none"""
    rows = query(
        golden_run,
        "SELECT amount_kes FROM fact_transaction WHERE transaction_id = 'T0000007'",
    )

    # EX-10: 33.33 x 140.5000 = 4,682.865, stored as 4,682.87 (half rounded away from zero).
    # Floating-point money gives 4,682.86 instead.
    expected = [(Decimal("4682.87"),)]

    assert rows == expected, f"T0000007 (amount_kes): {rows}"
