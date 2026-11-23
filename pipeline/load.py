"""The load: write the six warehouse tables into one DuckDB file, all or nothing.

This is the last step of a run so nothing has touched the warehouse yet.
Here the lists are shaped into the six tables of
docs/03-data-dictionary.md (section 2) and written in ONE database transaction:

- If every insert works, the transaction is committed and all six tables change together.
- If anything fails halfway, the transaction is rolled back and the warehouse file is exactly as
  it was before the run. There is never a warehouse with some tables from tonight and some from
  last night.

A run that stops (schema_mismatch, missing_fx_rate, rejection_threshold_exceeded) still goes
through here with six empty lists, so all six tables exist and are empty. That is deliberate:
a stopped run must not leave last night's data behind for someone to mistake for tonight's.

Starting fresh: inside the same transaction every table is dropped and created again, so a
second run on the same file replaces the contents instead of adding to them.

Two faults live here, because this is the step they break:
- F7 stores amount and amount_kes as DOUBLE (a float) instead of DECIMAL(18, 2).
- F9 keeps only the latest version of each customer instead of the full history.
"""

import tempfile
from datetime import date, timedelta
from pathlib import Path

import duckdb
import polars as pl

from pipeline.business_date import eat_business_date
from pipeline.config import Config

# ----------------------------------------------------------------------------------------
# The six tables (docs/03-data-dictionary.md, section 2)
# ----------------------------------------------------------------------------------------

# Each column type is written once: the DuckDB type used in CREATE TABLE, and the matching
# Polars type used to build the data before it is inserted. Money is DECIMAL, never DOUBLE.
TEXT = ("VARCHAR", pl.String)
INTEGER = ("INTEGER", pl.Int64)
DATE = ("DATE", pl.Date)
TIMESTAMP = ("TIMESTAMP", pl.Datetime("us"))
BOOLEAN = ("BOOLEAN", pl.Boolean)
MONEY = ("DECIMAL(18, 2)", pl.Decimal(18, 2))  # amounts: 2 decimal places
RATE = ("DECIMAL(12, 4)", pl.Decimal(12, 4))  # exchange rates: 4 decimal places
DOUBLE = ("DOUBLE", pl.Float64)  # F7 only: the table gets a float column

# table name -> list of (column, type, required). "required" is the dictionary's "Required: Yes"
# column; it becomes NOT NULL. There is no PRIMARY KEY, UNIQUE or FOREIGN KEY on purpose: with
# F1 on, a duplicate transaction ID must still load so that a test can catch it. Uniqueness and
# orphan rows are for the tests to judge, not for the database to hide by refusing the load.
TABLES = {
    "dim_customer": [
        ("customer_key", INTEGER, True),
        ("customer_id", TEXT, True),
        ("full_name", TEXT, True),
        ("national_id_masked", TEXT, True),
        ("phone_masked", TEXT, True),
        ("email_masked", TEXT, True),
        ("city", TEXT, True),
        ("kyc_status", TEXT, True),
        ("valid_from", DATE, True),
        ("valid_to", DATE, True),
        ("is_current", BOOLEAN, True),
    ],
    "dim_account": [
        ("account_id", TEXT, True),
        ("customer_id", TEXT, True),
        ("account_type", TEXT, True),
        ("currency", TEXT, True),
        ("opened_date", DATE, True),
        ("closed_date", DATE, False),  # empty while the account is open
        ("status", TEXT, True),
    ],
    "fact_transaction": [
        ("transaction_id", TEXT, True),
        ("account_id", TEXT, True),
        ("posted_at_utc", TIMESTAMP, True),
        ("business_date", DATE, True),
        ("txn_type", TEXT, True),
        ("direction", TEXT, True),
        ("amount", MONEY, True),
        ("currency", TEXT, True),
        ("fx_rate", RATE, True),
        ("fx_rate_date", DATE, True),
        ("amount_kes", MONEY, True),
        ("status", TEXT, True),
        ("reverses_transaction_id", TEXT, False),
        ("counterparty_account_id", TEXT, False),
    ],
    "daily_balance": [
        ("account_id", TEXT, True),
        ("balance_date", DATE, True),
        ("opening_balance", MONEY, True),
        ("total_credits", MONEY, True),
        ("total_debits", MONEY, True),
        ("closing_balance", MONEY, True),
        ("currency", TEXT, True),
        ("fx_rate", RATE, True),
        ("closing_balance_kes", MONEY, True),
    ],
    "rejected_records": [
        ("source_file", TEXT, True),
        ("record_id", TEXT, True),
        ("reason", TEXT, True),
        ("raw_record", TEXT, True),
    ],
    "recon_report": [
        ("check_name", TEXT, True),
        ("source_value", MONEY, True),
        ("warehouse_value", MONEY, True),
        ("rejected_value", MONEY, True),
        ("difference", MONEY, True),
        ("passed", BOOLEAN, True),
    ],
}

# F7: the money columns that become DOUBLE when the fault is on (table, column).
F7_COLUMNS = {("fact_transaction", "amount"), ("fact_transaction", "amount_kes")}

# The end date of a customer's current version (data dictionary, dim_customer.valid_to).
OPEN_ENDED = date(9999, 12, 31)


def columns_of(table: str, config: Config) -> list[tuple[str, tuple, bool]]:
    """The columns of one table, with the F7 change applied when that fault is on.

    Normally this is just TABLES[table]. With F7 on, amount and amount_kes swap their DECIMAL
    type for DOUBLE: nothing else about the table changes, so the run still completes and the
    only sign is the column type (and float noise in sums).
    """
    return [
        (name, DOUBLE if config.fault_on("F7") and (table, name) in F7_COLUMNS else kind, required)
        for name, kind, required in TABLES[table]
    ]


# ----------------------------------------------------------------------------------------
# Shaping the rows into table rows
# ----------------------------------------------------------------------------------------


def build_dim_customer(customers: list[dict], config: Config) -> list[dict]:
    """The dim_customer rows: one row per version of a customer, with its validity dates (BR-18).

    `customers` are the masked rows from step 6 (one row per version, still with the cleaned
    `updated_at` datetime). Example with Amina's two versions, updated 2026-03-01 and
    2026-03-13 22:15 UTC (which is 14 March in EAT):

        key 1  Nairobi  valid_from 2026-03-01  valid_to 2026-03-13  is_current False
        key 2  Mombasa  valid_from 2026-03-14  valid_to 9999-12-31  is_current True

    With fault F9 on, only the latest version of each customer is kept, so the history is lost.
    """
    # customer_id first, then updated_at, so each customer's versions are together and oldest
    # first. This order is also what decides customer_key (DL-044): 1, 2, 3, and so on.
    ordered = sorted(customers, key=lambda row: (row["customer_id"], row["updated_at"]))

    if config.fault_on("F9"):
        # F9: keep the latest version only. Because the rows are in order, the last row seen for
        # each customer_id is its latest version; a dict keeps one entry per customer_id and a
        # later row replaces an earlier one. Its own valid_from, 9999-12-31 and is_current True
        # follow from the same rules below, since it is now the only version.
        ordered = list({row["customer_id"]: row for row in ordered}.values())

    rows = []
    for position, row in enumerate(ordered):
        # The next row in the list is this customer's next version only if it has the same
        # customer_id; otherwise (or at the end of the list) this is the current version.
        following = ordered[position + 1] if position + 1 < len(ordered) else None
        has_next_version = following is not None and following["customer_id"] == row["customer_id"]
        valid_from = eat_business_date(row["updated_at"])  # the EAT date of updated_at
        if has_next_version:
            # The day before the next version starts. Followed literally, as agreed: if two
            # versions fall on the same EAT day this is earlier than valid_from, and a BR-18
            # test is what flags it. No special case is made here to hide it.
            valid_to = eat_business_date(following["updated_at"]) - timedelta(days=1)
        else:
            valid_to = OPEN_ENDED
        rows.append(
            {
                "customer_key": position + 1,  # 1, 2, 3... over the rows in the order above
                "customer_id": row["customer_id"],
                "full_name": f"{row['first_name']} {row['last_name']}",
                "national_id_masked": row["national_id_masked"],
                "phone_masked": row["phone_masked"],
                "email_masked": row["email_masked"],
                "city": row["city"],
                "kyc_status": row["kyc_status"],
                "valid_from": valid_from,
                "valid_to": valid_to,
                "is_current": not has_next_version,  # exactly one current row per customer
            }
        )
    return rows


def build_tables(
    customers: list[dict],
    accounts: list[dict],
    transactions: list[dict],
    balances: list[dict],
    rejected: list[dict],
    config: Config,
) -> dict[str, list[dict]]:
    """Name five of the six tables and give each its rows, using the warehouse column names.

    recon_report is not here: reconcile compares the source files with the rows built here, so
    it can only be worked out afterwards, and the caller adds it (see main.py). Building
    dim_customer first matters: F9 removes customer versions inside it, and reconcile must see
    the rows that will really be loaded, not the rows before F9.

    Each input is the output of an earlier step, so this only renames and selects columns;
    no value is recalculated here. Columns that are not warehouse columns are left out:
    `reference` and `source_row` (transactions), `opening_balance` (accounts, it only feeds
    daily_balance).
    """
    return {
        "dim_customer": build_dim_customer(customers, config),
        "dim_account": [
            {name: row[name] for name, _, _ in TABLES["dim_account"]} for row in accounts
        ],
        "fact_transaction": [
            # posted_at is the only source column that is renamed: posted_at -> posted_at_utc.
            {
                name: row["posted_at"] if name == "posted_at_utc" else row[name]
                for name, _, _ in TABLES["fact_transaction"]
            }
            for row in transactions
        ],
        "daily_balance": [
            {name: row[name] for name, _, _ in TABLES["daily_balance"]} for row in balances
        ],
        "rejected_records": [
            {name: row[name] for name, _, _ in TABLES["rejected_records"]} for row in rejected
        ],
    }


def empty_tables() -> dict[str, list[dict]]:
    """Six tables with no rows: what a stopped run loads."""
    return {name: [] for name in TABLES}


# ----------------------------------------------------------------------------------------
# Writing to DuckDB
# ----------------------------------------------------------------------------------------


def _create_table(connection, table: str, config: Config) -> None:
    """Drop the table if it exists, then create it. Inside the load transaction, so a failure
    later brings the old table back."""
    definitions = ", ".join(
        f"{name} {kind[0]}{' NOT NULL' if required else ''}"
        for name, kind, required in columns_of(table, config)
    )
    connection.execute(f"DROP TABLE IF EXISTS {table}")
    connection.execute(f"CREATE TABLE {table} ({definitions})")


def _insert_rows(connection, table: str, rows: list[dict], config: Config) -> None:
    """Insert the rows of one table in a single statement, however many there are.

    Inserting row by row with parameters took more than a minute for the daily balances, so the
    rows go into a Polars table (exact Decimal, Date and Timestamp types), are written to a
    temporary Parquet file, and DuckDB reads that file into the table in one go. DuckDB casts
    each column to the type the table was created with, which is how F7's DOUBLE columns get
    their values.
    """
    if not rows:
        return  # an empty table stays empty; nothing to write
    columns = columns_of(table, config)
    frame = pl.DataFrame(
        [
            # One list of values per row. A DOUBLE column (F7) gets floats; Decimal amounts are
            # turned into floats here, which is the storage the fault is meant to cause.
            [float(row[name]) if kind is DOUBLE else row[name] for name, kind, _ in columns]
            for row in rows
        ],
        schema={name: kind[1] for name, kind, _ in columns},  # the Polars type of each column
        orient="row",  # each inner list above is a row, not a column
    )
    with tempfile.TemporaryDirectory() as folder:
        parquet_file = Path(folder) / f"{table}.parquet"
        frame.write_parquet(parquet_file)
        names = ", ".join(name for name, _, _ in columns)
        # Column names are listed on both sides so the order can never drift.
        connection.execute(
            f"INSERT INTO {table} ({names}) SELECT {names} FROM read_parquet(?)",
            [parquet_file.as_posix()],
        )


def load_warehouse(output: Path, tables: dict[str, list[dict]], config: Config) -> dict[str, int]:
    """Write the six tables to the DuckDB file `output` in one transaction. Return row counts.

    All or nothing: the file is opened, a transaction is begun, the six tables are dropped and
    created again (so a second run replaces the first), the rows are inserted, and only then is
    the transaction committed. Any error rolls everything back and is raised again.
    """
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)  # data/<scenario>/ may not exist yet
    connection = duckdb.connect(str(output))
    try:
        connection.begin()
        try:
            for table in TABLES:
                _create_table(connection, table, config)
                _insert_rows(connection, table, tables[table], config)
            connection.commit()
        except BaseException:
            connection.rollback()  # leave the warehouse exactly as it was before this run
            raise
    finally:
        connection.close()
    return {table: len(rows) for table, rows in tables.items()}
