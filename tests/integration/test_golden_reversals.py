"""Golden dataset: reversed transactions and their corrections (BK-053, BK-054, BK-055).

On A00003, T0000005 (a 1,000.00 deposit on 12 March) is reversed, and T0000006 (100.00 on
16 March) is its correction. Each test queries the golden warehouse through the golden_query
fixture (tests/conftest.py). Expected values are typed in from docs/04-expected-results.md.
"""

from datetime import date
from decimal import Decimal as D  # D("1200.00") is an exact number, as DuckDB returns money

import pytest


@pytest.mark.integration
def test_verify_a_reversed_transaction_does_not_count_towards_the_balance(golden_query):
    """Verify a reversed transaction does not count towards the balance.
    BK-053 | R5 | E2"""
    rows = golden_query(
        "SELECT total_credits, closing_balance FROM daily_balance "
        "WHERE account_id = 'A00003' AND balance_date = DATE '2026-03-12'"
    )

    # EX-30: the reversed 1,000.00 is left out, so credits are 0.00 and the balance stays at
    # the opening 1,200.00.
    expected = [(D("0.00"), D("1200.00"))]

    assert rows == expected, f"A00003 on 12 March (total_credits, closing_balance): {rows}"


@pytest.mark.integration
def test_verify_a_correction_counts_on_its_own_business_date(golden_query):
    """Verify a correction counts on its own business date.
    BK-054 | R5 | E2"""
    # All of A00003's rows; in the golden dataset they run from 12 to 16 March.
    rows = golden_query(
        "SELECT balance_date, opening_balance, total_credits, total_debits, closing_balance, "
        "fx_rate, closing_balance_kes FROM daily_balance "
        "WHERE account_id = 'A00003' ORDER BY balance_date"
    )

    # Columns: date, opening, credits, debits, closing, fx_rate, closing in KES.
    expected = [
        # EX-30: 1,200.00 x 140.2500 = 168,300.00 (the reversed deposit is left out)
        (date(2026, 3, 12), D("1200.00"), D("0.00"), D("0.00"), D("1200.00"),
         D("140.2500"), D("168300.00")),
        # EX-31: 1,200.00 - 33.33 = 1,166.67; x 140.5000 = 163,917.135, stored 163,917.14
        (date(2026, 3, 13), D("1200.00"), D("0.00"), D("33.33"), D("1166.67"),
         D("140.5000"), D("163917.14")),
        # EX-32: Saturday, no transactions, Friday's rate
        (date(2026, 3, 14), D("1166.67"), D("0.00"), D("0.00"), D("1166.67"),
         D("140.5000"), D("163917.14")),
        # EX-33: Sunday, no transactions, Friday's rate
        (date(2026, 3, 15), D("1166.67"), D("0.00"), D("0.00"), D("1166.67"),
         D("140.5000"), D("163917.14")),
        # EX-34: the correction counts today: 1,166.67 + 100.00 = 1,266.67; x 140.1000 =
        # 177,460.467, stored 177,460.47
        (date(2026, 3, 16), D("1166.67"), D("100.00"), D("0.00"), D("1266.67"),
         D("140.1000"), D("177460.47")),
    ]  # fmt: skip

    assert rows == expected, (
        f"A00003 rows not expected: {[row for row in rows if row not in expected]}; "
        f"expected rows missing: {[row for row in expected if row not in rows]}; all rows: {rows}"
    )


@pytest.mark.integration
def test_verify_a_reversed_transaction_is_still_loaded_with_status_reversed(golden_query):
    """Verify a reversed transaction is still loaded with status reversed.
    BK-055 | R5 | E2"""
    rows = golden_query("SELECT status FROM fact_transaction WHERE transaction_id = 'T0000005'")

    # EX-08: exactly one row, kept for the audit trail.
    expected = [("reversed",)]

    assert rows == expected, f"T0000005 (status): {rows}"
