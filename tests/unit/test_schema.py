"""Unit tests for step 1, the schema check (pipeline/schema.py). Each test builds tiny source
files in a temporary folder, so nothing depends on the generator or on earlier runs.

"Setup" where a test docstring has a test case ID means this test has no BK ID: no case in the
workbook (BK-001 to BK-089) matches it. It is a supporting unit test for the pipeline code.
"""

import json
from pathlib import Path

import pytest

from pipeline.result import SCHEMA_MISMATCH, RunError
from pipeline.schema import (
    ACCOUNTS_COLUMNS,
    CUSTOMERS_COLUMNS,
    FX_RATES_COLUMNS,
    TRANSACTIONS_COLUMNS,
    check_schemas,
)


def write_csv(path: Path, columns) -> None:
    """A CSV file holding only a header row: the schema check reads nothing else."""
    path.write_text(",".join(columns) + "\n", encoding="utf-8")


def write_json(path: Path, columns, records: int = 2) -> None:
    """A transactions file whose records all have exactly these keys (every value null)."""
    path.write_text(json.dumps([{c: None for c in columns} for _ in range(records)]))


def write_good_files(folder: Path) -> None:
    """All four source files with exactly the expected columns."""
    write_csv(folder / "customers.csv", CUSTOMERS_COLUMNS)
    write_csv(folder / "accounts.csv", ACCOUNTS_COLUMNS)
    write_json(folder / "transactions.json", TRANSACTIONS_COLUMNS)
    write_csv(folder / "fx_rates.csv", FX_RATES_COLUMNS)


def run_check(folder: Path) -> RunError:
    """Run the check and hand back the error it raises. Fails the test if none is raised."""
    with pytest.raises(RunError) as caught:
        check_schemas(folder)
    return caught.value


@pytest.mark.unit
def test_verify_correct_files_pass_the_schema_check(tmp_path):
    """Verify the schema check passes when all four files have exactly the expected columns.
    Setup | R9"""
    write_good_files(tmp_path)
    check_schemas(tmp_path)  # raises RunError if it wrongly finds a problem


@pytest.mark.unit
def test_verify_column_order_does_not_matter(tmp_path):
    """Verify the schema check passes when a file has the right columns in a different order.
    Setup | R9"""
    write_good_files(tmp_path)
    write_csv(tmp_path / "fx_rates.csv", reversed(FX_RATES_COLUMNS))
    check_schemas(tmp_path)


@pytest.mark.unit
def test_verify_renamed_column_stops_the_run(tmp_path):
    """Verify a renamed column in transactions.json stops the run with schema_mismatch, naming
    the file, the missing column and the unexpected one. BK-001 | R9 | D11"""
    write_good_files(tmp_path)
    renamed = ["txn_amount" if c == "amount" else c for c in TRANSACTIONS_COLUMNS]
    write_json(tmp_path / "transactions.json", renamed)

    error = run_check(tmp_path)

    assert error.code == SCHEMA_MISMATCH
    assert error.message == (
        'transactions.json: column "amount" missing; found unexpected column "txn_amount"'
    ), f"actual message: {error.message!r}"


@pytest.mark.unit
def test_verify_missing_column_stops_the_run(tmp_path):
    """Verify a CSV file with a missing column stops the run with schema_mismatch.
    Setup | R9"""
    write_good_files(tmp_path)
    write_csv(tmp_path / "accounts.csv", [c for c in ACCOUNTS_COLUMNS if c != "status"])

    error = run_check(tmp_path)

    assert error.code == SCHEMA_MISMATCH
    assert error.message == 'accounts.csv: column "status" missing', (
        f"actual message: {error.message!r}"
    )


@pytest.mark.unit
def test_verify_unexpected_column_stops_the_run(tmp_path):
    """Verify a CSV file with an extra column stops the run with schema_mismatch.
    Setup | R9"""
    write_good_files(tmp_path)
    write_csv(tmp_path / "customers.csv", [*CUSTOMERS_COLUMNS, "middle_name"])

    error = run_check(tmp_path)

    assert error.code == SCHEMA_MISMATCH
    assert error.message == 'customers.csv: found unexpected column "middle_name"', (
        f"actual message: {error.message!r}"
    )


@pytest.mark.unit
def test_verify_every_problem_in_a_file_is_listed_in_one_message(tmp_path):
    """Verify the error message lists every missing and unexpected column of the file.
    Setup | R9"""
    write_good_files(tmp_path)
    wrong = [c for c in TRANSACTIONS_COLUMNS if c not in ("amount", "currency")]
    write_json(tmp_path / "transactions.json", [*wrong, "txn_amount", "ccy"])

    error = run_check(tmp_path)

    assert error.code == SCHEMA_MISMATCH
    assert error.message == (
        'transactions.json: columns "amount", "currency" missing; '
        'found unexpected columns "ccy", "txn_amount"'
    ), f"actual message: {error.message!r}"


@pytest.mark.unit
def test_verify_a_column_missing_from_one_json_record_stops_the_run(tmp_path):
    """Verify transactions.json is rejected when only one record lacks a column.
    Setup | R9"""
    write_good_files(tmp_path)
    records = [{c: None for c in TRANSACTIONS_COLUMNS} for _ in range(3)]
    del records[2]["direction"]  # only the last record is short
    (tmp_path / "transactions.json").write_text(json.dumps(records))

    error = run_check(tmp_path)

    assert error.message == 'transactions.json: column "direction" missing', (
        f"actual message: {error.message!r}"
    )


@pytest.mark.unit
def test_verify_missing_source_file_stops_the_run(tmp_path):
    """Verify a source file that is not there stops the run with schema_mismatch.
    Setup | R9"""
    write_good_files(tmp_path)
    (tmp_path / "fx_rates.csv").unlink()

    error = run_check(tmp_path)

    assert error.code == SCHEMA_MISMATCH
    assert error.message == "fx_rates.csv: file not found", f"actual message: {error.message!r}"


@pytest.mark.unit
@pytest.mark.parametrize("content", ['{"transaction_id": "T0000001"}', '"text"', "[1, 2]"])
def test_verify_transactions_that_are_not_a_list_of_records_stop_the_run(tmp_path, content):
    """Verify a transactions.json that is not a JSON array of records stops the run with
    schema_mismatch. Setup | R9"""
    write_good_files(tmp_path)
    (tmp_path / "transactions.json").write_text(content)

    error = run_check(tmp_path)

    assert error.code == SCHEMA_MISMATCH
    assert error.message == "transactions.json: expected a JSON array of records", (
        f"actual message for {content!r}: {error.message!r}"
    )


@pytest.mark.unit
def test_verify_empty_transactions_array_passes_the_schema_check(tmp_path):
    """Verify a transactions.json holding an empty array passes the schema check.
    Setup | R9"""
    write_good_files(tmp_path)
    (tmp_path / "transactions.json").write_text("[]")
    check_schemas(tmp_path)


@pytest.mark.unit
def test_verify_files_are_checked_in_the_agreed_order(tmp_path):
    """Verify that when two files are wrong, the error names the first in the order customers,
    accounts, transactions, fx_rates. Setup | R9"""
    write_good_files(tmp_path)
    write_csv(tmp_path / "fx_rates.csv", ["rate_date", "currency"])
    write_csv(tmp_path / "accounts.csv", ACCOUNTS_COLUMNS[:-1])

    error = run_check(tmp_path)

    assert error.message.startswith("accounts.csv:"), f"actual message: {error.message!r}"
