"""Golden dataset: daily balances (BK-041, BK-058, BK-062, BK-063).

Each test queries the golden warehouse through the golden_query fixture (tests/conftest.py).
Expected values are typed in from docs/04-expected-results.md, section "daily_balance".
"""

from datetime import date
from decimal import Decimal as D  # D("1200.00") is an exact number, as DuckDB returns money

import pytest

# The columns of daily_balance that the expected rows below list, in this order.
COLUMNS = (
    "account_id, balance_date, opening_balance, total_credits, total_debits, closing_balance, "
    "fx_rate, closing_balance_kes"
)

# One list per account, typed in by hand. Every row is:
# (account, date, opening, credits, debits, closing, fx_rate, closing in KES)
# "fmt: off" stops ruff from putting every value on its own line.
# fmt: off
A00001_ROWS = [  # KES
    # EX-20: 10,000.00 + 5,000.00 = 15,000.00
    ("A00001", date(2026, 3, 12), D("10000.00"), D("5000.00"), D("0.00"), D("15000.00"),
     D("1.0000"), D("15000.00")),
    # EX-21: 15,000.00 + 3,000.00 - 2,000.00 = 16,000.00
    ("A00001", date(2026, 3, 13), D("15000.00"), D("3000.00"), D("2000.00"), D("16000.00"),
     D("1.0000"), D("16000.00")),
    # EX-22: no transactions
    ("A00001", date(2026, 3, 14), D("16000.00"), D("0.00"), D("0.00"), D("16000.00"),
     D("1.0000"), D("16000.00")),
    # EX-23: 16,000.00 + 12.35 = 16,012.35
    ("A00001", date(2026, 3, 15), D("16000.00"), D("12.35"), D("0.00"), D("16012.35"),
     D("1.0000"), D("16012.35")),
    # EX-24: no transactions
    ("A00001", date(2026, 3, 16), D("16012.35"), D("0.00"), D("0.00"), D("16012.35"),
     D("1.0000"), D("16012.35")),
]
A00002_ROWS = [  # USD
    # EX-25: 500.00 + 250.00 = 750.00; x 129.4000 = 97,050.00
    ("A00002", date(2026, 3, 12), D("500.00"), D("250.00"), D("0.00"), D("750.00"),
     D("129.4000"), D("97050.00")),
    # EX-26: no transactions; 750.00 x 129.5000 = 97,125.00
    ("A00002", date(2026, 3, 13), D("750.00"), D("0.00"), D("0.00"), D("750.00"),
     D("129.5000"), D("97125.00")),
    # EX-27: debits 2.50 + 100.00 = 102.50; 647.50 x 129.5000 (Friday's rate) = 83,851.25
    ("A00002", date(2026, 3, 14), D("750.00"), D("0.00"), D("102.50"), D("647.50"),
     D("129.5000"), D("83851.25")),
    # EX-28: Sunday, Friday's rate
    ("A00002", date(2026, 3, 15), D("647.50"), D("0.00"), D("0.00"), D("647.50"),
     D("129.5000"), D("83851.25")),
    # EX-29: 647.50 x 129.8000 = 84,045.50
    ("A00002", date(2026, 3, 16), D("647.50"), D("0.00"), D("0.00"), D("647.50"),
     D("129.8000"), D("84045.50")),
]
A00003_ROWS = [  # EUR
    # EX-30: the reversed deposit is left out; 1,200.00 x 140.2500 = 168,300.00
    ("A00003", date(2026, 3, 12), D("1200.00"), D("0.00"), D("0.00"), D("1200.00"),
     D("140.2500"), D("168300.00")),
    # EX-31: 1,200.00 - 33.33 = 1,166.67; x 140.5000 = 163,917.135, stored 163,917.14
    ("A00003", date(2026, 3, 13), D("1200.00"), D("0.00"), D("33.33"), D("1166.67"),
     D("140.5000"), D("163917.14")),
    # EX-32: Saturday, Friday's rate
    ("A00003", date(2026, 3, 14), D("1166.67"), D("0.00"), D("0.00"), D("1166.67"),
     D("140.5000"), D("163917.14")),
    # EX-33: Sunday, Friday's rate
    ("A00003", date(2026, 3, 15), D("1166.67"), D("0.00"), D("0.00"), D("1166.67"),
     D("140.5000"), D("163917.14")),
    # EX-34: 1,166.67 + 100.00 = 1,266.67; x 140.1000 = 177,460.467, stored 177,460.47
    ("A00003", date(2026, 3, 16), D("1166.67"), D("100.00"), D("0.00"), D("1266.67"),
     D("140.1000"), D("177460.47")),
]
A00004_ROWS = [  # GBP, opened 13 March, so there is no row for 12 March
    # EX-35: first day open; opening balance 0.00
    ("A00004", date(2026, 3, 13), D("0.00"), D("0.00"), D("0.00"), D("0.00"),
     D("164.0000"), D("0.00")),
    # EX-36: Saturday, Friday's rate
    ("A00004", date(2026, 3, 14), D("0.00"), D("0.00"), D("0.00"), D("0.00"),
     D("164.0000"), D("0.00")),
    # EX-37: Sunday, Friday's rate
    ("A00004", date(2026, 3, 15), D("0.00"), D("0.00"), D("0.00"), D("0.00"),
     D("164.0000"), D("0.00")),
    # EX-38: 0.00 + 1,250.00 = 1,250.00; x 164.2500 = 205,312.50
    ("A00004", date(2026, 3, 16), D("0.00"), D("1250.00"), D("0.00"), D("1250.00"),
     D("164.2500"), D("205312.50")),
]
A00005_ROWS = [  # KES, closed 13 March, so there is no row after that day
    # EX-39: no transactions
    ("A00005", date(2026, 3, 12), D("3000.00"), D("0.00"), D("0.00"), D("3000.00"),
     D("1.0000"), D("3000.00")),
    # EX-40: 3,000.00 - 3,000.00 = 0.00
    ("A00005", date(2026, 3, 13), D("3000.00"), D("0.00"), D("3000.00"), D("0.00"),
     D("1.0000"), D("0.00")),
]
# fmt: on


def differences(rows: list[tuple], expected: list[tuple]) -> str:
    """The failure message: which rows are wrong, and which expected rows are missing.

    For example, one wrong closing balance shows up once in each list: the row as loaded under
    "not expected", and the row as it should be under "missing".
    """
    unexpected = [row for row in rows if row not in expected]  # loaded, but not in the list
    missing = [row for row in expected if row not in rows]  # in the list, but not loaded
    return (
        f"{len(rows)} rows loaded, {len(expected)} expected.\n"
        f"Rows not expected: {unexpected}\n"
        f"Expected rows missing: {missing}"
    )


@pytest.mark.integration
def test_verify_a_kes_closing_balance_ending_in_half_a_cent_is_rounded_up(golden_query):
    """Verify a KES closing balance ending in exactly half a cent is rounded up.
    BK-041 | R13 | none"""
    rows = golden_query(
        "SELECT closing_balance_kes FROM daily_balance "
        "WHERE account_id = 'A00003' AND balance_date = DATE '2026-03-13'"
    )

    # EX-31: 1,166.67 x 140.5000 = 163,917.135, stored as 163,917.14.
    expected = [(D("163917.14"),)]

    assert rows == expected, f"A00003 on 13 March (closing_balance_kes): {rows}"


@pytest.mark.integration
def test_verify_all_21_golden_daily_balance_rows_match_the_hand_calculated_values(golden_query):
    """Verify all 21 golden daily balance rows match the hand-calculated values.
    BK-058 | R3 | none"""
    rows = golden_query(f"SELECT {COLUMNS} FROM daily_balance ORDER BY account_id, balance_date")

    # EX-20 to EX-40 in account and date order: 5 + 5 + 5 + 4 + 2 = 21 rows.
    expected = A00001_ROWS + A00002_ROWS + A00003_ROWS + A00004_ROWS + A00005_ROWS

    assert rows == expected, differences(rows, expected)


@pytest.mark.integration
def test_verify_an_account_opened_in_the_period_starts_at_zero_with_no_earlier_rows(golden_query):
    """Verify an account opened during the period starts at 0.00 with no rows before it opened.
    BK-062 | R11 | none"""
    # No date filter: a row for 12 March would appear here and fail the comparison.
    rows = golden_query(
        f"SELECT {COLUMNS} FROM daily_balance WHERE account_id = 'A00004' ORDER BY balance_date"
    )

    assert rows == A00004_ROWS, differences(rows, A00004_ROWS)  # EX-35 to EX-38


@pytest.mark.integration
def test_verify_a_closed_account_has_no_balance_rows_after_it_closes(golden_query):
    """Verify a closed account has no balance rows after it closes.
    BK-063 | R11 | none"""
    # No date filter: a row after 13 March would appear here and fail the comparison.
    rows = golden_query(
        f"SELECT {COLUMNS} FROM daily_balance WHERE account_id = 'A00005' ORDER BY balance_date"
    )

    assert rows == A00005_ROWS, differences(rows, A00005_ROWS)  # EX-39 and EX-40
