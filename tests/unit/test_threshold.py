"""Unit tests for the rejection threshold (pipeline/threshold.py, BR-21).
"""

from decimal import Decimal

import pytest

from pipeline.result import REJECTION_THRESHOLD_EXCEEDED, RunError
from pipeline.threshold import check_thresholds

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


@pytest.mark.unit
def test_verify_a_file_with_exactly_5_percent_rejected_still_loads():
    """Verify a file with exactly 5% of its rows rejected (1 of 20) does not stop the run.
    BK-074 | R1, R9"""
    check_thresholds(counts(transactions=20), rejects("transactions.json", 1), FIVE_PERCENT)


@pytest.mark.unit
def test_verify_a_file_with_just_over_5_percent_rejected_stops_the_run():
    """Verify a file with just over 5% of its rows rejected (1 of 19) stops the run with
    rejection_threshold_exceeded. BK-075 | R1, R9"""
    error = error_of(counts(transactions=19), rejects("transactions.json", 1))

    assert error.code == REJECTION_THRESHOLD_EXCEEDED
    assert error.message == "transactions.json: 5.3% of rows rejected (1 of 19), threshold is 5%"


@pytest.mark.unit
def test_verify_a_file_with_just_under_5_percent_rejected_loads():
    """Verify a file with just under 5% of its rows rejected (1 of 25, which is 4%) does not
    stop the run. BK-076 | R1, R9"""
    check_thresholds(counts(transactions=25), rejects("transactions.json", 1), FIVE_PERCENT)


@pytest.mark.unit
def test_verify_the_threshold_message_matches_the_data_dictionary_example():
    """Verify 36 rejected of 450 gives exactly the message in section 5 of the data dictionary,
    with one decimal. BK-073 | R1, R9 | D13"""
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
