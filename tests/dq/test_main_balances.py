"""Main dataset: daily balances (BK-059, BK-060, BK-061, BK-064).

main_query (tests/conftest.py) runs SQL on the warehouse built from the full-size main dataset.
Each test counts what it examined, so an empty table cannot pass. On failure, up to 10
offending rows are printed.
"""

import csv
from datetime import date, timedelta

import pytest

# The 90-day period, both days included: 1 January to 31 March 2026 (31 + 28 + 31 days).
PERIOD_START = date(2026, 1, 1)
PERIOD_END = date(2026, 3, 31)


@pytest.mark.dq
def test_verify_every_closing_balance_equals_opening_plus_credits_minus_debits(main_query):
    """Verify closing balance = opening balance + credits - debits for every account and day.
    BK-059 | R3 | none"""
    # COUNT(*) gives one row with one value; [0][0] takes the number out.
    checked = main_query("SELECT COUNT(*) FROM daily_balance")[0][0]
    # <> means "not equal". All five columns are exact decimals, so no rounding is involved.
    wrong = main_query(
        "SELECT account_id, balance_date, opening_balance, total_credits, total_debits, "
        "closing_balance FROM daily_balance "
        "WHERE closing_balance <> opening_balance + total_credits - total_debits "
        "ORDER BY account_id, balance_date"
    )

    # BR-13: the equation holds on every row, among more than zero rows.
    assert (checked > 0, len(wrong)) == (True, 0), (
        f"{len(wrong)} of {checked} balance rows break the equation, first 10 (account_id, date, "
        f"opening, credits, debits, closing): {wrong[:10]}"
    )


@pytest.mark.dq
def test_verify_each_days_opening_balance_equals_the_previous_closing_balance(main_query):
    """Verify each day's opening balance equals the previous day's closing balance.
    BK-060 | R3 | none"""
    # lag(closing_balance) OVER (PARTITION BY account_id ORDER BY balance_date) gives the
    # closing balance on the same account's previous row, or NULL on its first row. In other
    # words, it tells SQL to grab the closing_balance from the row immediately before the
    # current row. "WITH chain AS (...)" names that result so the query after it can read it
    # like a table.
    chain = (
        "WITH chain AS (SELECT account_id, balance_date, opening_balance, "
        "lag(closing_balance) OVER (PARTITION BY account_id ORDER BY balance_date) "
        "AS previous_closing FROM daily_balance) "
    )
    # How many rows have a previous day to compare with.
    count_sql = chain + "SELECT COUNT(*) FROM chain WHERE previous_closing IS NOT NULL"
    checked = main_query(count_sql)[0][0]  # [0][0]: the single number in the one result row
    broken = main_query(
        chain + "SELECT account_id, balance_date, previous_closing, opening_balance FROM chain "
        "WHERE previous_closing IS NOT NULL AND opening_balance <> previous_closing "
        "ORDER BY account_id, balance_date"
    )

    # BR-13: the chain is unbroken, among more than zero pairs of days.
    assert (checked > 0, len(broken)) == (True, 0), (
        f"{len(broken)} of {checked} days do not open with the previous close, first 10 "
        f"(account_id, date, previous closing, opening): {broken[:10]}"
    )


@pytest.mark.dq
def test_verify_daily_credits_and_debits_equal_that_days_non_reversed_transactions(main_query):
    """Verify daily credits and debits equal the sum of that day's non-reversed transactions.
    BK-061 | R3 | none"""
    # "sums" adds up the transactions for each account and business date, leaving reversed ones
    # out (BR-15). CASE picks the amount when the direction matches and 0 when it does not, so
    # one pass gives both the credit total and the debit total.
    sums = (
        "WITH sums AS (SELECT account_id, business_date, "
        "SUM(CASE WHEN direction = 'credit' THEN amount ELSE 0 END) AS credits, "
        "SUM(CASE WHEN direction = 'debit' THEN amount ELSE 0 END) AS debits "
        "FROM fact_transaction WHERE status <> 'reversed' "
        "GROUP BY account_id, business_date) "
    )
    balance_rows = main_query("SELECT COUNT(*) FROM daily_balance")[0][0]
    # Days that really have transactions, so that the comparison is not only zeros with zeros.
    days_with_transactions = main_query(sums + "SELECT COUNT(*) FROM sums")[0][0]
    # FULL OUTER JOIN keeps rows found on either side: a balance day with no transactions, and
    # a day with transactions but no balance row. COALESCE(x, 0) turns a missing value into 0.
    different = main_query(
        sums + "SELECT COALESCE(d.account_id, s.account_id), "
        "COALESCE(d.balance_date, s.business_date), "
        "d.total_credits, s.credits, d.total_debits, s.debits "
        "FROM daily_balance d FULL OUTER JOIN sums s "
        "ON d.account_id = s.account_id AND d.balance_date = s.business_date "
        "WHERE d.account_id IS NULL "  # transactions on a day with no balance row
        "OR d.total_credits <> COALESCE(s.credits, 0) "
        "OR d.total_debits <> COALESCE(s.debits, 0) "
        "ORDER BY 1, 2"  # by the first two columns: account and date
    )

    # BR-13 and BR-15: no differences, with balance rows and transaction days to compare.
    assert (balance_rows > 0, days_with_transactions > 0, len(different)) == (True, True, 0), (
        f"{len(different)} differences ({balance_rows} balance rows, {days_with_transactions} "
        f"days with transactions), first 10 (account_id, date, total_credits, summed credits, "
        f"total_debits, summed debits): {different[:10]}"
    )


@pytest.mark.dq
def test_verify_every_account_has_a_balance_row_for_every_day_it_is_open(
    main_run, main_query, main_manifest
):
    """Verify every account has a balance row for every day it is open, including days with no
    transactions. BK-064 | R3 | none"""
    # The planted accounts that must be rejected (D3), so they have no balances.
    rejected = {
        entry["record_id"]
        for entry in main_manifest["entries"]
        if entry["file"] == "accounts.csv" and entry["expected_reason"] is not None
    }
    # Expected rows, worked out from the source file alone: {account_id: (rows, different
    # dates, first date, last date)}.
    expected = {}
    with open(main_run.input_dir / "accounts.csv", encoding="utf-8", newline="") as file:
        for account in csv.DictReader(file):  # one dict per account
            if account["account_id"] in rejected:
                continue
            # date.fromisoformat reads "2026-03-10" as a date. An account opened before the
            # period starts counting at its first day; an empty closed_date means still open.
            first = max(date.fromisoformat(account["opened_date"]), PERIOD_START)
            closed = account["closed_date"]
            last = min(date.fromisoformat(closed), PERIOD_END) if closed else PERIOD_END
            # +1 because both ends count: 12 to 13 March is 2 days. The closing day is open.
            days = (last - first) // timedelta(days=1) + 1
            if days > 0:  # an account closed before the period would need no rows
                expected[account["account_id"]] = (days, days, first, last)

    # What the warehouse holds, per account. COUNT(DISTINCT ...) counts different dates, so a
    # repeated day cannot hide a missing one.
    found = {
        account_id: (rows, dates, first, last)
        for account_id, rows, dates, first, last in main_query(
            "SELECT account_id, COUNT(*), COUNT(DISTINCT balance_date), MIN(balance_date), "
            "MAX(balance_date) FROM daily_balance GROUP BY account_id"
        )
    }
    # Every account on either side whose figures differ, as (account_id, expected, found).
    # .get gives None for an account that is missing on that side.
    different = [
        (account_id, expected.get(account_id), found.get(account_id))
        for account_id in sorted(expected.keys() | found.keys())  # | joins the two sets of IDs
        if expected.get(account_id) != found.get(account_id)
    ]

    # BR-13: no account differs, with more than zero accounts examined.
    assert (len(expected) > 0, len(different)) == (True, 0), (
        f"{len(different)} of {len(expected)} accounts differ, first 10 (account_id, expected, "
        f"found; each as rows, dates, first, last): {different[:10]}"
    )
