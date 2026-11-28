"""Unit tests for the CI summary script (scripts/ci_summary.py).

Every test builds a tiny handmade warehouse in a temporary folder, with only the columns the
script reads. The expected text is typed by hand from those rows. Nothing runs the pipeline.

"Setup" where a test docstring has a test case ID means this test has no BK ID: no case in the
workbook (BK-001 to BK-089) matches it. It is a supporting unit test for the script.
"""

from decimal import Decimal
from pathlib import Path

import duckdb
import pytest

from scripts import ci_summary

# ----------------------------------------------------------------------------------------
# The handmade warehouse
# ----------------------------------------------------------------------------------------

# recon_report rows: check_name, source, warehouse, rejected, difference, passed. The values are
# made up; they only need to be easy to find in the printed text.
RECON_ROWS = [
    ("customer_count", "2", "2", "0", "0", True),
    ("account_count", "1", "1", "0", "0", True),
    ("transaction_count", "40000", "3", "2", "39995", False),
    ("total_amount_KES", "1234567.5", "1234567.5", "0", "0", True),
    ("transfer_pairs", "5309", "5299", "0", "10", False),
]
# rejected_records rows: source_file, reason. 1 invalid_amount, then 2 unknown_account, then 1
# unknown_currency, so the printed order must differ from the order they are inserted in.
REJECTED_ROWS = [
    ("transactions.json", "unknown_currency"),
    ("transactions.json", "unknown_account"),
    ("accounts.csv", "unknown_account"),
    ("transactions.json", "invalid_amount"),
]
# How many rows each loaded table gets.
LOADED = {"dim_customer": 2, "dim_account": 1, "fact_transaction": 3}


def make_warehouse(path: Path, recon_rows=RECON_ROWS, rejected_rows=REJECTED_ROWS) -> Path:
    """Write a small DuckDB file at path and return path.

    For example, make_warehouse(tmp_path / "w.duckdb", recon_rows=[]) gives a warehouse whose
    recon_report is empty. The three loaded tables get LOADED rows with one unimportant column.
    """
    with duckdb.connect(str(path)) as db:
        for table, how_many in LOADED.items():
            db.execute(f"CREATE TABLE {table} (id INTEGER)")
            # range(n) in DuckDB produces n rows: 0, 1, ... n-1.
            db.execute(f"INSERT INTO {table} SELECT * FROM range({how_many})")
        db.execute("CREATE TABLE rejected_records (source_file VARCHAR, reason VARCHAR)")
        for row in rejected_rows:
            db.execute("INSERT INTO rejected_records VALUES (?, ?)", list(row))
        # The same column types as the real recon_report.
        db.execute(
            "CREATE TABLE recon_report (check_name VARCHAR, source_value DECIMAL(18, 2), "
            "warehouse_value DECIMAL(18, 2), rejected_value DECIMAL(18, 2), "
            "difference DECIMAL(18, 2), passed BOOLEAN)"
        )
        for row in recon_rows:
            db.execute("INSERT INTO recon_report VALUES (?, ?, ?, ?, ?, ?)", list(row))
    return path


def section_text(tmp_path: Path, section, **rows) -> str:
    """Build a handmade warehouse, run one section function on it and return its text.

    For example, section_text(tmp_path, ci_summary.row_counts_section, recon_rows=[]).
    """
    warehouse = make_warehouse(tmp_path / "warehouse.duckdb", **rows)
    with duckdb.connect(str(warehouse), read_only=True) as db:
        return "\n".join(section(db))  # a section is a list of lines


# ----------------------------------------------------------------------------------------
# Formatting
# ----------------------------------------------------------------------------------------


@pytest.mark.unit
def test_verify_counts_get_thousands_separators_and_amounts_two_decimal_places():
    """Verify a count is shown with thousands separators and no decimals, and an amount with
    exactly 2 decimal places. Setup | none | none"""
    # A count stored as a decimal, as in recon_report.
    assert ci_summary.format_count(Decimal("40316.00")) == "40,316"
    assert ci_summary.format_amount(Decimal("1234567.5")) == "1,234,567.50"
    # A large amount that a float could not hold to the cent stays exact.
    assert ci_summary.format_amount(Decimal("1234567890123456.07")) == "1,234,567,890,123,456.07"


# ----------------------------------------------------------------------------------------
# The sections
# ----------------------------------------------------------------------------------------


@pytest.mark.unit
def test_verify_row_counts_come_from_recon_report_and_the_tables(tmp_path):
    """Verify each row count line shows the source count from recon_report, the rows in the
    table, and the rows rejected for that file. Setup | none | none"""
    text = section_text(tmp_path, ci_summary.row_counts_section)

    # Columns: data, source, loaded, rejected. 3 of the 4 rejected rows are from transactions.json.
    assert "| Customers | 2 | 2 | 0 |" in text, text
    assert "| Accounts | 1 | 1 | 1 |" in text, text
    assert "| Transactions | 40,000 | 3 | 3 |" in text, text


@pytest.mark.unit
def test_verify_rejection_reasons_are_listed_most_frequent_first_with_a_total(tmp_path):
    """Verify the reasons are listed from the most to the least frequent, equal counts in
    alphabetical order, followed by the total. Setup | none | none"""
    text = section_text(tmp_path, ci_summary.rejected_by_reason_section)

    # The last four lines are the table's rows.
    assert text.splitlines()[-4:] == [
        "| unknown_account | 2 |",
        "| invalid_amount | 1 |",  # 1 row each: "invalid" comes before "unknown"
        "| unknown_currency | 1 |",
        "| Total | 4 |",
    ], text


@pytest.mark.unit
def test_verify_no_rejected_rows_gives_a_total_of_zero(tmp_path):
    """Verify an empty rejected_records table gives a total line of 0. Setup | none | none"""
    text = section_text(tmp_path, ci_summary.rejected_by_reason_section, rejected_rows=[])

    assert text.endswith("| Reason | Rows |\n|---|---|\n| Total | 0 |"), text


@pytest.mark.unit
@pytest.mark.parametrize(
    ("check_name", "difference", "passed", "expected"),
    [
        ("transfer_pairs", "10.00", False, "FAILED, expected (planted D12)"),
        ("transfer_pairs", "9.00", False, "FAILED"),
        ("transfer_pairs", "11.00", False, "FAILED"),
        ("transfer_pairs", "-10.00", False, "FAILED"),
        ("transaction_count", "10.00", False, "FAILED"),  # the right number, the wrong check
        ("transfer_pairs", "0.00", True, "passed"),
    ],
    ids=["planted", "one less", "one more", "negative", "another check", "passed"],
)
def test_verify_only_the_planted_transfer_difference_is_labelled_expected(
    check_name, difference, passed, expected
):
    """Verify a failing check is shown as FAILED, and only transfer_pairs with a difference of
    exactly 10 is labelled as expected. Setup | R14 | D12"""
    assert ci_summary.result_text(check_name, Decimal(difference), passed) == expected


@pytest.mark.unit
def test_verify_reconciliation_lists_every_check_by_name_with_formatted_values(tmp_path):
    """Verify every recon_report check is listed in alphabetical order, with totals shown as
    amounts and the others as counts. Setup | none | none"""
    text = section_text(tmp_path, ci_summary.reconciliation_section)

    # [4:] skips the heading, the empty line and the two header lines of the table.
    assert text.splitlines()[4:] == [
        "| account_count | 1 | 1 | 0 | 0 | passed |",
        "| customer_count | 2 | 2 | 0 | 0 | passed |",
        "| total_amount_KES | 1,234,567.50 | 1,234,567.50 | 0.00 | 0.00 | passed |",
        "| transaction_count | 40,000 | 3 | 2 | 39,995 | FAILED |",
        "| transfer_pairs | 5,309 | 5,299 | 0 | 10 | FAILED, expected (planted D12) |",
    ], text


# ----------------------------------------------------------------------------------------
# The command line
# ----------------------------------------------------------------------------------------


@pytest.mark.unit
def test_verify_the_summary_has_three_sections_in_order_and_exit_code_0(tmp_path, capsys):
    """Verify the script prints the three sections in order and exits with 0 even though checks
    FAILED. Setup | none | none"""
    warehouse = make_warehouse(tmp_path / "warehouse.duckdb")

    code = ci_summary.main([str(warehouse)])

    # capsys is built into pytest: it catches what was printed. .out is the normal output.
    printed = capsys.readouterr().out
    headings = [line for line in printed.splitlines() if line.startswith("## ")]
    assert code == 0
    assert headings == [
        "## Row counts",
        "## Rejected rows by reason",
        "## Reconciliation results",
    ], printed
    assert "FAILED" in printed


@pytest.mark.unit
def test_verify_the_same_warehouse_gives_the_same_text_with_no_path(tmp_path, capsys):
    """Verify two runs on the same warehouse print identical text that does not contain the
    folder the file is in. Setup | none | none"""
    warehouse = make_warehouse(tmp_path / "warehouse.duckdb")

    ci_summary.main([str(warehouse)])
    first = capsys.readouterr().out  # reading also empties what was caught so far
    ci_summary.main([str(warehouse)])
    second = capsys.readouterr().out

    assert first and first == second
    assert tmp_path.name not in first, first


@pytest.mark.unit
def test_verify_a_warehouse_from_a_stopped_run_is_still_summarised(tmp_path, capsys):
    """Verify empty recon_report and rejected_records tables give "not available" and "No
    checks" instead of an error. Setup | none | none"""
    warehouse = make_warehouse(tmp_path / "warehouse.duckdb", recon_rows=[], rejected_rows=[])

    code = ci_summary.main([str(warehouse)])

    printed = capsys.readouterr().out
    assert code == 0
    assert "| Transactions | not available | 3 | 0 |" in printed, printed
    assert "No checks: recon_report is empty." in printed, printed


def assert_one_error_line(code: int, printed: str, wanted: str) -> None:
    """Insist on exit code 2 and exactly one printed line that contains `wanted`."""
    lines = printed.strip().splitlines()
    assert code == 2, printed
    assert len(lines) == 1 and wanted in lines[0], printed


@pytest.mark.unit
def test_verify_a_missing_warehouse_file_exits_with_2_and_is_not_created(tmp_path, capsys):
    """Verify a path with no file gives one line, exit code 2, and no new file.
    Setup | none | none"""
    missing = tmp_path / "no_such.duckdb"

    code = ci_summary.main([str(missing)])

    assert_one_error_line(code, capsys.readouterr().out, "the warehouse file does not exist")
    assert not missing.exists()


@pytest.mark.unit
def test_verify_a_file_that_is_not_a_database_exits_with_2(tmp_path, capsys):
    """Verify a text file gives one line and exit code 2. Setup | none | none"""
    broken = tmp_path / "broken.duckdb"
    broken.write_text("this is not a database", encoding="utf-8")

    code = ci_summary.main([str(broken)])

    assert_one_error_line(code, capsys.readouterr().out, "the warehouse file cannot be opened")


@pytest.mark.unit
@pytest.mark.parametrize(
    ("damage", "wanted"),
    [
        ("DROP TABLE recon_report", "recon_report"),
        ("DROP TABLE fact_transaction", "fact_transaction"),
        ("ALTER TABLE rejected_records DROP COLUMN reason", "reason"),
        ("ALTER TABLE recon_report DROP COLUMN difference", "difference"),
    ],
    ids=["no recon_report", "no fact_transaction", "no reason column", "no difference column"],
)
def test_verify_a_missing_table_or_column_exits_with_2_and_names_it(
    tmp_path, capsys, damage, wanted
):
    """Verify a missing table or column gives one line that names it, and exit code 2.
    Setup | none | none"""
    warehouse = make_warehouse(tmp_path / "warehouse.duckdb")
    with duckdb.connect(str(warehouse)) as db:
        db.execute(damage)  # remove one thing the script needs

    code = ci_summary.main([str(warehouse)])

    assert_one_error_line(code, capsys.readouterr().out, wanted)
