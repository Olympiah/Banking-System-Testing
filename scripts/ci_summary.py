"""CI summary: read a warehouse with SQL and print a short Markdown report.

Run from the repo folder: python -m scripts.ci_summary <path to a warehouse file>
For example: python -m scripts.ci_summary data/main/warehouse.duckdb

It prints three sections: row counts, rejected rows by reason, and the reconciliation results.
It writes no file; the CI workflow decides where the printed text goes. The same warehouse always
gives the same text: the rows are in a fixed order and nothing about the time or place is shown.

Exit code: 0 when the summary was printed, 2 when the warehouse cannot be read (missing file, a
file that cannot be opened, or a missing table or column). A FAILED reconciliation check does not
change the exit code: the quality gate is the test results, not this script.
"""

import argparse  # reads what is typed after the command
import sys
from decimal import Decimal  # exact numbers: money is never a float
from pathlib import Path

import duckdb  # the database library the pipeline uses

# The rows of the first section: the label, the recon_report check that holds the source file's
# row count, the warehouse table the rows are loaded into, and the source file's name as it is
# written in rejected_records.source_file.
SOURCES = (
    ("Customers", "customer_count", "dim_customer", "customers.csv"),
    ("Accounts", "account_count", "dim_account", "accounts.csv"),
    ("Transactions", "transaction_count", "fact_transaction", "transactions.json"),
)

# recon_report checks whose names start like this hold amounts of money; all others hold counts.
AMOUNT_PREFIX = "total_amount_"

# The planted defect D12 (docs/05-defect-catalogue.md) is 10 transfer debits with no matching
# credit, so in the main dataset transfer_pairs fails with a difference of exactly 10. Only that
# exact failure is labelled as expected; any other difference is a break nobody planned.
PLANTED_CHECK = "transfer_pairs"
PLANTED_DIFFERENCE = Decimal(10)
PLANTED_LABEL = "expected (planted D12)"


# ----------------------------------------------------------------------------------------
# Formatting
# ----------------------------------------------------------------------------------------


def format_count(value: int | Decimal) -> str:
    """A count with thousands separators and no decimal places. For example 40316 -> "40,316".

    recon_report stores counts as decimals, so Decimal("10.00") comes in and "10" goes out.
    """
    # int() turns Decimal("10.00") into 10. The "," in the format adds the thousands separators.
    return f"{int(value):,}"


def format_amount(value: Decimal) -> str:
    """An amount of money with 2 decimal places. For example Decimal("1234.5") -> "1,234.50".

    Decimal formats itself exactly: the value is never turned into a float.
    """
    return f"{value:,.2f}"


def markdown_table(headers: list[str], rows: list[list[str]]) -> list[str]:
    """The lines of a Markdown table. For example (["a"], [["1"]]) -> ["| a |", "|---|", "| 1 |"]."""
    lines = [f"| {' | '.join(headers)} |", f"|{'---|' * len(headers)}"]
    lines += [f"| {' | '.join(row)} |" for row in rows]  # one line per row
    return lines


# ----------------------------------------------------------------------------------------
# The three sections
# ----------------------------------------------------------------------------------------


def row_counts_section(db: duckdb.DuckDBPyConnection) -> list[str]:
    """Section 1: source, loaded and rejected rows for customers, accounts and transactions.

    Source comes from recon_report (the pipeline counted the file's rows). Loaded is counted in
    the warehouse table, and rejected in rejected_records.
    """
    rows = []
    for label, check_name, table, source_file in SOURCES:
        # The ? is filled with check_name. fetchone() gives one row as a tuple, or None.
        source = db.execute(
            "SELECT source_value FROM recon_report WHERE check_name = ?", [check_name]
        ).fetchone()
        # A table name cannot be a ?, so it is put into the text. It comes from SOURCES above,
        # never from outside. COUNT(*) always returns exactly one row; [0] takes the number.
        loaded = db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        rejected = db.execute(
            "SELECT COUNT(*) FROM rejected_records WHERE source_file = ?", [source_file]
        ).fetchone()[0]
        rows.append(
            [
                label,
                # None: recon_report has no such row, as after a run that stopped.
                format_count(source[0]) if source else "not available",
                format_count(loaded),
                format_count(rejected),
            ]
        )
    return ["## Row counts", "", *markdown_table(["Data", "Source", "Loaded", "Rejected"], rows)]


def rejected_by_reason_section(db: duckdb.DuckDBPyConnection) -> list[str]:
    """Section 2: how many rows were rejected for each reason code, most frequent first."""
    # GROUP BY makes one result row per reason. ORDER BY the count, largest first; reasons with
    # the same count are in alphabetical order, so the order never changes between runs.
    counts = db.execute(
        "SELECT reason, COUNT(*) AS how_many FROM rejected_records "
        "GROUP BY reason ORDER BY how_many DESC, reason"
    ).fetchall()  # for example [("invalid_amount", 20), ...]
    rows = [[reason, format_count(how_many)] for reason, how_many in counts]
    total = sum(how_many for _reason, how_many in counts)  # 0 when nothing was rejected
    rows.append(["Total", format_count(total)])
    return ["## Rejected rows by reason", "", *markdown_table(["Reason", "Rows"], rows)]


def result_text(check_name: str, difference: Decimal, passed: bool) -> str:
    """What the "passed" column shows for one check.

    For example ("transfer_pairs", Decimal("10.00"), False) -> "FAILED, expected (planted D12)",
    and ("transfer_pairs", Decimal("11.00"), False) -> "FAILED".
    """
    if passed:
        return "passed"
    # Both must be true: it is the planted check, and the difference is exactly the planted one.
    if check_name == PLANTED_CHECK and difference == PLANTED_DIFFERENCE:
        return f"FAILED, {PLANTED_LABEL}"
    return "FAILED"


def reconciliation_section(db: duckdb.DuckDBPyConnection) -> list[str]:
    """Section 3: every recon_report check, in alphabetical order of its name."""
    checks = db.execute(
        "SELECT check_name, source_value, warehouse_value, rejected_value, difference, passed "
        "FROM recon_report ORDER BY check_name"  # a table has no order of its own
    ).fetchall()
    if not checks:
        # A run that stopped leaves recon_report empty. Say so instead of an empty table.
        return ["## Reconciliation results", "", "No checks: recon_report is empty."]
    rows = []
    for check_name, source, warehouse, rejected, difference, passed in checks:
        # The four numbers arrive as Decimal. Totals are money; everything else is a count.
        show = format_amount if check_name.startswith(AMOUNT_PREFIX) else format_count
        numbers = [show(value) for value in (source, warehouse, rejected, difference)]
        rows.append([check_name, *numbers, result_text(check_name, difference, passed)])
    headers = [
        "check_name",
        "source_value",
        "warehouse_value",
        "rejected_value",
        "difference",
        "passed",
    ]
    return ["## Reconciliation results", "", *markdown_table(headers, rows)]


def build_summary(db: duckdb.DuckDBPyConnection) -> str:
    """The whole summary as Markdown text: the three sections with an empty line between them."""
    sections = (row_counts_section(db), rejected_by_reason_section(db), reconciliation_section(db))
    # "\n".join puts each line of a section on its own line; "\n\n" leaves a gap between sections.
    return "\n\n".join("\n".join(lines) for lines in sections)


# ----------------------------------------------------------------------------------------
# The command line
# ----------------------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    """Print the summary of the warehouse named on the command line. Returns the exit code.

    argv holds what is typed after the command, for example ["data/main/warehouse.duckdb"].
    None (the normal command line) makes argparse read it itself.
    """
    parser = argparse.ArgumentParser(description="Summarise a warehouse as Markdown.")
    parser.add_argument("warehouse", type=Path, help="the DuckDB file to read")
    args = parser.parse_args(argv)

    # Checked first, to give a plain message instead of DuckDB's own.
    if not args.warehouse.is_file():
        print("ci_summary: the warehouse file does not exist")
        return 2
    try:
        # read_only: this script only looks. "with" closes the file when the block ends. The
        # whole text is built before anything is printed, so an error never leaves half a report.
        with duckdb.connect(str(args.warehouse), read_only=True) as db:
            summary = build_summary(db)
    except duckdb.IOException:
        # The file is there but is not a database, or another program holds it open. DuckDB's own
        # message contains the file's path, so it is not repeated.
        print("ci_summary: the warehouse file cannot be opened")
        return 2
    except duckdb.Error as error:  # any other database error, such as a missing table or column
        # The first line says what is missing, for example "Catalog Error: Table with name
        # recon_report does not exist!". The lines after it are hints.
        print(f"ci_summary: the warehouse cannot be read: {str(error).splitlines()[0]}")
        return 2
    print(summary)
    return 0


if __name__ == "__main__":
    sys.exit(main())
