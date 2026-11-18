"""Step 1: check that each source file has exactly the expected columns (BR-01).

This runs before every other step and reads nothing but the column names. Why first: if a
source team renames or drops a column, every later step would read wrong or empty values and
load garbage that looks plausible. Stopping straight away, with a message that names the file
and the column, is cheaper and safer than finding the damage in the warehouse afterwards.

Only the names matter, not the order, because a reordered export is still the same data.
"""

import csv
import json
from pathlib import Path

from pipeline.result import SCHEMA_MISMATCH, RunError

# The expected columns of each source file, copied from section 1 of docs/03-data-dictionary.md.
# They are written out here (not read from the docs) so the check is explicit and testable.
CUSTOMERS_COLUMNS = (
    "customer_id",
    "first_name",
    "last_name",
    "date_of_birth",
    "national_id",
    "phone",
    "email",
    "address",
    "city",
    "kyc_status",
    "updated_at",
)
ACCOUNTS_COLUMNS = (
    "account_id",
    "customer_id",
    "account_type",
    "currency",
    "opened_date",
    "closed_date",
    "status",
    "opening_balance",
)
TRANSACTIONS_COLUMNS = (
    "transaction_id",
    "account_id",
    "txn_type",
    "direction",
    "amount",
    "currency",
    "posted_at",
    "status",
    "reverses_transaction_id",
    "counterparty_account_id",
    "reference",
)
FX_RATES_COLUMNS = ("rate_date", "currency", "rate_to_kes")


def _quote_all(names: list[str]) -> str:
    """Format names for a message: "amount" or "amount", "currency"."""
    return ", ".join(f'"{name}"' for name in names)


def _describe(file_name: str, missing: list[str], unexpected: list[str]) -> str | None:
    """Build the error message for one file, or return None when the file is correct.

    Both lists go into one message, so one run tells the person everything that is wrong with
    the file instead of making them fix one column at a time. The wording follows the example
    in section 5 of the data dictionary:
    transactions.json: column "amount" missing; found unexpected column "txn_amount"
    """
    parts = []
    if missing:
        noun = "column" if len(missing) == 1 else "columns"
        parts.append(f"{noun} {_quote_all(missing)} missing")
    if unexpected:
        noun = "column" if len(unexpected) == 1 else "columns"
        parts.append(f"found unexpected {noun} {_quote_all(unexpected)}")
    if not parts:
        return None
    return f"{file_name}: " + "; ".join(parts)


def _check_csv(path: Path, expected: tuple[str, ...]) -> str | None:
    """Compare a CSV file's header row with the expected names. Reads the first line only."""
    # utf-8-sig drops the invisible byte-order mark that Excel adds to the start of a CSV;
    # without it the first column name would look different from what is expected.
    with path.open(newline="", encoding="utf-8-sig") as handle:
        header = next(csv.reader(handle), [])  # an empty file has no header: every column missing
    # Expected order is kept for "missing" so the message reads like the data dictionary;
    # "unexpected" is sorted so the message is the same on every run.
    missing = [name for name in expected if name not in header]
    unexpected = sorted(name for name in header if name not in expected)
    return _describe(path.name, missing, unexpected)


def _check_json(path: Path, expected: tuple[str, ...]) -> str | None:
    """Compare the keys of the records in a JSON array with the expected names.

    A JSON file has no header, so the check looks at the records instead: a column is missing
    if any record lacks that key, and unexpected if any record has a key that is not expected.
    Optional fields are present as null in the export, so their keys always exist.
    """
    with path.open(encoding="utf-8") as handle:
        records = json.load(handle)

    # The export must be an array of objects. Anything else (a single object, a string, an
    # array of numbers) cannot be compared column by column, so it is a layout change too.
    if not isinstance(records, list) or not all(isinstance(r, dict) for r in records):
        return f"{path.name}: expected a JSON array of records"

    if not records:
        return None  # an empty array has no records to compare, so there is nothing to report

    all_keys = set()  # keys seen in at least one record
    common_keys = set(records[0])  # keys present in every record so far
    for record in records:
        all_keys |= set(record)
        common_keys &= set(record)

    missing = [name for name in expected if name not in common_keys]
    unexpected = sorted(all_keys - set(expected))
    return _describe(path.name, missing, unexpected)


def check_schemas(input_dir: Path) -> None:
    """Check the four source files in `input_dir`. Raise RunError(schema_mismatch) on the first
    file with a problem; return nothing when all four are correct.
    """
    # Fixed order, as agreed: customers, accounts, transactions, fx rates. Stopping at the first
    # bad file keeps the error message to one file, which is what the data dictionary shows.
    checks = (
        ("customers.csv", _check_csv, CUSTOMERS_COLUMNS),
        ("accounts.csv", _check_csv, ACCOUNTS_COLUMNS),
        ("transactions.json", _check_json, TRANSACTIONS_COLUMNS),
        ("fx_rates.csv", _check_csv, FX_RATES_COLUMNS),
    )
    for file_name, check, expected in checks:
        path = input_dir / file_name
        # A file that is not there at all is also a schema problem: the run cannot go on, and
        # the message should name the file instead of showing a Python traceback.
        if not path.is_file():
            raise RunError(SCHEMA_MISMATCH, f"{file_name}: file not found")
        message = check(path, expected)
        if message is not None:
            raise RunError(SCHEMA_MISMATCH, message)
