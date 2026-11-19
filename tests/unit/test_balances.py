"""Unit tests for step 7, daily balances (pipeline/balances.py, BR-13, BR-14, BR-15, F5).

"Setup" where a test docstring has a test case ID means this test has no BK ID: no case in the
workbook (BK-001 to BK-089) matches it. It is a supporting unit test for the pipeline code.
Tests that check a value worked out by hand in docs/04-expected-results.md carry its EX ID.

Most tests use the golden accounts of that document (A00001 to A00005, 12 to 16 March 2026), so
the expected numbers are the ones calculated by hand, not by this code. 12 March is a Thursday,
13 a Friday, 14 a Saturday, 15 a Sunday and 16 a Monday.
"""

from datetime import date
from decimal import Decimal
from itertools import pairwise

import pytest

from pipeline.balances import calculate_daily_balances
from pipeline.config import FAULT_IDS, Config
from pipeline.result import MISSING_FX_RATE, RunError


def config(**faults_on: bool) -> Config:
    """A config with every fault off, except the ones given (for example F5=True).

    config(**faults_on) builds a Config object with every fault id in FAULT_IDS set to False.
    If you pass F5=True, only that one fault is switched on. In most tests nothing is passed,
    so the pipeline runs with no faults on. A test builds its own Config this way instead of
    reading pipeline_config.yaml, so it never depends on what is in that file.
    """
    faults = {fault_id: False for fault_id in FAULT_IDS}
    # {**faults, **faults_on}: start from all-off, then let the given switches override it.
    return Config(rejection_threshold=Decimal("0.05"), faults={**faults, **faults_on})


def day(number: int) -> date:
    """A day in March 2026, so day(14) is the Saturday 14 March."""
    return date(2026, 3, number)


# ----------------------------------------------------------------------------------------
# The golden data (docs/04-expected-results.md)
# ----------------------------------------------------------------------------------------


def account(account_id, currency, opening, opened=date(2025, 6, 1), closed=None) -> dict:
    """An accepted account row: dates are dates, opening_balance is still text as in the file."""
    return {
        "account_id": account_id,
        "currency": currency,
        "opening_balance": opening,
        "opened_date": opened,
        "closed_date": closed,
    }


def transaction(txn_id, account_id, direction, amount, business_day, currency, status="posted"):
    """A transaction as it is after step 5: amount is a Decimal and business_date is set."""
    return {
        "transaction_id": txn_id,
        "account_id": account_id,
        "direction": direction,
        "amount": Decimal(amount),
        "business_date": business_day,
        "currency": currency,
        "status": status,
    }


def fx_row(rate_day: date, currency: str, rate: str) -> dict:
    """One row of fx_rates.csv as read.py gives it: all text."""
    return {"rate_date": rate_day.isoformat(), "currency": currency, "rate_to_kes": rate}


# Rates for the weekdays 12, 13 and 16 March. There are none for the weekend (E4). The
# 12 March GBP rate is not in the document, so any value will do: no account uses it.
GOLDEN_RATES = [
    fx_row(day(12), "USD", "129.4000"),
    fx_row(day(12), "EUR", "140.2500"),
    fx_row(day(12), "GBP", "163.9000"),
    fx_row(day(13), "USD", "129.5000"),
    fx_row(day(13), "EUR", "140.5000"),
    fx_row(day(13), "GBP", "164.0000"),
    fx_row(day(16), "USD", "129.8000"),
    fx_row(day(16), "EUR", "140.1000"),
    fx_row(day(16), "GBP", "164.2500"),
]

GOLDEN_ACCOUNTS = [
    account("A00001", "KES", "10000.00"),
    account("A00002", "USD", "500.00"),
    account("A00003", "EUR", "1200.00"),
    account("A00004", "GBP", "0.00", opened=day(13)),
    account("A00005", "KES", "3000.00", closed=day(13)),
]

GOLDEN_TRANSACTIONS = [
    transaction("T0000001", "A00001", "credit", "5000.00", day(12), "KES"),
    transaction("T0000002", "A00001", "debit", "2000.00", day(13), "KES"),
    transaction("T0000009", "A00001", "credit", "3000.00", day(13), "KES"),
    transaction("T0000011", "A00001", "credit", "12.35", day(15), "KES"),
    transaction("T0000003", "A00002", "credit", "250.00", day(12), "USD"),
    transaction("T0000004", "A00002", "debit", "2.50", day(14), "USD"),
    transaction("T0000012", "A00002", "debit", "100.00", day(14), "USD"),
    # T0000005 was posted in error and reversed; T0000006 is its replacement, three days later.
    transaction("T0000005", "A00003", "credit", "1000.00", day(12), "EUR", status="reversed"),
    transaction("T0000007", "A00003", "debit", "33.33", day(13), "EUR"),
    transaction("T0000006", "A00003", "credit", "100.00", day(16), "EUR"),
    transaction("T0000010", "A00004", "credit", "1250.00", day(16), "GBP"),
    transaction("T0000008", "A00005", "debit", "3000.00", day(13), "KES"),
]


def golden_rows(cfg: Config | None = None) -> list[dict]:
    """Run step 7 on the golden data."""
    return calculate_daily_balances(
        GOLDEN_ACCOUNTS, GOLDEN_TRANSACTIONS, GOLDEN_RATES, cfg or config()
    )


def row_for(rows: list[dict], account_id: str, balance_day: date) -> dict:
    """The one daily_balance row of an account on a day; fails clearly if there is none."""
    found = [r for r in rows if r["account_id"] == account_id and r["balance_date"] == balance_day]
    assert len(found) == 1, f"{account_id} on {balance_day}: {len(found)} rows, expected 1"
    return found[0]


# ----------------------------------------------------------------------------------------
# Opening, credits, debits, closing (BR-13)
# ----------------------------------------------------------------------------------------


@pytest.mark.unit
def test_verify_the_first_day_opens_with_the_balance_from_the_source_file():
    """Verify the first row of an account opens with its opening_balance from accounts.csv.
    EX-20 | R3"""
    row = row_for(  # the one result row we want to look at
        golden_rows(),  # runs the real step 7 code on the handmade data at the top of this file
        "A00001",  # the account: Amina's KES account
        day(12),  # the date: 12 March 2026, the first day of the period
    )

    expected = Decimal("10000.00")  # typed in by hand from EX-20, not worked out by the code

    # assert fails the test if the comparison is false. The text after the comma is only shown
    # when it fails: pytest prints the whole row so you can see what went wrong.
    assert row["opening_balance"] == expected, f"row: {row}"


@pytest.mark.unit
def test_verify_closing_balance_is_opening_plus_credits_minus_debits():
    """Verify A00001 on 13 March closes at 15,000.00 + 3,000.00 - 2,000.00 = 16,000.00.
    EX-21 | R3"""
    row = row_for(golden_rows(), "A00001", day(13))

    assert row["closing_balance"] == Decimal("16000.00"), f"row: {row}"


@pytest.mark.unit
def test_verify_total_credits_is_the_sum_of_the_days_credits():
    """Verify A00001 on 13 March has total_credits 3,000.00 (T0000009). EX-21 | R3"""
    row = row_for(golden_rows(), "A00001", day(13))

    assert row["total_credits"] == Decimal("3000.00"), f"row: {row}"


@pytest.mark.unit
def test_verify_total_debits_adds_up_every_debit_of_the_day():
    """Verify A00002 on 14 March has total_debits 102.50 (T0000004 2.50 + T0000012 100.00).
    EX-27 | R3"""
    row = row_for(golden_rows(), "A00002", day(14))

    assert row["total_debits"] == Decimal("102.50"), f"row: {row}"


@pytest.mark.unit
def test_verify_a_day_with_no_transactions_closes_at_its_opening_balance():
    """Verify A00001 on 14 March, a day with no transactions, closes at 16,000.00. EX-22 | R3"""
    row = row_for(golden_rows(), "A00001", day(14))

    assert row["closing_balance"] == Decimal("16000.00"), f"row: {row}"


@pytest.mark.unit
def test_verify_a_day_with_no_transactions_has_zero_credits_and_debits():
    """Verify a day with no transactions has total_credits and total_debits of 0.00.
    EX-22 | R3"""
    row = row_for(golden_rows(), "A00001", day(14))

    assert (row["total_credits"], row["total_debits"]) == (Decimal("0.00"), Decimal("0.00"))


@pytest.mark.unit
def test_verify_a_credit_with_cents_is_added_exactly():
    """Verify A00001 on 15 March closes at 16,012.35 after a 12.35 credit. EX-23 | R3 | R13"""
    row = row_for(golden_rows(), "A00001", day(15))

    assert row["closing_balance"] == Decimal("16012.35"), f"row: {row}"


@pytest.mark.unit
def test_verify_every_days_opening_balance_is_the_previous_days_closing_balance():
    """Verify for every account, each day opens with the closing balance of the day before.
    Setup | R3"""
    rows = golden_rows()

    broken = [
        (later["account_id"], later["balance_date"])
        for earlier, later in pairwise(rows)
        if earlier["account_id"] == later["account_id"]
        and later["opening_balance"] != earlier["closing_balance"]
    ]
    assert broken == [], f"days that do not open with the previous close: {broken}"


@pytest.mark.unit
def test_verify_the_balance_amounts_have_two_decimal_places():
    """Verify opening, credits, debits and closing are shown with 2 decimal places.
    Setup | R13"""
    row = row_for(golden_rows(), "A00001", day(14))

    shown = [str(row[k]) for k in ("opening_balance", "total_credits", "total_debits")]
    assert shown == ["16000.00", "0.00", "0.00"], f"row: {row}"


@pytest.mark.unit
def test_verify_the_row_has_the_columns_of_the_data_dictionary():
    """Verify a daily_balance row has exactly the columns the data dictionary lists.
    Setup | R3"""
    row = row_for(golden_rows(), "A00001", day(12))

    assert list(row) == [
        "account_id",
        "balance_date",
        "opening_balance",
        "total_credits",
        "total_debits",
        "closing_balance",
        "currency",
        "fx_rate",
        "closing_balance_kes",
    ]


# ----------------------------------------------------------------------------------------
# Reversals and corrections (BR-15)
# ----------------------------------------------------------------------------------------


@pytest.mark.unit
def test_verify_a_reversed_transaction_does_not_count_towards_the_balance():
    """Verify A00003 on 12 March has total_credits 0.00, as the 1,000.00 deposit T0000005 is
    reversed. EX-30 | R5"""
    row = row_for(golden_rows(), "A00003", day(12))

    assert row["total_credits"] == Decimal("0.00"), f"row: {row}"


@pytest.mark.unit
def test_verify_the_balance_stays_without_the_reversed_amount_until_the_correction():
    """Verify A00003 on 15 March, before the correction posts, still closes at 1,166.67.
    EX-33 | R5"""
    row = row_for(golden_rows(), "A00003", day(15))

    assert row["closing_balance"] == Decimal("1166.67"), f"row: {row}"


@pytest.mark.unit
def test_verify_a_correction_counts_on_its_own_business_date():
    """Verify A00003 on 16 March closes at 1,166.67 + 100.00 = 1,266.67, the day the correction
    T0000006 posts. EX-34 | R5"""
    row = row_for(golden_rows(), "A00003", day(16))

    assert row["closing_balance"] == Decimal("1266.67"), f"row: {row}"


# ----------------------------------------------------------------------------------------
# KES balance and rates (BR-12, BR-14)
# ----------------------------------------------------------------------------------------


@pytest.mark.unit
def test_verify_a_kes_account_has_rate_1_and_a_kes_balance_equal_to_its_balance():
    """Verify a KES account has fx_rate 1.0000 and closing_balance_kes equal to its closing
    balance. EX-20 | R4"""
    row = row_for(golden_rows(), "A00001", day(12))

    assert (row["fx_rate"], row["closing_balance_kes"]) == (Decimal("1.0000"), Decimal("15000.00"))


@pytest.mark.unit
def test_verify_a_usd_balance_is_converted_with_that_days_rate():
    """Verify A00002 on 12 March: 750.00 x 129.4000 = 97,050.00 KES. EX-25 | R4"""
    row = row_for(golden_rows(), "A00002", day(12))

    assert row["closing_balance_kes"] == Decimal("97050.00"), f"row: {row}"


@pytest.mark.unit
def test_verify_a_saturday_balance_uses_fridays_rate():
    """Verify A00002 on Saturday 14 March uses Friday's rate 129.5000, so 647.50 becomes
    83,851.25 KES. EX-27 | R4"""
    row = row_for(golden_rows(), "A00002", day(14))

    assert (row["fx_rate"], row["closing_balance_kes"]) == (
        Decimal("129.5000"),
        Decimal("83851.25"),
    )


@pytest.mark.unit
def test_verify_a_sunday_balance_uses_fridays_rate():
    """Verify A00002 on Sunday 15 March uses Friday's rate 129.5000. EX-28 | R4"""
    row = row_for(golden_rows(), "A00002", day(15))

    assert row["fx_rate"] == Decimal("129.5000"), f"row: {row}"


@pytest.mark.unit
def test_verify_a_monday_balance_uses_mondays_own_rate():
    """Verify A00002 on Monday 16 March uses 129.8000, so 647.50 becomes 84,045.50 KES.
    EX-29 | R4"""
    row = row_for(golden_rows(), "A00002", day(16))

    assert row["closing_balance_kes"] == Decimal("84045.50"), f"row: {row}"


@pytest.mark.unit
def test_verify_a_kes_balance_that_ends_in_half_a_cent_rounds_up():
    """Verify A00003 on 13 March: 1,166.67 x 140.5000 = 163,917.135 rounds up to 163,917.14.
    EX-31 | R13"""
    row = row_for(golden_rows(), "A00003", day(13))

    assert row["closing_balance_kes"] == Decimal("163917.14"), f"row: {row}"


@pytest.mark.unit
def test_verify_the_row_shows_the_currency_of_the_account():
    """Verify the currency column is the account's currency, here EUR for A00003.
    EX-30 | R4"""
    row = row_for(golden_rows(), "A00003", day(12))

    assert row["currency"] == "EUR", f"row: {row}"


# ----------------------------------------------------------------------------------------
# Which days get a row
# ----------------------------------------------------------------------------------------


@pytest.mark.unit
def test_verify_an_account_open_for_the_whole_period_has_a_row_for_every_day():
    """Verify A00001 has 5 rows, one for each day from 12 to 16 March. EX-20 | R3"""
    rows = [r for r in golden_rows() if r["account_id"] == "A00001"]

    assert [r["balance_date"] for r in rows] == [day(n) for n in (12, 13, 14, 15, 16)]


@pytest.mark.unit
def test_verify_an_account_opened_during_the_period_starts_on_its_opened_date():
    """Verify A00004, opened 13 March, has 4 rows and none for 12 March. EX-35 | R3"""
    rows = [r for r in golden_rows() if r["account_id"] == "A00004"]

    assert [r["balance_date"] for r in rows] == [day(n) for n in (13, 14, 15, 16)]


@pytest.mark.unit
def test_verify_an_account_opened_during_the_period_opens_with_zero():
    """Verify A00004 opens with 0.00 on its first day. EX-35 | R3"""
    row = row_for(golden_rows(), "A00004", day(13))

    assert row["opening_balance"] == Decimal("0.00"), f"row: {row}"


@pytest.mark.unit
def test_verify_the_closing_date_itself_gets_a_row():
    """Verify A00005, closed 13 March, has a row on 13 March with the closing 0.00. EX-40 | R3"""
    row = row_for(golden_rows(), "A00005", day(13))

    assert row["closing_balance"] == Decimal("0.00"), f"row: {row}"


@pytest.mark.unit
def test_verify_a_closed_account_has_no_rows_after_its_closing_date():
    """Verify A00005 has no row after 13 March. EX-40 | R3"""
    rows = [r for r in golden_rows() if r["account_id"] == "A00005"]

    assert [r["balance_date"] for r in rows] == [day(12), day(13)]


@pytest.mark.unit
def test_verify_the_golden_data_gives_21_rows_in_total():
    """Verify the five golden accounts give 5 + 5 + 5 + 4 + 2 = 21 daily_balance rows, one for
    each of EX-20 to EX-40. (EX-03 and the row count line say 20, which does not add up.)
    Setup | R3"""
    assert len(golden_rows()) == 21


@pytest.mark.unit
def test_verify_an_account_opened_before_the_first_rate_starts_on_the_first_rate_date():
    """Verify an account opened long before the file starts gets its first row on the first
    date in fx_rates.csv. Setup | R3"""
    old = account("A00009", "KES", "100.00", opened=date(2020, 1, 1))

    rows = calculate_daily_balances([old], [], GOLDEN_RATES, config())

    assert rows[0]["balance_date"] == day(12), f"first row: {rows[0]}"


@pytest.mark.unit
def test_verify_an_open_account_ends_on_the_last_rate_date():
    """Verify an account that is still open gets its last row on the last date in
    fx_rates.csv. Setup | R3"""
    open_account = account("A00009", "KES", "100.00")

    rows = calculate_daily_balances([open_account], [], GOLDEN_RATES, config())

    assert rows[-1]["balance_date"] == day(16), f"last row: {rows[-1]}"


@pytest.mark.unit
def test_verify_an_account_opened_after_the_last_rate_date_has_no_rows():
    """Verify an account opened after the last date in fx_rates.csv has no rows.
    Setup | R3"""
    late = account("A00009", "KES", "0.00", opened=day(17))

    rows = calculate_daily_balances([late], [], GOLDEN_RATES, config())

    assert rows == [], f"rows: {rows}"


@pytest.mark.unit
def test_verify_an_account_closed_before_the_first_rate_date_has_no_rows():
    """Verify an account closed before the first date in fx_rates.csv has no rows.
    Setup | R3"""
    gone = account("A00009", "KES", "0.00", closed=day(10))

    rows = calculate_daily_balances([gone], [], GOLDEN_RATES, config())

    assert rows == [], f"rows: {rows}"


# ----------------------------------------------------------------------------------------
# Missing rates
# ----------------------------------------------------------------------------------------


@pytest.mark.unit
def test_verify_a_weekend_balance_with_no_friday_rate_stops_the_run_naming_that_friday():
    """Verify a USD balance on Saturday 14 March stops the run when the file starts on that
    Saturday, so Friday 13 March has no rate. Setup | R4"""
    rates = [fx_row(day(14), c, "100.0000") for c in ("USD", "EUR", "GBP")]
    usd = account("A00009", "USD", "10.00")

    with pytest.raises(RunError) as stopped:
        calculate_daily_balances([usd], [], rates, config())

    assert (
        str(stopped.value) == "missing_fx_rate: fx_rates.csv: no USD rate for 2026-03-13 (a Friday)"
    )


@pytest.mark.unit
def test_verify_the_run_stops_with_the_code_missing_fx_rate():
    """Verify the balance step stops with the code missing_fx_rate. Setup | R4"""
    rates = [fx_row(day(14), c, "100.0000") for c in ("USD", "EUR", "GBP")]
    usd = account("A00009", "USD", "10.00")

    with pytest.raises(RunError) as stopped:
        calculate_daily_balances([usd], [], rates, config())

    assert stopped.value.code == MISSING_FX_RATE, f"code: {stopped.value.code}"


@pytest.mark.unit
def test_verify_a_kes_account_never_needs_a_rate():
    """Verify a KES account is built even when the Friday rate before the file is missing.
    Setup | R4"""
    rates = [fx_row(day(14), c, "100.0000") for c in ("USD", "EUR", "GBP")]
    kes = account("A00009", "KES", "10.00")

    rows = calculate_daily_balances([kes], [], rates, config())

    assert len(rows) > 0, "no rows were built for the KES account"


# ----------------------------------------------------------------------------------------
# Input is not changed
# ----------------------------------------------------------------------------------------


@pytest.mark.unit
def test_verify_the_step_does_not_change_the_accounts_it_is_given():
    """Verify the input account still has its opening balance as text after the step.
    Setup | R3"""
    accounts = [account("A00001", "KES", "10000.00")]

    calculate_daily_balances(accounts, GOLDEN_TRANSACTIONS, GOLDEN_RATES, config())

    assert accounts[0]["opening_balance"] == "10000.00", f"account changed: {accounts[0]}"


# ----------------------------------------------------------------------------------------
# Fault F5
# ----------------------------------------------------------------------------------------


@pytest.mark.unit
def test_verify_with_f5_on_a_reversed_transaction_counts_towards_the_balance():
    """Verify with fault F5 on, A00003 on 12 March has total_credits 1,000.00, counting the
    reversed T0000005. Setup | R5 | F5"""
    row = row_for(golden_rows(config(F5=True)), "A00003", day(12))

    assert row["total_credits"] == Decimal("1000.00"), f"row: {row}"


@pytest.mark.unit
def test_verify_with_f5_on_the_wrong_amount_carries_into_later_days():
    """Verify with fault F5 on, A00003 on 15 March closes at 2,166.67 instead of 1,166.67.
    Setup | R5 | F5"""
    row = row_for(golden_rows(config(F5=True)), "A00003", day(15))

    assert row["closing_balance"] == Decimal("2166.67"), f"row: {row}"


@pytest.mark.unit
def test_verify_with_f5_on_an_account_without_reversals_is_unchanged():
    """Verify with fault F5 on, A00001, which has no reversed transaction, closes at the same
    value as without the fault. Setup | R5 | F5"""
    row = row_for(golden_rows(config(F5=True)), "A00001", day(16))

    assert row["closing_balance"] == Decimal("16012.35"), f"row: {row}"
