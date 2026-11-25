"""Golden dataset: transfers and the reconciliation report (BK-065, BK-069).

Each test queries the golden warehouse through the golden_query fixture (tests/conftest.py).
Expected values are typed in from docs/04-expected-results.md.
"""

from datetime import date
from decimal import Decimal as D  # D("0.00") is an exact number, as DuckDB returns money

import pytest


@pytest.mark.integration
def test_verify_a_transfer_debit_has_a_matching_credit_on_the_counterparty_account(golden_query):
    """Verify a transfer debit has a matching credit on the counterparty account.
    BK-065 | R14 | none"""
    # The reconciliation result for transfers.
    check = golden_query(
        "SELECT source_value, warehouse_value, rejected_value, difference, passed "
        "FROM recon_report WHERE check_name = 'transfer_pairs'"
    )
    # The two sides of the transfer, the debit (T0000008) first.
    sides = golden_query(
        "SELECT transaction_id, account_id, direction, counterparty_account_id, amount, "
        "currency, business_date FROM fact_transaction "
        "WHERE transaction_id IN ('T0000008', 'T0000009') ORDER BY transaction_id"
    )

    # EX-48: 1 transfer debit in the source, 1 matched, 0 rejected, difference 0, passed.
    expected_check = [(D(1), D(1), D(0), D(0), True)]
    # EX-11, EX-12 and the golden input: same amount, currency and business date, and each side
    # names the other account.
    expected_sides = [
        ("T0000008", "A00005", "debit", "A00001", D("3000.00"), "KES", date(2026, 3, 13)),
        ("T0000009", "A00001", "credit", "A00005", D("3000.00"), "KES", date(2026, 3, 13)),
    ]

    assert (check, sides) == (expected_check, expected_sides), (
        f"transfer_pairs row: {check}; transfer transactions: {sides}"
    )


@pytest.mark.integration
def test_verify_the_golden_reconciliation_report_matches_the_hand_calculated_values(golden_query):
    """Verify the golden reconciliation report matches the hand-calculated values.
    BK-069 | R1 | none"""
    rows = golden_query(
        "SELECT check_name, source_value, warehouse_value, rejected_value, difference, passed "
        "FROM recon_report"
    )

    # Columns: check, source, warehouse, rejected, difference, passed.
    # "fmt: off" keeps one check per line.
    # fmt: off
    expected = [
        ("customer_count", D(4), D(4), D(0), D(0), True),     # EX-41
        ("account_count", D(5), D(5), D(0), D(0), True),      # EX-42
        ("transaction_count", D(12), D(12), D(0), D(0), True),  # EX-43
        # EX-44: 5,000.00 + 2,000.00 + 3,000.00 + 3,000.00 + 12.35 = 13,012.35
        ("total_amount_KES", D("13012.35"), D("13012.35"), D("0.00"), D("0.00"), True),
        # EX-45: 250.00 + 2.50 + 100.00 = 352.50
        ("total_amount_USD", D("352.50"), D("352.50"), D("0.00"), D("0.00"), True),
        # EX-46: 1,000.00 + 100.00 + 33.33 = 1,133.33 (the reversed 1,000.00 counts here)
        ("total_amount_EUR", D("1133.33"), D("1133.33"), D("0.00"), D("0.00"), True),
        # EX-47: T0000010 only
        ("total_amount_GBP", D("1250.00"), D("1250.00"), D("0.00"), D("0.00"), True),
        ("transfer_pairs", D(1), D(1), D(0), D(0), True),     # EX-48
    ]
    # fmt: on

    # sorted() puts both lists in check_name order, because the table has no required order.
    assert sorted(rows) == sorted(expected), (
        f"rows not expected: {[row for row in rows if row not in expected]}; "
        f"expected rows missing: {[row for row in expected if row not in rows]}; all rows: {rows}"
    )
