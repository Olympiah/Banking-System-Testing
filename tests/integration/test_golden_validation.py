"""Golden dataset: validation and messy source formats (BK-003, BK-020, BK-021).

Each test reads the warehouse that the golden_run fixture (tests/conftest.py) built from
tests/fixtures/golden/. Expected values are typed in from docs/04-expected-results.md.
"""

from decimal import Decimal

import duckdb
import pytest


def query(golden_run, sql: str) -> list[tuple]:
    """Run one SQL query on the golden warehouse and return all result rows.

    Each row is a tuple, for example [("C00002",)] is one row with one column, and [] is no rows.
    """
    # golden_run.warehouse is the DuckDB file the fixture wrote. read_only: a test only looks.
    # "with" closes the file again when the block ends.
    with duckdb.connect(str(golden_run.warehouse), read_only=True) as db:
        return db.execute(sql).fetchall()  # fetchall() gives every row as a list of tuples


@pytest.mark.integration
def test_verify_the_run_completes_with_no_rejections_when_all_columns_are_as_expected(golden_run):
    """Verify the run completes when all four source files have exactly the expected columns.
    BK-003 | R9 | none"""
    # Every quarantined row, whatever its reason. A clean run leaves this table empty.
    rejected = query(golden_run, "SELECT source_file, record_id, reason FROM rejected_records")

    # Three facts compared together: how the run ended, its stop error, and the rejected rows.
    actual = (golden_run.result.status, golden_run.result.error, rejected)
    # EX-01: the run completes with no run error. EX-02: rejected_records is empty.
    expected = ("completed", None, [])

    assert actual == expected, f"(status, error, rejected rows): {actual}"


@pytest.mark.integration
def test_verify_an_amount_sent_as_text_with_separators_loads_as_the_correct_number(golden_run):
    """Verify an amount sent as text with thousands separators is loaded as the correct number.
    BK-020 | R9 | D10"""
    # T0000010 is the row whose amount is the text "1,250.00" in transactions.json.
    rows = query(
        golden_run,
        "SELECT amount, amount_kes FROM fact_transaction WHERE transaction_id = 'T0000010'",
    )

    # EX-13: read as 1,250.00 GBP; 1,250.00 x 164.2500 = 205,312.50 KES.
    # Decimal("...") is an exact number, the same kind DuckDB returns for a DECIMAL column.
    expected = [(Decimal("1250.00"), Decimal("205312.50"))]

    # A list of one tuple: this also fails if the row is missing (it was rejected) or doubled.
    assert rows == expected, f"T0000010 (amount, amount_kes): {rows}"


@pytest.mark.integration
def test_verify_customers_with_either_date_of_birth_format_are_loaded(golden_run):
    """Verify customers with dates of birth in either allowed format are loaded, not rejected.
    BK-021 | R9 | D10"""
    # C00002's date of birth is written 14/07/1990 (DD/MM/YYYY); the others use YYYY-MM-DD.
    loaded = query(golden_run, "SELECT customer_id FROM dim_customer WHERE customer_id = 'C00002'")
    # The pass criteria ask for no rejected rows at all, so there is no WHERE clause.
    rejected = query(golden_run, "SELECT source_file, record_id, reason FROM rejected_records")

    # EX-18: C00002 is loaded (one version). EX-02: nothing is rejected.
    expected = ([("C00002",)], [])

    assert (loaded, rejected) == expected, f"C00002 rows: {loaded}, rejected rows: {rejected}"
