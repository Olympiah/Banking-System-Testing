"""Golden dataset plus one bad customer: masking in rejected_records (BK-047).

The rejected_customer_run fixture (tests/conftest.py) runs the pipeline on a temporary copy of
the golden files with 21 more customer rows. Expected values are typed in from section 5 of
docs/04-expected-results.md.
"""

import csv
import json

import duckdb
import pytest


@pytest.mark.integration
def test_verify_personal_data_in_a_rejected_customers_raw_record_is_masked(rejected_customer_run):
    """Verify personal data in the raw rows stored in rejected_records is masked.
    BK-047 | R6 | E5"""
    # How many customer rows the pipeline was given, counted from the file itself.
    source = rejected_customer_run.input_dir / "customers.csv"
    with open(source, encoding="utf-8", newline="") as file:
        source_rows = sum(1 for _ in csv.DictReader(file))  # 1 for each row below the header

    # Every quarantined customer row. read_only: the test only looks. "with" closes the file.
    with duckdb.connect(str(rejected_customer_run.warehouse), read_only=True) as db:
        rejected = db.execute(
            "SELECT record_id, reason, raw_record FROM rejected_records "
            "WHERE source_file = 'customers.csv' ORDER BY record_id"
        ).fetchall()  # a list of (record_id, reason, raw_record) tuples

    # Which rows were rejected, and why.
    who = [(record_id, reason) for record_id, reason, _ in rejected]
    # raw_record is the original row as JSON text; json.loads turns it back into a dictionary,
    # from which the three personal values are taken. .get gives None if a key is missing.
    masked = []
    for _, _, raw_record in rejected:
        row = json.loads(raw_record)
        masked.append((row.get("national_id"), row.get("phone"), row.get("email")))
    # The values as they arrived (and the phone in its 07 form). None may appear anywhere in
    # raw_record, under any key.
    raw_values = ["45678912", "+254799887766", "0799887766", "victor.otieno"]
    # (record_id, value) for every raw value found inside a raw_record; [] means none leaked.
    leaked = [
        (record_id, value)
        for record_id, _, raw_record in rejected
        for value in raw_values
        if value in raw_record  # "in" looks for the value anywhere in the text
    ]

    # EX-49: the run completes, 25 customer rows, exactly C00024 rejected as invalid_date.
    # EX-50: its national ID, phone and email are masked.
    # Requiring exactly this one row also means the test cannot pass with nothing to check.
    expected = (
        "completed",
        25,
        [("C00024", "invalid_date")],
        [("*****912", "*******766", "*****@example.com")],
        [],
    )
    found = (rejected_customer_run.result.status, source_rows, who, masked, leaked)

    assert found == expected, (
        f"status: {found[0]}; customer rows in the file: {source_rows}; rejected customers "
        f"(first 10): {who[:10]}; masked (national_id, phone, email): {masked[:10]}; raw values "
        f"found: {leaked[:10]}; raw_record rows: {rejected[:10]}"
    )
