"""Unit tests for step 3, deduplication (pipeline/dedupe.py, BR-03).

"Setup" where a test docstring has a test case ID means this test has no BK ID: no case in the
workbook (BK-001 to BK-089) matches it. It is a supporting unit test for the pipeline code.
"""

import json
from datetime import date
from decimal import Decimal

import pytest

from pipeline.config import FAULT_IDS, Config
from pipeline.dedupe import deduplicate_transactions
from pipeline.validate import validate_transactions

ACCOUNTS = {
    "A00001": {
        "account_id": "A00001",
        "currency": "KES",
        "opened_date": date(2025, 6, 1),
        "closed_date": None,
    }
}


def config(**faults_on: bool) -> Config:
    """A config with every fault off, except the ones given (for example F1=True).

    config(**faults_on) builds a Config object with every fault id in FAULT_IDS set to False.
    If you pass F1=True, only that one fault is switched on. In most tests nothing is passed,
    so the pipeline runs with no faults on. A test builds its own Config this way instead of
    reading pipeline_config.yaml, so it never depends on what is in that file.
    """
    faults = {fault_id: False for fault_id in FAULT_IDS}
    # {**faults, **faults_on}: start from all-off, then let the given switches override it.
    return Config(rejection_threshold=Decimal("0.05"), faults={**faults, **faults_on})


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


def step_2_then_3(rows: list[dict], cfg: Config | None = None):
    """Run steps 2 and 3 on transaction rows. Returns (kept, step 2 rejects, step 3 rejects)."""
    accepted, rejected_2 = validate_transactions(rows, ACCOUNTS)
    kept, rejected_3 = deduplicate_transactions(accepted, cfg or config())
    return kept, rejected_2, rejected_3


@pytest.mark.unit
def test_verify_the_first_occurrence_of_a_duplicate_transaction_id_is_the_one_loaded():
    """Verify the first occurrence of a duplicate transaction ID is the one loaded.
    BK-025 | R2 | none"""
    # The test data of the workbook case: T9000003 twice, 100.00 first and 200.00 second. The
    # amounts differ so the result shows which of the two copies was kept.
    first = transaction_row(transaction_id="T9000003", amount=Decimal("100.00"))
    second = transaction_row(transaction_id="T9000003", amount=Decimal("200.00"))

    # Step 2 (validation) runs first because it adds "source_row", the copy of the row that step 3
    # puts in the quarantine record. [first, second] is the order the feed sends them in.
    # kept: rows step 3 lets through. rejected_2 / rejected_3: records quarantined by each step.
    kept, rejected_2, rejected_3 = step_2_then_3([first, second])

    # Nothing may be rejected by step 2: both copies must reach deduplication, otherwise one row
    # would be kept without deduplication having chosen between them.
    assert rejected_2 == [], f"rejected before deduplication: {rejected_2}"
    # One amount per kept row, so this also fails if both copies (or neither) were kept.
    assert [row["amount"] for row in kept] == [Decimal("100.00")], f"kept: {kept}"
    # Exactly one quarantine record, for the later copy.
    assert len(rejected_3) == 1, f"rejected: {rejected_3}"
    assert rejected_3[0]["record_id"] == "T9000003", f"rejected: {rejected_3}"
    assert rejected_3[0]["reason"] == "duplicate_transaction_id", f"rejected: {rejected_3}"
    # raw_record is the rejected row as JSON text; json.loads turns it back into a dict. The
    # amount is the text "200.00" there, because JSON stores an exact Decimal as text.
    assert json.loads(rejected_3[0]["raw_record"])["amount"] == "200.00", f"rejected: {rejected_3}"


@pytest.mark.unit
def test_verify_the_second_copy_is_rejected_with_reason_duplicate_transaction_id():
    """Verify the later copy of a transaction ID is quarantined with the file, the ID, the
    reason duplicate_transaction_id and its original row. Setup | R2 | D1"""
    row = transaction_row(amount="1,250.00")  # arrives as text (D10)

    _, _, rejected = step_2_then_3([row, dict(row)])

    assert len(rejected) == 1
    record = rejected[0]
    assert record["source_file"] == "transactions.json"
    assert record["record_id"] == "T0000001"
    assert record["reason"] == "duplicate_transaction_id"
    # The original row, not the cleaned one: the amount is still the text "1,250.00" and the
    # timestamp still has the T, so the quarantined row can be compared with the source file.
    original = json.loads(record["raw_record"])
    assert original["amount"] == "1,250.00", f"raw_record: {record['raw_record']}"
    assert original["posted_at"] == "2026-03-12T07:30:00", f"raw_record: {record['raw_record']}"


@pytest.mark.unit
def test_verify_every_later_copy_of_a_transaction_id_is_rejected():
    """Verify three copies of one ID give one kept row and two rejections. Setup | R2"""
    rows = [transaction_row() for _ in range(3)]

    kept, _, rejected = step_2_then_3(rows)

    assert len(kept) == 1
    assert [r["reason"] for r in rejected] == ["duplicate_transaction_id"] * 2


@pytest.mark.unit
def test_verify_different_transaction_ids_are_all_kept_in_file_order():
    """Verify rows with different IDs are all kept, in the order they arrived. Setup | R2"""
    rows = [transaction_row(transaction_id=f"T000000{n}") for n in (3, 1, 2)]

    kept, _, rejected = step_2_then_3(rows)

    assert rejected == []
    assert [row["transaction_id"] for row in kept] == ["T0000003", "T0000001", "T0000002"]


@pytest.mark.unit
def test_verify_a_valid_copy_is_kept_when_the_first_copy_was_rejected_in_step_2():
    """Verify when the first copy of an ID was rejected in step 2, a later valid copy is not a
    duplicate and is kept. Setup | R2"""
    bad_first = transaction_row(amount=Decimal("-5.00"), reference="bad first copy")
    good_second = transaction_row(amount=Decimal("5.00"), reference="good second copy")

    kept, rejected_2, rejected_3 = step_2_then_3([bad_first, good_second])

    assert [row["reference"] for row in kept] == ["good second copy"], f"kept: {kept}"
    assert [r["reason"] for r in rejected_2] == ["invalid_amount"]
    assert rejected_3 == [], f"the valid copy was wrongly called a duplicate: {rejected_3}"


# ----------------------------------------------------------------------------------------
# Fault F1: skip the deduplication step
# ----------------------------------------------------------------------------------------


@pytest.mark.unit
def test_verify_with_f1_on_a_duplicate_transaction_id_is_loaded_twice():
    """Verify with fault F1 on, a transaction ID sent twice is kept twice. Setup | R2 | F1"""
    first = transaction_row(reference="first copy")  # the same transaction ID twice
    second = transaction_row(reference="second copy")

    kept, _, _ = step_2_then_3([first, second], config(F1=True))  # F1 switched on for this run

    assert [row["reference"] for row in kept] == ["first copy", "second copy"], f"kept: {kept}"


@pytest.mark.unit
def test_verify_with_f1_on_no_duplicate_is_rejected():
    """Verify with fault F1 on, the second copy is not rejected as duplicate_transaction_id,
    so no record explains it. Setup | R2 | F1"""
    rows = [transaction_row(), transaction_row()]  # two copies of one transaction

    _, _, rejected_3 = step_2_then_3(rows, config(F1=True))

    assert rejected_3 == [], f"step 3 rejected rows with F1 on: {rejected_3}"


@pytest.mark.unit
def test_verify_with_f1_on_rows_without_duplicates_are_unchanged():
    """Verify with fault F1 on, rows with different IDs are all kept in file order, as without
    the fault. Setup | R2 | F1"""
    rows = [transaction_row(transaction_id=f"T000000{n}") for n in (3, 1, 2)]

    kept, _, _ = step_2_then_3(rows, config(F1=True))

    assert [row["transaction_id"] for row in kept] == ["T0000003", "T0000001", "T0000002"]


@pytest.mark.unit
def test_verify_with_f1_on_step_2_still_rejects_bad_rows():
    """Verify with fault F1 on, only step 3 is skipped: a row with a negative amount is still
    rejected by step 2. Setup | R2 | F1"""
    rows = [transaction_row(amount=Decimal("-5.00"))]

    kept, rejected_2, _ = step_2_then_3(rows, config(F1=True))

    assert (kept, [r["reason"] for r in rejected_2]) == ([], ["invalid_amount"])
