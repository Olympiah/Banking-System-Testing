"""Run-stop scenarios: the runs that must stop and load nothing (BK-001, 002, 039, 071 to 073).

schema_run, missing_rate_run and threshold_run (tests/conftest.py) each call run() once on a
generated scenario and hand back the result and the warehouse file. The error codes, messages and
table names below are typed in from docs/03-data-dictionary.md (sections 2 and 5) and the test
case workbook, not imported from the pipeline, so the pipeline is never used to check itself.

Every test first proves that the run really stopped with the right error code. Only then does it
read the message or count tables, so an empty table cannot pass because nothing ran.
"""

import json

import duckdb
import pytest

# The six warehouse tables (data dictionary, section 2).
TABLE_NAMES = [
    "dim_customer",
    "dim_account",
    "fact_transaction",
    "daily_balance",
    "rejected_records",
    "recon_report",
]


def _assert_stopped(pipeline_run, code):
    """Fail unless the run stopped with this error code, for example "schema_mismatch".

    pipeline_run is what a fixture such as schema_run returns; .result is what run() reported.
    """
    result = pipeline_run.result
    # status is "stopped" or "completed". A completed run has no error to read, so check it first.
    assert result.status == "stopped", (
        f"the run should have stopped with {code} but its status is {result.status!r}; "
        f"rows loaded: {result.rows_loaded}"
    )
    # error.code is the reason for the stop. A stop for any other reason is a failure too.
    assert result.error.code == code, f"expected error code {code}, got: {result.error}"


def _table_counts(warehouse):
    """Count the rows of the six tables in the DuckDB file `warehouse`.

    Returns (counts, sample). counts is {table: number of rows}, with None for a table that is
    not in the file, for example {"dim_customer": 0, ..., "recon_report": None}. sample is a list
    of up to 10 (table, row) pairs from tables that hold rows, to print when a test fails.
    """
    counts = {}
    sample = []
    # read_only: a test only looks. "with" closes the file again when the block ends.
    with duckdb.connect(str(warehouse), read_only=True) as db:
        # SHOW TABLES returns one row per table in the file; row[0] is the table's name.
        present = {row[0] for row in db.execute("SHOW TABLES").fetchall()}
        for table in TABLE_NAMES:
            if table not in present:
                counts[table] = None  # absent: there is nothing to count
                continue
            # count(*) comes back as one row holding one number, hence fetchone()[0].
            counts[table] = db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
            # LIMIT 10 keeps the failure message short. An empty table adds nothing to sample.
            rows = db.execute(f"SELECT * FROM {table} LIMIT 10").fetchall()
            sample.extend((table, row) for row in rows)
    return counts, sample[:10]  # [:10] keeps at most 10 rows across all the tables


@pytest.mark.scenario
def test_verify_the_run_stops_with_schema_mismatch_when_a_column_is_renamed(schema_run):
    """Verify the run stops with schema_mismatch when a column in transactions.json is renamed.
    BK-001 | R9 | D11"""
    _assert_stopped(schema_run, "schema_mismatch")

    message = schema_run.result.error.message  # the text after the code
    # The three things the message must say, worded as in the data dictionary's example.
    # Looking for the bare word "amount" would prove nothing: "txn_amount" contains it.
    expected_parts = [
        "transactions.json",  # the file
        'column "amount" missing',  # the column that should be there
        'unexpected column "txn_amount"',  # the column found instead
    ]
    # Keep only the parts that are not in the message; an empty list means all three are there.
    missing = [part for part in expected_parts if part not in message]
    assert not missing, f"not found in the message: {missing}; message: {message!r}"


@pytest.mark.scenario
def test_verify_no_table_is_loaded_when_the_run_stops_on_a_schema_error(schema_run):
    """Verify no warehouse table is loaded when the run stops on a schema error.
    BK-002 | R1 | D11"""
    _assert_stopped(schema_run, "schema_mismatch")  # proof that there was a stopped run

    counts, sample = _table_counts(schema_run.warehouse)
    assert len(counts) == 6, f"expected to examine six tables, examined: {counts}"
    # This case allows a table to be empty (0) or absent (None); anything else was loaded.
    loaded = {table: count for table, count in counts.items() if count not in (0, None)}
    assert not loaded, f"tables with rows after the stop: {loaded}; first rows: {sample}"


@pytest.mark.scenario
def test_verify_the_run_stops_with_missing_fx_rate_when_a_weekday_rate_is_missing(
    missing_rate_run,
):
    """Verify the run stops with missing_fx_rate when a weekday rate is missing.
    BK-039 | R4 | D9"""
    _assert_stopped(missing_rate_run, "missing_fx_rate")

    # The generator's own record of what it removed, next to the four source files.
    manifest_path = missing_rate_run.input_dir / "defect_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    planted = [entry for entry in manifest["entries"] if entry["id"] == "D9"]
    # Exactly one rate row is removed. With none, there would be nothing to look for.
    assert len(planted) == 1, f"expected one D9 entry in the manifest, found: {planted}"
    # record_id is "currency|date", for example "EUR|2026-02-02"; split("|") gives the two parts.
    currency, day = planted[0]["record_id"].split("|")

    message = missing_rate_run.result.error.message
    missing = [part for part in (currency, day) if part not in message]
    assert not missing, f"not found in the message: {missing}; message: {message!r}"

    counts, sample = _table_counts(missing_rate_run.warehouse)
    assert len(counts) == 6, f"expected to examine six tables, examined: {counts}"
    # This case asks for 0 rows in every table, so an absent table (None) is listed as well.
    not_empty = {table: count for table, count in counts.items() if count != 0}
    assert not not_empty, f"tables without 0 rows: {not_empty}; first rows: {sample}"


@pytest.mark.scenario
def test_verify_the_run_stops_when_more_than_5_percent_of_a_file_is_rejected(threshold_run):
    """Verify the run stops when more than 5% of a source file's rows are rejected.
    BK-071 | R1 | D13"""
    # This case is only about stopping with the right code, which the helper checks in full.
    _assert_stopped(threshold_run, "rejection_threshold_exceeded")


@pytest.mark.scenario
def test_verify_no_data_is_loaded_when_the_rejection_threshold_stops_the_run(threshold_run):
    """Verify no data is loaded when the rejection threshold stops the run.
    BK-072 | R1 | D13"""
    _assert_stopped(threshold_run, "rejection_threshold_exceeded")  # proof of a stopped run

    counts, sample = _table_counts(threshold_run.warehouse)
    assert len(counts) == 6, f"expected to examine six tables, examined: {counts}"
    # Every table must hold 0 rows: no half-loaded day.
    not_empty = {table: count for table, count in counts.items() if count != 0}
    assert not not_empty, f"tables without 0 rows: {not_empty}; first rows: {sample}"


@pytest.mark.scenario
def test_verify_the_threshold_message_names_the_file_percentage_and_threshold(threshold_run):
    """Verify the threshold error message names the file, the percentage and the threshold.
    BK-073 | R9 | D13"""
    _assert_stopped(threshold_run, "rejection_threshold_exceeded")

    message = threshold_run.result.error.message
    # From the example in the data dictionary: 36 of the 450 transactions are bad, which is 8.0%.
    expected_parts = [
        "transactions.json",  # the file
        "8.0%",  # the percentage rejected
        "36 of 450",  # the rejected and total counts
        "threshold is 5%",  # the limit that was passed
    ]
    missing = [part for part in expected_parts if part not in message]
    assert not missing, f"not found in the message: {missing}; message: {message!r}"
