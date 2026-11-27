"""Unit tests for the rejection threshold (pipeline/threshold.py, BR-21)."""

from datetime import date
from decimal import Decimal

import pytest

from pipeline.result import REJECTION_THRESHOLD_EXCEEDED, RunError
from pipeline.threshold import check_thresholds
from pipeline.validate import validate_transactions  # step 2, used by BK-074 to BK-076

FIVE_PERCENT = Decimal("0.05")  # the value in thresholds.yaml


def rejects(file_name: str, count: int) -> list[dict]:
    """`count` quarantine records for one file. Only the source file matters to this check."""
    return [
        {
            "source_file": file_name,
            "record_id": f"X{n}",
            "reason": "invalid_amount",
            "raw_record": "",
        }
        for n in range(count)
    ]


def counts(customers=100, accounts=100, transactions=100) -> dict[str, int]:
    return {
        "customers.csv": customers,
        "accounts.csv": accounts,
        "transactions.json": transactions,
    }


def error_of(row_counts, rejected, threshold=FIVE_PERCENT) -> RunError:
    with pytest.raises(RunError) as caught:
        check_thresholds(row_counts, rejected, threshold)
    return caught.value


# The one account the handmade transactions belong to, in the shape step 2 expects: a lookup of
# account ID to accepted account row. closed_date None means the account is still open.
ACCOUNTS = {
    "A00001": {
        "account_id": "A00001",
        "currency": "KES",
        "opened_date": date(2025, 6, 1),
        "closed_date": None,
    }
}


def transaction_file(total: int) -> list[dict]:
    """A handmade transactions file of `total` rows: all valid except the last, which has the
    amount 0.00. For example, transaction_file(20) gives 19 rows of 100.00 and 1 of 0.00."""
    rows = [
        {
            # n:07d writes the number with leading zeros to 7 digits: 1 becomes T0000001. Each
            # row needs its own ID, as in a real file without duplicates.
            "transaction_id": f"T{n:07d}",
            "account_id": "A00001",  # the account in ACCOUNTS
            "txn_type": "deposit",
            "direction": "credit",  # a deposit must be a credit
            "amount": Decimal("100.00"),
            "currency": "KES",  # the same currency as the account
            "posted_at": "2026-03-12T07:30:00",  # after the account opened
            "status": "posted",
            "reverses_transaction_id": None,
            "counterparty_account_id": None,
            "reference": None,
        }
        for n in range(1, total + 1)  # 1, 2, ... total
    ]
    # rows[-1] is the last row. An amount of zero breaks BR-02, so it is the one invalid row.
    rows[-1]["amount"] = Decimal("0.00")
    return rows


@pytest.mark.unit
def test_verify_a_file_with_exactly_5_percent_rejected_still_loads():
    """Verify a file with exactly 5% of rows rejected still loads. BK-074 | R1 | D13"""
    rows = transaction_file(20)  # 1 bad row of 20 is exactly 5%

    # The validation step: accepted rows go on to be loaded, rejected is the quarantine records.
    accepted, rejected = validate_transactions(rows, ACCOUNTS)

    assert len(rows) == 20, f"rows examined: {len(rows)}"
    assert len(accepted) == 19, f"accepted {len(accepted)} rows, rejected: {rejected}"
    # One (ID, reason) pair per rejected row: only the last row, T0000020, for its amount.
    assert [(r["record_id"], r["reason"]) for r in rejected] == [("T0000020", "invalid_amount")], (
        f"rejected: {rejected}"
    )
    # The threshold step, given the number of rows in each file and the real rejections from
    # above. It returns normally when the run may continue; if it raises RunError, the test fails.
    check_thresholds(counts(transactions=len(rows)), rejected, FIVE_PERCENT)


@pytest.mark.unit
def test_verify_a_file_with_just_over_5_percent_rejected_stops_the_run():
    """Verify a file with just over 5% of rows rejected stops the run. BK-075 | R1 | D13"""
    rows = transaction_file(19)  # 1 bad row of 19 is 5.26%

    # The validation step: accepted rows, and the quarantine records for the rest.
    accepted, rejected = validate_transactions(rows, ACCOUNTS)

    assert len(rows) == 19, f"rows examined: {len(rows)}"
    assert len(accepted) == 18, f"accepted {len(accepted)} rows, rejected: {rejected}"
    # Only the last row, T0000019, is rejected, and for its amount.
    assert [(r["record_id"], r["reason"]) for r in rejected] == [("T0000019", "invalid_amount")], (
        f"rejected: {rejected}"
    )
    # error_of runs the threshold step, fails the test if it does not raise RunError, and returns
    # the error it raised.
    error = error_of(counts(transactions=len(rows)), rejected)
    # The code says why the run stopped.
    assert error.code == REJECTION_THRESHOLD_EXCEEDED, f"error: {error}"


@pytest.mark.unit
def test_verify_the_message_shows_5_3_percent_for_1_row_rejected_of_19():
    """Verify 1 rejected row of 19 is shown in the message as 5.3%. Setup | R9 | D13"""
    # 19 transactions in the file, 1 quarantine record for it. 1 / 19 is 5.263...%, shown with
    # one decimal.
    error = error_of(counts(transactions=19), rejects("transactions.json", 1))

    # The whole message, typed in by hand in the format of the data dictionary, section 5.
    assert error.message == (
        "transactions.json: 5.3% of rows rejected (1 of 19), threshold is 5%"
    ), f"actual message: {error.message!r}"


@pytest.mark.unit
def test_verify_a_file_with_just_under_5_percent_rejected_loads():
    """Verify a file with just under 5% of rows rejected loads. BK-076 | R1 | D13"""
    rows = transaction_file(25)  # 1 bad row of 25 is 4%

    # The validation step: accepted rows, and the quarantine records for the rest.
    accepted, rejected = validate_transactions(rows, ACCOUNTS)

    assert len(rows) == 25, f"rows examined: {len(rows)}"
    assert len(accepted) == 24, f"accepted {len(accepted)} rows, rejected: {rejected}"
    # Only the last row, T0000025, is rejected, and for its amount.
    assert [(r["record_id"], r["reason"]) for r in rejected] == [("T0000025", "invalid_amount")], (
        f"rejected: {rejected}"
    )
    # The threshold step returns normally when the run may continue; a RunError fails the test.
    check_thresholds(counts(transactions=len(rows)), rejected, FIVE_PERCENT)


@pytest.mark.unit
def test_verify_the_threshold_message_matches_the_data_dictionary_example():
    """Verify 36 rejected of 450 gives exactly the message in section 5 of the data dictionary,
    with one decimal. Setup | R1, R9 | D13"""
    error = error_of(counts(transactions=450), rejects("transactions.json", 36))

    assert error.code == REJECTION_THRESHOLD_EXCEEDED
    assert error.message == (
        "transactions.json: 8.0% of rows rejected (36 of 450), threshold is 5%"
    ), f"actual message: {error.message!r}"
    assert str(error) == f"rejection_threshold_exceeded: {error.message}"


@pytest.mark.unit
def test_verify_the_message_shows_two_decimals_when_one_decimal_would_show_the_limit():
    """Verify a file just over the limit that would round to 5.0% is shown with two decimals,
    so the message never says "5.0% rejected, threshold is 5%". Setup | R9"""
    # 1,001 of 20,000 is 5.005%: over the limit (1,000), but one decimal would read 5.0%.
    error = error_of(counts(transactions=20_000), rejects("transactions.json", 1_001))

    assert error.message == (
        "transactions.json: 5.01% of rows rejected (1001 of 20000), threshold is 5%"
    ), f"actual message: {error.message!r}"


@pytest.mark.unit
@pytest.mark.parametrize(
    ("file_name", "row_counts"),
    [
        ("customers.csv", counts(customers=10)),
        ("accounts.csv", counts(accounts=10)),
    ],
)
def test_verify_the_message_names_the_file_that_is_over_the_limit(file_name, row_counts):
    """Verify the error names customers.csv or accounts.csv when that file is over the limit.
    Setup | R9"""
    error = error_of(row_counts, rejects(file_name, 2))

    assert error.message == f"{file_name}: 20.0% of rows rejected (2 of 10), threshold is 5%"


@pytest.mark.unit
def test_verify_the_first_file_over_the_limit_in_the_agreed_order_is_named():
    """Verify when two files are over the limit, the error names the first in the order
    customers, accounts, transactions. Setup | R9"""
    rejected = rejects("transactions.json", 50) + rejects("accounts.csv", 50)

    error = error_of(counts(), rejected)

    assert error.message.startswith("accounts.csv:"), f"actual message: {error.message!r}"


@pytest.mark.unit
@pytest.mark.parametrize(
    "row_counts",
    [
        counts(transactions=0),  # one empty file
        counts(customers=0, accounts=0, transactions=0),  # all three empty
    ],
    ids=["one empty file", "all three files empty"],
)
def test_verify_a_file_with_no_rows_counts_as_zero_percent(row_counts):
    """Verify a file with no rows does not stop the run and does not divide by zero.
    Setup | R9"""
    # Row counts with an empty file, and nothing rejected
    rejected = []

    # The check returns normally. A RunError, or a ZeroDivisionError, fails
    # the test.
    check_thresholds(row_counts, rejected, FIVE_PERCENT)


@pytest.mark.unit
def test_verify_rejections_from_other_files_do_not_count_against_a_file():
    """Verify each file is judged on its own rejections, not the total of all files.
    Setup | R9"""
    # 4 of 100 in each of the three files is 4% each, though 12 of 300 in total is also 4%;
    # 5 in customers and 5 in accounts is 5% each and must load, though 10 of 100 transactions
    # would not.
    rejected = rejects("customers.csv", 5) + rejects("accounts.csv", 5)

    check_thresholds(counts(), rejected, FIVE_PERCENT)


@pytest.mark.unit
def test_verify_a_higher_threshold_value_lets_8_percent_rejected_load():
    """Verify 8% rejected loads when the threshold given is 10%, so the limit is not a
    hard-coded 5%. Setup | R9"""
    # 8 of 100 transactions rejected, and a 10% threshold
    rejected = rejects("transactions.json", 8)

    # The check returns normally. A RunError fails the test.
    check_thresholds(counts(), rejected, Decimal("0.10"))


@pytest.mark.unit
def test_verify_a_lower_threshold_value_stops_the_run_at_8_percent_rejected():
    """Verify 8% rejected stops the run when the threshold given is 7.5%, and the message shows
    that threshold, so the limit is not a hard-coded 5%. Setup | R9"""
    # 8 of 100 transactions rejected, and a 7.5% threshold
    rejected = rejects("transactions.json", 8)

    error = error_of(counts(), rejected, Decimal("0.075"))

    assert error.code == REJECTION_THRESHOLD_EXCEEDED
    assert error.message == "transactions.json: 8.0% of rows rejected (8 of 100), threshold is 7.5%"
