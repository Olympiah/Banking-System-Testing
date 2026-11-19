"""Unit tests for step 2, validation and quarantine (pipeline/validate.py).

Each test uses a few handmade rows, so one rule is checked on its own. The helpers build a
valid row and let a test change just the one value it is about.

"Setup" where a test docstring has a test case ID means this test has no BK ID: no case in the
workbook (BK-001 to BK-089) matches it. It is a supporting unit test for the pipeline code.
"""

import json
from datetime import date, datetime
from decimal import Decimal

import pytest

from pipeline import validate
from pipeline.config import FAULT_IDS, Config
from pipeline.validate import (
    validate_accounts,
    validate_all,
    validate_customers,
    validate_transactions,
)

# ----------------------------------------------------------------------------------------
# Handmade rows
# ----------------------------------------------------------------------------------------


def config(**faults_on: bool) -> Config:
    """A config with every fault off, except the ones given (for example F8=True).

    config(**faults_on) builds a Config object with every fault id in FAULT_IDS set to False.
    If you pass F8=True, only that one fault is switched on. In most tests nothing is passed,
    so the pipeline runs with no faults on. A test builds its own Config this way instead of
    reading pipeline_config.yaml, so it never depends on what is in that file.
    """
    faults = {fault_id: False for fault_id in FAULT_IDS}
    # {**faults, **faults_on}: start from all-off, then let the given switches override it.
    return Config(rejection_threshold=Decimal("0.05"), faults={**faults, **faults_on})


def customer_row(**changes) -> dict:
    row = {
        "customer_id": "C00001",
        "first_name": "Amina",
        "last_name": "Wanjiru",
        "date_of_birth": "1988-04-23",
        "national_id": "23456789",
        "phone": "0712345678",
        "email": "amina.wanjiru@example.com",
        "address": "14 Ngong Road",
        "city": "Nairobi",
        "kyc_status": "verified",
        "updated_at": "2026-03-01T08:00:00",
    }
    return {**row, **changes}


def account_row(**changes) -> dict:
    """A source account row (text values), as read from accounts.csv."""
    row = {
        "account_id": "A00001",
        "customer_id": "C00001",
        "account_type": "current",
        "currency": "KES",
        "opened_date": "2025-06-01",
        "closed_date": "",
        "status": "active",
        "opening_balance": "10000.00",
    }
    return {**row, **changes}


def transaction_row(**changes) -> dict:
    """A source transaction row, as read from transactions.json."""
    row = {
        "transaction_id": "T0000001",
        "account_id": "A00001",
        "txn_type": "deposit",
        "direction": "credit",
        "amount": Decimal("5000.00"),
        "currency": "KES",
        "posted_at": "2026-03-12T07:30:00",
        "status": "posted",
        "reverses_transaction_id": None,
        "counterparty_account_id": None,
        "reference": None,
    }
    return {**row, **changes}


def accepted_accounts(**changes) -> dict:
    """The accepted-accounts lookup that step 2 gives to the transaction checks."""
    account = {
        "account_id": "A00001",
        "currency": "KES",
        "opened_date": date(2025, 6, 1),
        "closed_date": None,
    }
    account.update(changes)
    return {account["account_id"]: account}


def reasons_of(rejected: list[dict]) -> list[str]:
    return [record["reason"] for record in rejected]


def check_one_transaction(row: dict, accounts: dict | None = None, others: list | None = None):
    """Run the transaction checks on one row (plus optional other rows in the same file).
    Returns (accepted, rejected)."""
    accounts = accepted_accounts() if accounts is None else accounts
    return validate_transactions([row, *(others or [])], accounts)


def assert_rejected_with(row, reason, accounts=None, others=None):
    accepted, rejected = check_one_transaction(row, accounts, others)
    assert row["transaction_id"] not in [r["transaction_id"] for r in accepted], (
        f"row was accepted but should be rejected with {reason}: {row}"
    )
    assert reasons_of(rejected)[:1] == [reason], (
        f"expected reason {reason}, got {reasons_of(rejected)} for row: {row}"
    )


# ----------------------------------------------------------------------------------------
# A valid row passes, and what a rejection looks like
# ----------------------------------------------------------------------------------------


@pytest.mark.unit
def test_verify_a_valid_row_in_each_file_is_accepted():
    """Verify a valid customer, account and transaction are all accepted with nothing
    rejected. Setup | R8"""
    result = validate_all([customer_row()], [account_row()], [transaction_row()], config())

    assert len(result.customers) == len(result.accounts) == len(result.transactions) == 1
    assert result.rejected == [], f"unexpected rejections: {result.rejected}"


@pytest.mark.unit
def test_verify_a_rejected_row_becomes_a_record_with_file_id_reason_and_original_row():
    """Verify a rejected row is quarantined with source file, record ID, reason and the original
    row as JSON. Setup | R1"""
    row = transaction_row(transaction_id="T0000042", amount="-5.00")
    _, rejected = check_one_transaction(row)

    assert len(rejected) == 1
    record = rejected[0]
    assert record["source_file"] == "transactions.json"
    assert record["record_id"] == "T0000042"
    assert record["reason"] == "invalid_amount"
    original = json.loads(record["raw_record"])
    assert original["amount"] == "-5.00" and original["account_id"] == "A00001", (
        f"raw_record is not the original row: {record['raw_record']}"
    )


@pytest.mark.unit
def test_verify_an_accepted_transaction_has_an_exact_decimal_amount_without_separators():
    """Verify an amount sent as text with a thousands separator is accepted as the exact
    number 1250.00. Setup | R9 | D10"""
    accepted, rejected = check_one_transaction(transaction_row(amount="1,250.00"))

    assert rejected == []
    assert accepted[0]["amount"] == Decimal("1250.00")
    assert isinstance(accepted[0]["amount"], Decimal)


# ----------------------------------------------------------------------------------------
# Transaction rules
# ----------------------------------------------------------------------------------------


@pytest.mark.unit
@pytest.mark.parametrize("amount", [Decimal("0.00"), Decimal("-10.00"), "0.00", "-1,250.00"])
def test_verify_zero_and_negative_amounts_are_rejected_as_invalid_amount(amount):
    """Verify a zero or negative amount is rejected with reason invalid_amount.
    BK-004 | R8 | D6"""
    assert_rejected_with(transaction_row(amount=amount), "invalid_amount")


@pytest.mark.unit
@pytest.mark.parametrize("amount", ["twelve", "", None, "12,50", "NaN"])
def test_verify_an_unreadable_amount_is_rejected_as_invalid_amount(amount):
    """Verify an amount that cannot be read as a number is rejected with reason invalid_amount.
    Setup | R8"""
    assert_rejected_with(transaction_row(amount=amount), "invalid_amount")


@pytest.mark.unit
@pytest.mark.parametrize("currency", ["KSH", "US$", "usd", ""])
def test_verify_an_unknown_currency_code_is_rejected_as_unknown_currency(currency):
    """Verify a currency code that is not KES, USD, EUR or GBP is rejected with reason
    unknown_currency. BK-006 | R8 | D7"""
    assert_rejected_with(transaction_row(currency=currency), "unknown_currency")


@pytest.mark.unit
def test_verify_a_currency_that_differs_from_the_accounts_is_rejected_as_currency_mismatch():
    """Verify a USD transaction on a KES account is rejected with reason currency_mismatch.
    BK-016 | R8"""
    assert_rejected_with(transaction_row(currency="USD"), "currency_mismatch")


@pytest.mark.unit
def test_verify_an_unknown_transaction_type_is_rejected_as_unknown_transaction_type():
    """Verify a transaction type that is not in the allowed list is rejected with reason
    unknown_transaction_type. BK-008 | R8 | D8"""
    assert_rejected_with(transaction_row(txn_type="refund"), "unknown_transaction_type")


@pytest.mark.unit
@pytest.mark.parametrize(
    ("txn_type", "direction"),
    [
        ("deposit", "debit"),  # BK-017
        ("interest", "debit"),
        ("withdrawal", "credit"),
        ("fee", "credit"),
        ("deposit", "sideways"),  # not credit or debit at all
    ],
)
def test_verify_a_direction_that_does_not_match_the_type_is_rejected_as_invalid_direction(
    txn_type, direction
):
    """Verify a transaction whose direction does not match its type is rejected with reason
    invalid_direction. BK-017 | R8"""
    assert_rejected_with(
        transaction_row(txn_type=txn_type, direction=direction), "invalid_direction"
    )


@pytest.mark.unit
@pytest.mark.parametrize("direction", ["credit", "debit"])
def test_verify_a_transfer_can_be_either_direction(direction):
    """Verify a transfer is accepted as a credit and as a debit. Setup | R8"""
    accepted, rejected = check_one_transaction(
        transaction_row(txn_type="transfer", direction=direction)
    )
    assert rejected == [] and len(accepted) == 1


@pytest.mark.unit
def test_verify_a_correction_in_the_opposite_direction_to_its_original_is_rejected():
    """Verify a correction in the opposite direction to the transaction it replaces (an
    offset-style correction) is rejected with reason invalid_direction. Setup | R5"""
    # A reversed credit, and a debit "correction" that points at it
    original = transaction_row(transaction_id="T0000005", status="reversed", direction="credit")
    offset_style = transaction_row(
        transaction_id="T0000006",
        txn_type="correction",
        direction="debit",
        reverses_transaction_id="T0000005",
    )

    _, rejected = check_one_transaction(offset_style, others=[original])

    assert reasons_of(rejected) == ["invalid_direction"], f"offset-style: {rejected}"


@pytest.mark.unit
def test_verify_a_correction_in_the_same_direction_as_its_original_is_accepted():
    """Verify a correction in the same direction as the transaction it replaces is accepted.
    Setup | R5"""
    # A reversed credit, and a credit correction that points at it
    original = transaction_row(transaction_id="T0000005", status="reversed", direction="credit")
    replacement = transaction_row(
        transaction_id="T0000007",
        txn_type="correction",
        direction="credit",
        reverses_transaction_id="T0000005",
    )

    _, rejected = check_one_transaction(replacement, others=[original])

    assert rejected == [], f"replacement in the same direction was rejected: {rejected}"


@pytest.mark.unit
@pytest.mark.parametrize("original_id", [None, "T9999999"])
def test_verify_a_correction_whose_original_is_not_in_the_file_is_accepted(original_id):
    """Verify a correction with no reverses_transaction_id, or one that is not in the file, is
    accepted: BR-15 reports it in recon_report instead of rejecting it. Setup | R5"""
    correction = transaction_row(
        txn_type="correction", direction="debit", reverses_transaction_id=original_id
    )
    accepted, rejected = check_one_transaction(correction)
    assert rejected == [] and len(accepted) == 1


@pytest.mark.unit
def test_verify_a_transaction_for_an_unknown_account_is_rejected_as_unknown_account():
    """Verify a transaction whose account is not in accounts.csv is rejected with reason
    unknown_account. BK-009 | R10 | D2"""
    assert_rejected_with(transaction_row(account_id="A90001"), "unknown_account")


@pytest.mark.unit
def test_verify_a_transaction_dated_before_the_account_opened_is_rejected_as_account_not_open():
    """Verify a transaction on a business date before the account opened is rejected with
    reason account_not_open. BK-014 | R11 | D5"""
    row = transaction_row(posted_at="2025-05-31T10:00:00")
    assert_rejected_with(row, "account_not_open")


@pytest.mark.unit
def test_verify_a_transaction_after_the_account_closed_is_rejected_as_account_closed():
    """Verify a transaction on a business date after the account closed is rejected with
    reason account_closed. BK-013 | R11 | D4"""
    accounts = accepted_accounts(closed_date=date(2026, 3, 10))
    assert_rejected_with(
        transaction_row(posted_at="2026-03-11T10:00:00"), "account_closed", accounts
    )


@pytest.mark.unit
def test_verify_the_opening_day_and_the_closing_day_are_both_inside_the_account_dates():
    """Verify a transaction on the opened date and one on the closed date are accepted.
    Setup | R11"""
    accounts = accepted_accounts(opened_date=date(2026, 3, 1), closed_date=date(2026, 3, 10))
    first_day = transaction_row(transaction_id="T0000001", posted_at="2026-03-01T00:00:00")
    last_day = transaction_row(transaction_id="T0000002", posted_at="2026-03-10T20:59:59")

    accepted, rejected = validate_transactions([first_day, last_day], accounts)

    assert rejected == [] and len(accepted) == 2


@pytest.mark.unit
def test_verify_a_posting_at_21_30_utc_on_the_closing_day_is_rejected_as_account_closed():
    """Verify a posting at 21:30 UTC on the closing day is on the next EAT day, so it is
    rejected as account_closed: account dates use the business date, not the UTC date (BR-10).
    Setup | R7"""
    # An account that closed on 10 March, and a posting at 00:30 EAT on the 11th
    accounts = accepted_accounts(closed_date=date(2026, 3, 10))
    late = transaction_row(posted_at="2026-03-10T21:30:00")

    accepted, rejected = validate_transactions([late], accounts)

    assert accepted == [], f"row was accepted but should be account_closed: {accepted}"
    assert reasons_of(rejected) == ["account_closed"], f"actual reasons: {reasons_of(rejected)}"


@pytest.mark.unit
def test_verify_a_posting_at_20_59_59_utc_on_the_closing_day_is_accepted():
    """Verify a posting at 20:59:59 UTC on the closing day is still on the closing day in EAT,
    so it is accepted (BR-10). Setup | R7"""
    # An account that closed on 10 March, and a posting at 23:59:59 EAT on the 10th
    accounts = accepted_accounts(closed_date=date(2026, 3, 10))
    just_before = transaction_row(posted_at="2026-03-10T20:59:59")

    accepted, rejected = validate_transactions([just_before], accounts)

    assert rejected == [], f"unexpected rejections: {rejected}"
    assert len(accepted) == 1


@pytest.mark.unit
def test_verify_an_unreadable_posting_time_is_rejected_as_invalid_date():
    """Verify a transaction whose posted_at cannot be read is rejected with reason
    invalid_date. Setup | R9"""
    assert_rejected_with(transaction_row(posted_at="12 March 2026"), "invalid_date")


@pytest.mark.unit
def test_verify_a_repeated_transaction_id_is_not_rejected_in_step_2():
    """Verify two rows with the same transaction ID are both accepted by step 2, because
    duplicates are step 3's job. Setup | R2"""
    first = transaction_row()
    second = transaction_row()
    accepted, rejected = validate_transactions([first, second], accepted_accounts())
    assert rejected == [] and len(accepted) == 2


# ----------------------------------------------------------------------------------------
# Reason order: the first failure wins, so a row has exactly one reason
# ----------------------------------------------------------------------------------------


@pytest.mark.unit
@pytest.mark.parametrize(
    ("changes", "expected_reason"),
    [
        # amount and currency are both bad: the amount comes first
        ({"amount": Decimal("-1.00"), "currency": "KSH"}, "invalid_amount"),
        # currency is bad and the account is unknown: the currency comes first
        ({"currency": "US$", "account_id": "A90001"}, "unknown_currency"),
        # type is bad and the account is unknown: the type comes first
        ({"txn_type": "refund", "account_id": "A90001"}, "unknown_transaction_type"),
    ],
)
def test_verify_a_row_with_two_problems_gets_the_first_reason_in_the_dictionary_order(
    changes, expected_reason
):
    """Verify a row that breaks several rules is rejected with only the first reason in the
    order of section 4 of the data dictionary. Setup | R8"""
    # A valid row changed so that it breaks two rules
    row = transaction_row(**changes)

    accepted, rejected = check_one_transaction(row)

    assert accepted == [], f"row was accepted but should be rejected: {row}"
    assert reasons_of(rejected) == [expected_reason], (
        f"changes {changes}: expected only {expected_reason}, got {reasons_of(rejected)}"
    )


@pytest.mark.unit
def test_verify_a_check_that_needs_the_account_is_skipped_when_the_account_is_unknown():
    """Verify a USD transaction on an unknown account gets unknown_account, not
    currency_mismatch, because there is no account to compare with. Setup | R10"""
    assert_rejected_with(transaction_row(account_id="A90001", currency="USD"), "unknown_account")


# ----------------------------------------------------------------------------------------
# Account rules
# ----------------------------------------------------------------------------------------


@pytest.mark.unit
def test_verify_an_account_of_an_unknown_customer_is_rejected_as_unknown_customer():
    """Verify an account whose customer is not in customers.csv is rejected with reason
    unknown_customer. BK-010 | R10 | D3"""
    accepted, rejected = validate_accounts([account_row(customer_id="C90001")], {"C00001"})

    assert accepted == []
    assert reasons_of(rejected) == ["unknown_customer"]
    assert rejected[0]["source_file"] == "accounts.csv" and rejected[0]["record_id"] == "A00001"


@pytest.mark.unit
@pytest.mark.parametrize(
    "changes",
    [
        {"status": "closed", "closed_date": ""},  # BK-018: closed with no closing date
        {"status": "active", "closed_date": "2026-03-10"},  # a closing date but not closed
        {"status": "dormant", "closed_date": "2026-03-10"},
    ],
)
def test_verify_an_account_whose_status_and_closing_date_disagree_is_rejected(changes):
    """Verify an account that is closed without a closing date, or has a closing date without
    being closed, is rejected with reason invalid_account_status. BK-018 | R11"""
    accepted, rejected = validate_accounts([account_row(**changes)], {"C00001"})

    assert accepted == [] and reasons_of(rejected) == ["invalid_account_status"], (
        f"changes {changes}: accepted={accepted}, rejected={rejected}"
    )


@pytest.mark.unit
def test_verify_a_closed_account_with_a_closing_date_is_accepted_with_dates_as_dates():
    """Verify a closed account with a closing date is accepted, with its dates read as dates.
    Setup | R11"""
    row = account_row(status="closed", closed_date="2026-03-13")
    accepted, rejected = validate_accounts([row], {"C00001"})

    assert rejected == []
    assert accepted[0]["opened_date"] == date(2025, 6, 1)
    assert accepted[0]["closed_date"] == date(2026, 3, 13)


@pytest.mark.unit
@pytest.mark.parametrize(
    "changes",
    [
        {"opened_date": "01/06/2025"},
        {"opened_date": ""},
        {"status": "closed", "closed_date": "never"},
    ],
)
def test_verify_an_account_with_an_unreadable_date_is_rejected_as_invalid_date(changes):
    """Verify an account with an unreadable opened or closed date is rejected with reason
    invalid_date. Setup | R9"""
    accepted, rejected = validate_accounts([account_row(**changes)], {"C00001"})

    assert accepted == [] and reasons_of(rejected) == ["invalid_date"], (
        f"changes {changes}: accepted={accepted}, rejected={rejected}"
    )


# ----------------------------------------------------------------------------------------
# Customer rules
# ----------------------------------------------------------------------------------------


@pytest.mark.unit
@pytest.mark.parametrize("date_of_birth", ["1988-04-23", "23/04/1988"])
def test_verify_customers_with_either_date_of_birth_format_are_accepted(date_of_birth):
    """Verify a customer with a date of birth as YYYY-MM-DD or DD/MM/YYYY is accepted.
    Setup | R9 | D10"""
    accepted, rejected = validate_customers([customer_row(date_of_birth=date_of_birth)])

    assert rejected == [] and len(accepted) == 1


@pytest.mark.unit
@pytest.mark.parametrize(
    "changes",
    [
        {"date_of_birth": "April 23rd 1988"},
        {"date_of_birth": "1988-13-45"},
        {"updated_at": "2026-03-01"},  # a date, but not the timestamp form
    ],
)
def test_verify_a_customer_with_an_unreadable_date_is_rejected_as_invalid_date(changes):
    """Verify a customer whose date of birth or updated_at cannot be read is rejected with
    reason invalid_date. Setup | R9"""
    accepted, rejected = validate_customers([customer_row(**changes)])

    assert accepted == [] and reasons_of(rejected) == ["invalid_date"], (
        f"changes {changes}: accepted={accepted}, rejected={rejected}"
    )
    assert rejected[0]["source_file"] == "customers.csv" and rejected[0]["record_id"] == "C00001"


@pytest.mark.unit
def test_verify_an_accepted_customer_keeps_every_column_and_gets_a_cleaned_updated_at():
    """Verify an accepted customer row keeps its columns and its updated_at is read as a
    datetime. Setup | R12"""
    accepted, _ = validate_customers([customer_row()])

    assert accepted[0]["updated_at"] == datetime(2026, 3, 1, 8, 0, 0)
    assert accepted[0]["city"] == "Nairobi" and accepted[0]["national_id"] == "23456789"


# ----------------------------------------------------------------------------------------
# The three layers together
# ----------------------------------------------------------------------------------------


@pytest.mark.unit
def test_verify_rejecting_a_customer_rejects_its_accounts_and_their_transactions():
    """Verify a rejected customer leads to its account being rejected (unknown_customer) and
    the account's transactions being rejected (unknown_account). Setup | R10"""
    bad_customer = customer_row(date_of_birth="not a date")
    result = validate_all([bad_customer], [account_row()], [transaction_row()], config())

    assert result.customers == [] and result.accounts == [] and result.transactions == []
    assert [(r["source_file"], r["reason"]) for r in result.rejected] == [
        ("customers.csv", "invalid_date"),
        ("accounts.csv", "unknown_customer"),
        ("transactions.json", "unknown_account"),
    ]


@pytest.mark.unit
def test_verify_a_customer_with_one_bad_version_still_exists_through_its_good_version():
    """Verify a customer whose newest version is rejected still counts as existing when an
    older version was accepted, so its accounts are not rejected. Setup | R12"""
    good = customer_row(updated_at="2026-01-05T09:00:00")
    bad = customer_row(updated_at="garbage")
    result = validate_all([good, bad], [account_row()], [], config())

    assert len(result.accounts) == 1
    assert reasons_of(result.rejected) == ["invalid_date"]


@pytest.mark.unit
def test_verify_every_reason_code_in_the_data_dictionary_is_defined():
    """Verify the 12 rejection reason codes of section 4 of the data dictionary are all
    defined, with the exact spelling. Setup | R8"""
    codes = {
        validate.DUPLICATE_TRANSACTION_ID,
        validate.INVALID_AMOUNT,
        validate.UNKNOWN_CURRENCY,
        validate.CURRENCY_MISMATCH,
        validate.UNKNOWN_TRANSACTION_TYPE,
        validate.INVALID_DIRECTION,
        validate.UNKNOWN_ACCOUNT,
        validate.UNKNOWN_CUSTOMER,
        validate.ACCOUNT_NOT_OPEN,
        validate.ACCOUNT_CLOSED,
        validate.INVALID_ACCOUNT_STATUS,
        validate.INVALID_DATE,
    }
    assert codes == {
        "duplicate_transaction_id",
        "invalid_amount",
        "unknown_currency",
        "currency_mismatch",
        "unknown_transaction_type",
        "invalid_direction",
        "unknown_account",
        "unknown_customer",
        "account_not_open",
        "account_closed",
        "invalid_account_status",
        "invalid_date",
    }


# ----------------------------------------------------------------------------------------
# Fault F8: silently drop bad rows
# ----------------------------------------------------------------------------------------


@pytest.mark.unit
def test_verify_with_f8_on_a_bad_row_is_not_accepted():
    """Verify with fault F8 on, a transaction with a negative amount is still kept out of the
    accepted rows. Setup | R1 | F8"""
    bad = transaction_row(amount=Decimal("-5.00"))

    result = validate_all([customer_row()], [account_row()], [bad], config(F8=True))

    assert result.transactions == [], f"accepted: {result.transactions}"


@pytest.mark.unit
def test_verify_with_f8_on_a_bad_row_leaves_no_rejection_record():
    """Verify with fault F8 on, the bad row is dropped and no record is made in
    rejected_records for it. Setup | R1 | F8"""
    bad = transaction_row(amount=Decimal("-5.00"))

    result = validate_all([customer_row()], [account_row()], [bad], config(F8=True))

    assert result.rejected == [], f"records made with F8 on: {result.rejected}"


@pytest.mark.unit
def test_verify_with_f8_on_the_same_bad_row_is_recorded_when_the_fault_is_off():
    """Verify the same bad row does get a rejection record with F8 off, so the record seen
    missing above is caused by the fault. Setup | R1 | F8"""
    bad = transaction_row(amount=Decimal("-5.00"))

    result = validate_all([customer_row()], [account_row()], [bad], config())

    assert reasons_of(result.rejected) == ["invalid_amount"]


@pytest.mark.unit
def test_verify_with_f8_on_valid_rows_are_still_accepted():
    """Verify with fault F8 on, a valid customer, account and transaction are all accepted.
    Setup | R1 | F8"""
    result = validate_all([customer_row()], [account_row()], [transaction_row()], config(F8=True))

    assert len(result.customers) == len(result.accounts) == len(result.transactions) == 1


@pytest.mark.unit
def test_verify_with_f8_on_rows_rejected_because_of_a_bad_customer_also_leave_no_record():
    """Verify with fault F8 on, a rejected customer and the account and transaction rejected
    because of it all leave no record. Setup | R1 | F8"""
    bad_customer = customer_row(date_of_birth="not a date")

    result = validate_all([bad_customer], [account_row()], [transaction_row()], config(F8=True))

    assert result.rejected == [], f"records made with F8 on: {result.rejected}"
