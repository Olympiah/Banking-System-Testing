"""Unit tests for step 8, reconciliation (pipeline/reconcile.py, BR-19, BR-20, BR-16).

"Setup" where a test docstring has a test case ID means this test has no BK ID: no case in the
workbook (BK-001 to BK-089) matches it. It is a supporting unit test for the pipeline code.
Tests that check a value worked out by hand in docs/04-expected-results.md carry its EX ID.

Most tests use the golden data of that document (4 customer rows, 5 accounts, 12 transactions),
so the expected numbers are the ones calculated by hand, not by this code.
"""

import json
from datetime import date
from decimal import Decimal

import pytest

from pipeline.reconcile import reconcile

FRIDAY = date(2026, 3, 13)  # the business date of the golden transfer pair


def txn(txn_id, account, txn_type, direction, amount, currency, counterparty=None, day=FRIDAY):
    """One transaction row. The same shape is used for a source row and a loaded row."""
    return {
        "transaction_id": txn_id,
        "account_id": account,
        "txn_type": txn_type,
        "direction": direction,
        "amount": Decimal(amount),  # exact decimal, never a float
        "currency": currency,
        "counterparty_account_id": counterparty,
        "business_date": day,
    }


def golden_transactions() -> list[dict]:
    """The 12 transactions of docs/04-expected-results.md. A new list on every call."""
    return [
        txn("T0000001", "A00001", "deposit", "credit", "5000.00", "KES"),
        txn("T0000002", "A00001", "withdrawal", "debit", "2000.00", "KES"),
        txn("T0000003", "A00002", "deposit", "credit", "250.00", "USD"),
        txn("T0000004", "A00002", "fee", "debit", "2.50", "USD"),
        txn("T0000005", "A00003", "deposit", "credit", "1000.00", "EUR"),  # later reversed
        txn("T0000006", "A00003", "correction", "credit", "100.00", "EUR"),
        txn("T0000007", "A00003", "withdrawal", "debit", "33.33", "EUR"),
        txn("T0000008", "A00005", "transfer", "debit", "3000.00", "KES", counterparty="A00001"),
        txn("T0000009", "A00001", "transfer", "credit", "3000.00", "KES", counterparty="A00005"),
        txn("T0000010", "A00004", "deposit", "credit", "1250.00", "GBP"),
        txn("T0000011", "A00001", "interest", "credit", "12.35", "KES"),
        txn("T0000012", "A00002", "withdrawal", "debit", "100.00", "USD"),
    ]


def run(source=None, loaded=None, rejected=None, customers=4, accounts=5) -> list[dict]:
    """Run step 8. Source and loaded are separate lists, so a test can make them disagree.

    By default everything is loaded and nothing is rejected: the golden data of the document.
    """
    source = golden_transactions() if source is None else source
    loaded = golden_transactions() if loaded is None else loaded
    return reconcile(
        source_customers=[{} for _ in range(customers)],
        source_accounts=[{} for _ in range(accounts)],
        source_transactions=source,
        loaded_customers=[{} for _ in range(customers)],
        loaded_accounts=[{} for _ in range(accounts)],
        loaded_transactions=loaded,
        rejected=rejected or [],
    )


def check(rows: list[dict], name: str) -> dict:
    """The one recon_report row with this check_name; fails clearly if there is not exactly one."""
    found = [row for row in rows if row["check_name"] == name]
    assert len(found) == 1, f"{name}: {len(found)} rows, expected 1"
    return found[0]


def numbers(row: dict) -> tuple:
    """(source, warehouse, rejected, difference, passed), the part of a row the tests compare."""
    return (
        row["source_value"],
        row["warehouse_value"],
        row["rejected_value"],
        row["difference"],
        row["passed"],
    )


def rejection(source_file: str, row: dict, reason="invalid_amount") -> dict:
    """A quarantine record, as steps 2 and 3 write it: the original row is JSON text."""
    return {
        "source_file": source_file,
        "record_id": row.get("transaction_id"),
        "raw_record": json.dumps(row, default=str),  # default=str writes a Decimal as text
        "reason": reason,
    }


# ----------------------------------------------------------------------------------------
# The eight checks on the golden data (EX-41 to EX-48)
# ----------------------------------------------------------------------------------------


@pytest.mark.unit
def test_verify_the_report_has_the_eight_checks_in_order():
    """Verify recon_report has exactly eight checks, in the order of EX-41 to EX-48.
    Setup | R1"""
    names = [row["check_name"] for row in run()]

    assert names == [
        "customer_count",
        "account_count",
        "transaction_count",
        "total_amount_KES",
        "total_amount_USD",
        "total_amount_EUR",
        "total_amount_GBP",
        "transfer_pairs",
    ]


@pytest.mark.unit
def test_verify_customer_count_reconciles():
    """Verify customer_count is 4 in the source, 4 loaded, 0 rejected and passes. EX-41 | R1"""
    row = check(run(), "customer_count")

    assert numbers(row) == (Decimal(4), Decimal(4), Decimal(0), Decimal(0), True)


@pytest.mark.unit
def test_verify_account_count_reconciles():
    """Verify account_count is 5 in the source, 5 loaded, 0 rejected and passes. EX-42 | R1"""
    row = check(run(), "account_count")

    assert numbers(row) == (Decimal(5), Decimal(5), Decimal(0), Decimal(0), True)


@pytest.mark.unit
def test_verify_transaction_count_reconciles():
    """Verify transaction_count is 12 in the source, 12 loaded, 0 rejected and passes.
    EX-43 | R1"""
    row = check(run(), "transaction_count")

    assert numbers(row) == (Decimal(12), Decimal(12), Decimal(0), Decimal(0), True)


@pytest.mark.unit
def test_verify_total_amount_kes_reconciles():
    """Verify total_amount_KES is 13,012.35 in the source and loaded, and passes. EX-44 | R2"""
    row = check(run(), "total_amount_KES")

    expected = (Decimal("13012.35"), Decimal("13012.35"), Decimal(0), Decimal(0), True)
    assert numbers(row) == expected


@pytest.mark.unit
def test_verify_total_amount_usd_reconciles():
    """Verify total_amount_USD is 352.50 in the source and loaded, and passes. EX-45 | R2"""
    row = check(run(), "total_amount_USD")

    assert numbers(row) == (Decimal("352.50"), Decimal("352.50"), Decimal(0), Decimal(0), True)


@pytest.mark.unit
def test_verify_total_amount_eur_reconciles():
    """Verify total_amount_EUR is 1,133.33 in the source and loaded, and passes. EX-46 | R2"""
    row = check(run(), "total_amount_EUR")

    expected = (Decimal("1133.33"), Decimal("1133.33"), Decimal(0), Decimal(0), True)
    assert numbers(row) == expected


@pytest.mark.unit
def test_verify_total_amount_gbp_reconciles():
    """Verify total_amount_GBP is 1,250.00 in the source and loaded, and passes. EX-47 | R2"""
    row = check(run(), "total_amount_GBP")

    expected = (Decimal("1250.00"), Decimal("1250.00"), Decimal(0), Decimal(0), True)
    assert numbers(row) == expected


@pytest.mark.unit
def test_verify_transfer_pairs_reconciles():
    """Verify transfer_pairs is 1 in the source, 1 matched, 0 rejected and passes. EX-48 | R14"""
    row = check(run(), "transfer_pairs")

    assert numbers(row) == (Decimal(1), Decimal(1), Decimal(0), Decimal(0), True)


@pytest.mark.unit
def test_verify_report_values_have_two_decimal_places():
    """Verify the values are Decimals with 2 places, as the recon_report columns are.
    Setup | R1"""
    row = check(run(), "customer_count")

    assert str(row["source_value"]) == "4.00", f"row: {row}"


# ----------------------------------------------------------------------------------------
# The checks can fail
# ----------------------------------------------------------------------------------------


@pytest.mark.unit
def test_verify_a_row_lost_between_source_and_warehouse_fails_transaction_count():
    """Verify a transaction in the source that is neither loaded nor rejected gives a
    difference of 1 and fails transaction_count. Setup | R1"""
    loaded = golden_transactions()[:-1]  # the last row went missing

    row = check(run(loaded=loaded), "transaction_count")

    assert numbers(row) == (Decimal(12), Decimal(11), Decimal(0), Decimal(1), False)


@pytest.mark.unit
def test_verify_a_row_loaded_twice_fails_transaction_count():
    """Verify a transaction loaded twice gives a difference of -1 and fails transaction_count.
    Setup | R2"""
    loaded = golden_transactions()
    loaded.append(dict(loaded[0]))  # the first transaction appears again

    row = check(run(loaded=loaded), "transaction_count")

    assert numbers(row) == (Decimal(12), Decimal(13), Decimal(0), Decimal(-1), False)


@pytest.mark.unit
def test_verify_a_rejected_row_is_counted_on_the_rejected_side():
    """Verify a rejected transaction is counted in rejected_value, so the check still passes.
    Setup | R1"""
    source = golden_transactions()
    bad = txn("T0000099", "A00001", "deposit", "credit", "5.00", "KES")
    source.append(bad)  # arrived in the file
    rejected = [rejection("transactions.json", bad)]  # and was quarantined

    row = check(run(source=source, rejected=rejected), "transaction_count")

    assert numbers(row) == (Decimal(13), Decimal(12), Decimal(1), Decimal(0), True)


@pytest.mark.unit
def test_verify_a_changed_loaded_amount_fails_the_total():
    """Verify a loaded amount that differs from the source by 0.01 fails the total for its
    currency with a difference of 0.01. Setup | R2"""
    loaded = golden_transactions()
    loaded[2]["amount"] = Decimal("250.01")  # T0000003 was 250.00 in the source

    row = check(run(loaded=loaded), "total_amount_USD")

    assert row["difference"] == Decimal("-0.01") and row["passed"] is False, f"row: {row}"


@pytest.mark.unit
def test_verify_a_rejected_transactions_amount_is_counted_in_the_rejected_total():
    """Verify the amount of a rejected USD transaction is read from its raw_record and counted in
    rejected_value, so the total still passes. Setup | R2"""
    source = golden_transactions()
    bad = txn("T0000099", "A00002", "deposit", "credit", "40.25", "USD")
    source.append(bad)
    rejected = [rejection("transactions.json", bad)]

    row = check(run(source=source, rejected=rejected), "total_amount_USD")

    expected = (Decimal("392.75"), Decimal("352.50"), Decimal("40.25"), Decimal(0), True)
    assert numbers(row) == expected


@pytest.mark.unit
def test_verify_a_rejected_amount_written_with_a_thousands_separator_is_read_exactly():
    """Verify a rejected row whose amount is the text "1,250.00" counts as 1,250.00 in the
    rejected total. Setup | R2 | D10"""
    source = golden_transactions()
    bad = {**txn("T0000099", "A00002", "deposit", "credit", "0", "USD"), "amount": "1,250.00"}
    source.append(bad)
    rejected = [rejection("transactions.json", bad)]

    row = check(run(source=source, rejected=rejected), "total_amount_USD")

    assert row["rejected_value"] == Decimal("1250.00"), f"row: {row}"


@pytest.mark.unit
def test_verify_a_row_with_an_unknown_currency_is_counted_but_in_no_total():
    """Verify a rejected row with currency "XXX" is in transaction_count and in no currency
    total. Setup | R2"""
    source = golden_transactions()
    bad = txn("T0000099", "A00001", "deposit", "credit", "77.00", "XXX")
    source.append(bad)
    rejected = [rejection("transactions.json", bad, reason="unknown_currency")]
    rows = run(source=source, rejected=rejected)

    totals = [
        check(rows, f"total_amount_{code}")["source_value"] for code in ("KES", "USD", "EUR", "GBP")
    ]

    assert totals == [
        Decimal("13012.35"),
        Decimal("352.50"),
        Decimal("1133.33"),
        Decimal("1250.00"),
    ]


@pytest.mark.unit
def test_verify_a_row_with_an_unknown_currency_is_counted_in_transaction_count():
    """Verify the same row is counted in transaction_count, which still passes. Setup | R1"""
    source = golden_transactions()
    bad = txn("T0000099", "A00001", "deposit", "credit", "77.00", "XXX")
    source.append(bad)
    rejected = [rejection("transactions.json", bad, reason="unknown_currency")]

    row = check(run(source=source, rejected=rejected), "transaction_count")

    assert numbers(row) == (Decimal(13), Decimal(12), Decimal(1), Decimal(0), True)


@pytest.mark.unit
def test_verify_a_rejected_row_with_an_unreadable_amount_adds_nothing_to_any_total():
    """Verify a rejected row with the amount "abc" changes no total and every total passes.
    Setup | R2"""
    source = golden_transactions()
    bad = {**txn("T0000099", "A00002", "deposit", "credit", "0", "USD"), "amount": "abc"}
    source.append(bad)
    rejected = [rejection("transactions.json", bad)]

    row = check(run(source=source, rejected=rejected), "total_amount_USD")

    assert numbers(row) == (Decimal("352.50"), Decimal("352.50"), Decimal(0), Decimal(0), True)


@pytest.mark.unit
def test_verify_a_rejected_customer_is_counted_in_customer_count():
    """Verify a rejected customers.csv row is counted in the rejected side of customer_count.
    Setup | R1"""
    rejected = [rejection("customers.csv", {"customer_id": "C00009"}, reason="invalid_date")]

    row = check(run(rejected=rejected), "customer_count")

    assert row["rejected_value"] == Decimal(1), f"row: {row}"


@pytest.mark.unit
def test_verify_a_rejected_customer_is_not_counted_in_account_count():
    """Verify a rejected customers.csv row is not counted in account_count. Setup | R1"""
    rejected = [rejection("customers.csv", {"customer_id": "C00009"}, reason="invalid_date")]

    row = check(run(rejected=rejected), "account_count")

    assert row["rejected_value"] == Decimal(0), f"row: {row}"


# ----------------------------------------------------------------------------------------
# Transfer pairs (BR-16)
# ----------------------------------------------------------------------------------------


def run_transfers(loaded: list[dict], source=None, rejected=None) -> dict:
    """The transfer_pairs row for these loaded transactions. The source defaults to them too."""
    source = [dict(row) for row in loaded] if source is None else source
    return check(run(source=source, loaded=loaded, rejected=rejected), "transfer_pairs")


@pytest.mark.unit
def test_verify_a_transfer_debit_with_no_credit_fails_transfer_pairs():
    """Verify a loaded transfer debit with no matching credit gives a difference of 1 and
    fails transfer_pairs. Setup | R14 | D12"""
    loaded = [txn("T1", "A00005", "transfer", "debit", "3000.00", "KES", counterparty="A00001")]

    row = run_transfers(loaded)

    assert numbers(row) == (Decimal(1), Decimal(0), Decimal(0), Decimal(1), False)


@pytest.mark.unit
def test_verify_a_credit_with_a_different_amount_does_not_match():
    """Verify a credit with a different amount does not match the debit. Setup | R14"""
    loaded = [
        txn("T1", "A00005", "transfer", "debit", "3000.00", "KES", counterparty="A00001"),
        txn("T2", "A00001", "transfer", "credit", "2999.99", "KES", counterparty="A00005"),
    ]

    assert run_transfers(loaded)["warehouse_value"] == Decimal(0)


@pytest.mark.unit
def test_verify_a_credit_with_a_different_currency_does_not_match():
    """Verify a credit in a different currency does not match the debit. Setup | R14"""
    loaded = [
        txn("T1", "A00005", "transfer", "debit", "3000.00", "KES", counterparty="A00001"),
        txn("T2", "A00001", "transfer", "credit", "3000.00", "USD", counterparty="A00005"),
    ]

    assert run_transfers(loaded)["warehouse_value"] == Decimal(0)


@pytest.mark.unit
def test_verify_a_credit_on_a_different_business_date_does_not_match():
    """Verify a credit one day later does not match the debit. Setup | R14"""
    loaded = [
        txn("T1", "A00005", "transfer", "debit", "3000.00", "KES", counterparty="A00001"),
        txn(
            "T2",
            "A00001",
            "transfer",
            "credit",
            "3000.00",
            "KES",
            counterparty="A00005",
            day=date(2026, 3, 14),
        ),
    ]

    assert run_transfers(loaded)["warehouse_value"] == Decimal(0)


@pytest.mark.unit
def test_verify_a_credit_on_a_different_account_does_not_match():
    """Verify a credit on an account other than the counterparty does not match the debit.
    Setup | R14"""
    loaded = [
        txn("T1", "A00005", "transfer", "debit", "3000.00", "KES", counterparty="A00001"),
        txn("T2", "A00002", "transfer", "credit", "3000.00", "KES", counterparty="A00005"),
    ]

    assert run_transfers(loaded)["warehouse_value"] == Decimal(0)


@pytest.mark.unit
def test_verify_one_credit_cannot_match_two_identical_debits():
    """Verify two identical debits and one credit give one match, so one debit is unpaired.
    Setup | R14"""
    loaded = [
        txn("T1", "A00005", "transfer", "debit", "3000.00", "KES", counterparty="A00001"),
        txn("T2", "A00005", "transfer", "debit", "3000.00", "KES", counterparty="A00001"),
        txn("T3", "A00001", "transfer", "credit", "3000.00", "KES", counterparty="A00005"),
    ]

    row = run_transfers(loaded)

    assert numbers(row) == (Decimal(2), Decimal(1), Decimal(0), Decimal(1), False)


@pytest.mark.unit
def test_verify_a_rejected_transfer_debit_is_counted_on_the_rejected_side():
    """Verify a rejected transfer debit is counted in rejected_value, so it does not make the
    check fail. Setup | R14"""
    bad = txn("T9", "A00005", "transfer", "debit", "10.00", "KES", counterparty="A00001")
    source = golden_transactions() + [bad]
    rejected = [rejection("transactions.json", bad, reason="account_closed")]

    row = check(run(source=source, rejected=rejected), "transfer_pairs")

    assert numbers(row) == (Decimal(2), Decimal(1), Decimal(1), Decimal(0), True)


@pytest.mark.unit
def test_verify_transfer_credits_are_not_counted_as_transfer_debits():
    """Verify only transfer debits are counted in the source: the golden data has a debit and
    a credit and the source value is 1. Setup | R14"""
    row = check(run(), "transfer_pairs")

    assert row["source_value"] == Decimal(1), f"row: {row}"


# ----------------------------------------------------------------------------------------
# Input is not changed
# ----------------------------------------------------------------------------------------


@pytest.mark.unit
def test_verify_reconciling_does_not_change_the_loaded_rows():
    """Verify the loaded rows are the same after the step has run. Setup | R1"""
    loaded = golden_transactions()

    run(loaded=loaded)

    assert loaded == golden_transactions(), "the loaded rows were changed"
