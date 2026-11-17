"""Write the four source files and the defect manifest. Columns and header names follow
docs/03-data-dictionary.md.

Rows arrive as Python dicts holding real types (dates, Decimals). This file turns them into text
in the exact formats the data dictionary specifies: ISO dates and timestamps, exact decimals,
UTF-8 with no BOM and LF line endings (so the files are identical on Windows and Linux).
"""

import csv
import json
from collections import Counter
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from generator import config

# Column order for each file. The names must match the data dictionary exactly, because the
# pipeline's schema check (BR-01) compares them. The "fmt: skip" keeps these lists on few lines.
CUSTOMER_COLUMNS = [
    "customer_id", "first_name", "last_name", "date_of_birth", "national_id", "phone", "email",
    "address", "city", "kyc_status", "updated_at",
]  # fmt: skip
ACCOUNT_COLUMNS = [
    "account_id", "customer_id", "account_type", "currency", "opened_date", "closed_date",
    "status", "opening_balance",
]  # fmt: skip
TRANSACTION_COLUMNS = [
    "transaction_id", "account_id", "txn_type", "direction", "amount", "currency", "posted_at",
    "status", "reverses_transaction_id", "counterparty_account_id", "reference",
]  # fmt: skip
FX_RATE_COLUMNS = ["rate_date", "currency", "rate_to_kes"]


def _text(value) -> str:
    """A value as it appears in a CSV cell. Empty for None; dates and timestamps in ISO format."""
    if value is None:
        return ""
    # datetime must be checked before date, because a datetime is also a date.
    if isinstance(value, datetime):
        return value.isoformat(timespec="seconds")  # 2026-01-01T03:00:11, no zone marker (UTC)
    if isinstance(value, date):
        return value.isoformat()  # 2026-01-01
    return str(value)  # a Decimal prints exactly, e.g. 1250.50; text (such as D10 dates) as is


def _write_csv(path: Path, columns: list[str], rows: list[dict]) -> None:
    # newline="" plus lineterminator="\n" gives LF endings on every operating system.
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(columns)  # header row
        for row in rows:
            writer.writerow([_text(row[column]) for column in columns])


def _json_value(value) -> str:
    """A value as JSON. A Decimal amount is written as a number with exactly 2 decimals."""
    if value is None:
        return "null"
    if isinstance(value, Decimal):
        # Guard: an amount that is not 2 decimals would be a generator bug, so stop loudly.
        assert value.as_tuple().exponent == -2, f"Amount must have 2 decimals: {value!r}"
        return str(value)  # written bare, so JSON sees a number: 1250.50
    if isinstance(value, datetime):
        return json.dumps(value.isoformat(timespec="seconds"))
    # Text goes through json.dumps for correct quoting and escaping. This is also how a D10
    # amount like "1,250.00" is written: as a JSON string, not a number.
    return json.dumps(value, ensure_ascii=False)


def _write_json_array(path: Path, columns: list[str], rows: list[dict]) -> None:
    """One record per line. json cannot write a Decimal as a number, so records are built here."""
    # Why not just json.dump(rows)? The json module cannot output a Decimal as a number. It would
    # need a float (which breaks the money rule) or a string (which would look like D10 on every
    # row). So each record is assembled by hand, using json.dumps only for keys and text values.
    records = [
        "  {" + ", ".join(f"{json.dumps(c)}: {_json_value(row[c])}" for c in columns) + "}"
        for row in rows
    ]
    with path.open("w", encoding="utf-8", newline="\n") as f:
        f.write("[\n" + ",\n".join(records) + "\n]\n")  # a JSON array, one record per line


def write_source_files(
    out_dir: Path,
    customers: list[dict],
    accounts: list[dict],
    transactions: list[dict],
    fx_rates: list[dict],
    transaction_columns: list[str] | None = None,
) -> None:
    # transaction_columns is only given for D11, where a column has a different name.
    out_dir.mkdir(parents=True, exist_ok=True)
    _write_csv(out_dir / "customers.csv", CUSTOMER_COLUMNS, customers)
    _write_csv(out_dir / "accounts.csv", ACCOUNT_COLUMNS, accounts)
    _write_csv(out_dir / "fx_rates.csv", FX_RATE_COLUMNS, fx_rates)
    _write_json_array(
        out_dir / "transactions.json", transaction_columns or TRANSACTION_COLUMNS, transactions
    )


SOURCE_FILES = ["customers.csv", "accounts.csv", "transactions.json", "fx_rates.csv"]


def _manifest_order(entry: dict) -> tuple:
    # By id, then file, then record_id. IDs sort by number (D2 before D10), not as text. The
    # detail is the last tie-breaker, for entries that share all of those (E3: a customer who
    # moved twice), so the order never depends on how the entries were built.
    return (
        entry["id"][0],
        int(entry["id"][1:]),
        entry["file"],
        entry["record_id"],
        entry["detail"],
    )


def write_manifest(out_dir: Path, scenario_name: str, planted: list[dict]) -> None:
    """Write data/<scenario>/defect_manifest.json: exactly what was planted, and where.

    The detection rate is worked out from this file, and tests look planted rows up in it.
    Nothing in it changes from run to run: no dates or timestamps, entries in a fixed order.
    """
    entries = sorted(planted, key=_manifest_order)
    per_id = Counter(entry["id"] for entry in entries)
    rejected = Counter(entry["file"] for entry in entries if entry["expected_reason"] is not None)
    manifest = {
        "scenario": scenario_name,
        "seed": config.SEED,
        "summary": {
            "entries_per_id": {
                i: per_id[i] for i in sorted(per_id, key=lambda i: (i[0], int(i[1:])))
            },
            # How many rows of each source file the pipeline should reject (entries with a reason).
            "expected_rejected": {name: rejected[name] for name in SOURCE_FILES},
        },
        # Each entry is rebuilt with its fields in a fixed order.
        "entries": [
            {
                key: entry[key]
                for key in ("id", "kind", "file", "record_id", "expected_reason", "detail")
            }
            for entry in entries
        ],
    }
    with (out_dir / "defect_manifest.json").open("w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n")
