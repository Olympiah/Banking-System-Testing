"""Unit tests for step 3, deduplication (pipeline/dedupe.py, BR-03).

"Setup" where a test docstring has a test case ID means this test has no BK ID: no case in the
workbook (BK-001 to BK-089) matches it. It is a supporting unit test for the pipeline code.
"""

import json
from datetime import date
from decimal import Decimal

import pytest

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


def step_2_then_3(rows: list[dict]):
    """Run steps 2 and 3 on transaction rows. Returns (kept, step 2 rejects, step 3 rejects)."""
    accepted, rejected_2 = validate_transactions(rows, ACCOUNTS)
    kept, rejected_3 = deduplicate_transactions(accepted)
    return kept, rejected_2, rejected_3


@pytest.mark.unit
def test_verify_the_first_occurrence_of_a_duplicate_transaction_id_is_the_one_loaded():
    """Verify when a transaction ID is sent twice, the first copy is kept and the second is
    rejected. BK-025 | R2 | D1"""
    first = transaction_row(amount=Decimal("100.00"), reference="first copy")
    second = transaction_row(amount=Decimal("100.00"), reference="second copy")

    kept, _, rejected = step_2_then_3([first, second])

    assert [row["reference"] for row in kept] == ["first copy"], f"kept: {kept}"
    assert len(rejected) == 1 and rejected[0]["record_id"] == "T0000001"
    assert json.loads(rejected[0]["raw_record"])["reference"] == "second copy"


@pytest.mark.unit
def test_verify_the_second_copy_is_rejected_with_reason_duplicate_transaction_id():
    """Verify the later copy of a transaction ID is quarantined with the file, the ID, the
    reason duplicate_transaction_id and its original row. BK-024 | R2 | D1"""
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
