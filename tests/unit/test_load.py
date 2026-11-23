"""Unit tests for the load (pipeline/load.py, BR-18, F7, F9).

"Setup" where a test docstring has a test case ID means this test has no BK ID: no case in the
workbook (BK-001 to BK-089) matches it. It is a supporting unit test for the pipeline code.
Tests that check a value worked out by hand in docs/04-expected-results.md carry its EX ID.

The customers in the tests are the ones in docs/04-expected-results.md (Amina with two versions,
Brian, Grace), so the expected dim_customer values (EX-16 to EX-19) are typed in by hand and not
worked out by the code. Tests that write a warehouse use a temporary DuckDB file that pytest
deletes afterwards, so they never touch data/.
"""

from datetime import date, datetime
from decimal import Decimal

import duckdb
import pytest

from pipeline.config import FAULT_IDS, Config
from pipeline.load import TABLES, build_dim_customer, build_tables, empty_tables, load_warehouse


def config(**faults_on: bool) -> Config:
    """A config with every fault off, except the ones given (for example F9=True).

    config(**faults_on) builds a Config object with every fault id in FAULT_IDS set to False.
    If you pass F9=True, only that one fault is switched on. In most tests nothing is passed,
    so the pipeline runs with no faults on. A test builds its own Config this way instead of
    reading pipeline_config.yaml, so it never depends on what is in that file.
    """
    faults = {fault_id: False for fault_id in FAULT_IDS}
    # {**faults, **faults_on}: start from all-off, then let the given switches override it.
    return Config(rejection_threshold=Decimal("0.05"), faults={**faults, **faults_on})


# ----------------------------------------------------------------------------------------
# Handmade rows
# ----------------------------------------------------------------------------------------


def customer(customer_id, first, last, city, updated_at) -> dict:
    """A customer row as step 6 (masking) hands it on: masked columns, updated_at a datetime."""
    return {
        "customer_id": customer_id,
        "first_name": first,
        "last_name": last,
        "city": city,
        "kyc_status": "verified",
        "updated_at": updated_at,
        "national_id_masked": "*****789",
        "phone_masked": "*******678",
        "email_masked": "*****@example.com",
    }


def golden_customers() -> list[dict]:
    """The four customer rows of the golden dataset, deliberately NOT in order: Amina's newer
    version comes first, and C00003 comes before C00002. build_dim_customer must sort them."""
    return [
        customer("C00001", "Amina", "Wanjiru", "Mombasa", datetime(2026, 3, 13, 22, 15)),
        customer("C00003", "Grace", "Muthoni", "Nakuru", datetime(2026, 1, 5, 9, 0)),
        customer("C00001", "Amina", "Wanjiru", "Nairobi", datetime(2026, 3, 1, 8, 0)),
        customer("C00002", "Brian", "Otieno", "Kisumu", datetime(2026, 2, 20, 9, 0)),
    ]


def dim_row(rows: list[dict], customer_id: str, city: str) -> dict:
    """The one dim_customer row of a customer in a city (so a test can look at a single row)."""
    matches = [row for row in rows if row["customer_id"] == customer_id and row["city"] == city]
    assert len(matches) == 1, f"expected one {customer_id} row in {city}, got: {matches}"
    return matches[0]


def fact_row(**changes) -> dict:
    """A fact_transaction row in warehouse column names: T0000007, 33.33 EUR on 13 March."""
    row = {
        "transaction_id": "T0000007",
        "account_id": "A00003",
        "posted_at_utc": datetime(2026, 3, 13, 12, 0),
        "business_date": date(2026, 3, 13),
        "txn_type": "withdrawal",
        "direction": "debit",
        "amount": Decimal("33.33"),
        "currency": "EUR",
        "fx_rate": Decimal("140.5000"),
        "fx_rate_date": date(2026, 3, 13),
        "amount_kes": Decimal("4682.87"),
        "status": "posted",
        "reverses_transaction_id": None,
        "counterparty_account_id": None,
    }
    return {**row, **changes}


def one_row_tables(**changes) -> dict:
    """Six tables where only fact_transaction has a row. **changes overrides its columns."""
    tables = empty_tables()
    tables["fact_transaction"] = [fact_row(**changes)]
    return tables


def count_rows(path, table) -> int:
    """How many rows a table of a warehouse file holds, asked with plain SQL."""
    connection = duckdb.connect(str(path), read_only=True)
    try:
        return connection.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
    finally:
        connection.close()


def column_type(path, table, column) -> str:
    """The type DuckDB gave a column, for example DECIMAL(18,2), read from the table's catalogue."""
    connection = duckdb.connect(str(path), read_only=True)
    try:
        return connection.execute(
            "SELECT data_type FROM information_schema.columns "
            "WHERE table_name = ? AND column_name = ?",
            [table, column],
        ).fetchone()[0]
    finally:
        connection.close()


# ----------------------------------------------------------------------------------------
# dim_customer: keys and history (BR-18, DL-044)
# ----------------------------------------------------------------------------------------


@pytest.mark.unit
def test_verify_customer_keys_run_from_1_in_order_of_customer_id_then_updated_at():
    """Verify customer_key is 1, 2, 3 and so on in order of customer_id, then updated_at.
    Setup | R12"""
    rows = build_dim_customer(golden_customers(), config())  # the real code, on the handmade rows

    # (customer_id, city) of each row in key order, typed in by hand: Amina's older Nairobi
    # version is key 1, her newer Mombasa version key 2, then Brian, then Grace.
    expected = [("C00001", "Nairobi"), ("C00001", "Mombasa"), ("C00002", "Kisumu"),
                ("C00003", "Nakuru")]  # fmt: skip
    by_key = sorted(rows, key=lambda row: row["customer_key"])
    assert [row["customer_key"] for row in by_key] == [1, 2, 3, 4], f"rows: {rows}"
    assert [(row["customer_id"], row["city"]) for row in by_key] == expected, f"rows: {rows}"


@pytest.mark.unit
def test_verify_full_name_is_first_name_and_last_name_with_a_space():
    """Verify full_name is first_name, a space, then last_name. EX-16 | R12"""
    rows = build_dim_customer(golden_customers(), config())  # the real code, on the handmade rows

    assert dim_row(rows, "C00001", "Nairobi")["full_name"] == "Amina Wanjiru", f"rows: {rows}"


@pytest.mark.unit
def test_verify_valid_from_is_the_eat_date_of_updated_at():
    """Verify a version updated at 22:15 UTC on 13 March starts on 14 March (EAT). EX-17 | R12"""
    rows = build_dim_customer(golden_customers(), config())  # the real code, on the handmade rows

    # 22:15 UTC + 3 hours = 01:15 on the 14th in Nairobi, so the date is the 14th, not the 13th.
    assert dim_row(rows, "C00001", "Mombasa")["valid_from"] == date(2026, 3, 14), f"rows: {rows}"


@pytest.mark.unit
def test_verify_an_old_version_ends_the_day_before_the_next_version_starts():
    """Verify Amina's Nairobi version ends 13 March, the day before Mombasa starts.
    EX-16 | R12"""
    rows = build_dim_customer(golden_customers(), config())  # the real code, on the handmade rows

    assert dim_row(rows, "C00001", "Nairobi")["valid_to"] == date(2026, 3, 13), f"rows: {rows}"


@pytest.mark.unit
def test_verify_an_old_version_is_not_current():
    """Verify Amina's older Nairobi version has is_current false. EX-16 | R12"""
    rows = build_dim_customer(golden_customers(), config())  # the real code, on the handmade rows

    assert dim_row(rows, "C00001", "Nairobi")["is_current"] is False, f"rows: {rows}"


@pytest.mark.unit
def test_verify_the_latest_version_is_current_and_open_ended():
    """Verify Amina's Mombasa version has valid_to 9999-12-31 and is_current true. EX-17 | R12"""
    rows = build_dim_customer(golden_customers(), config())  # the real code, on the handmade rows
    row = dim_row(rows, "C00001", "Mombasa")

    assert (row["valid_to"], row["is_current"]) == (date(9999, 12, 31), True), f"row: {row}"


@pytest.mark.unit
def test_verify_a_customer_with_one_version_starts_on_its_updated_at_date():
    """Verify Brian's only version starts on 2026-02-20 and is open-ended and current.
    EX-18 | R12"""
    rows = build_dim_customer(golden_customers(), config())  # the real code, on the handmade rows
    row = dim_row(rows, "C00002", "Kisumu")

    assert (row["valid_from"], row["valid_to"], row["is_current"]) == (
        date(2026, 2, 20),
        date(9999, 12, 31),
        True,
    ), f"row: {row}"


@pytest.mark.unit
def test_verify_two_versions_on_the_same_eat_day_give_a_valid_to_before_valid_from():
    """Verify the formula is followed literally: two versions on one EAT day make the older
    one's valid_to earlier than its valid_from, so a BR-18 test can flag it. Setup | R12"""
    same_day = [
        customer("C00009", "Test", "Person", "Nairobi", datetime(2026, 3, 10, 8, 0)),
        customer("C00009", "Test", "Person", "Mombasa", datetime(2026, 3, 10, 15, 0)),
    ]

    rows = build_dim_customer(same_day, config())
    older = dim_row(rows, "C00009", "Nairobi")

    # Both start on 10 March. The older one ends "the day before the next valid_from" = 9 March,
    # which is before its own start. That is the bad range the BR-18 tests must catch.
    assert older["valid_to"] < older["valid_from"], f"row: {older}"


# ----------------------------------------------------------------------------------------
# F9: keep only the latest version of each customer
# ----------------------------------------------------------------------------------------


@pytest.mark.unit
def test_verify_f9_keeps_one_row_per_customer():
    """Verify with F9 on there is one dim_customer row per customer, 3 instead of 4.
    Setup | R12 | F9"""
    rows = build_dim_customer(golden_customers(), config(F9=True))  # F9 on

    assert len(rows) == 3, f"rows: {rows}"


@pytest.mark.unit
def test_verify_f9_keeps_the_latest_version_of_a_customer_that_moved():
    """Verify with F9 on Amina's only row is Mombasa, her latest version, with its own
    valid_from 2026-03-14, valid_to 9999-12-31 and is_current true. Setup | R12 | F9"""
    rows = build_dim_customer(golden_customers(), config(F9=True))  # F9 on
    row = dim_row(rows, "C00001", "Mombasa")

    assert (row["valid_from"], row["valid_to"], row["is_current"]) == (
        date(2026, 3, 14),
        date(9999, 12, 31),
        True,
    ), f"row: {row}"


@pytest.mark.unit
def test_verify_f9_numbers_the_remaining_rows_from_1_to_n():
    """Verify with F9 on customer_key is 1, 2, 3 over the 3 remaining rows. Setup | R12 | F9"""
    rows = build_dim_customer(golden_customers(), config(F9=True))  # F9 on

    assert sorted(row["customer_key"] for row in rows) == [1, 2, 3], f"rows: {rows}"


# ----------------------------------------------------------------------------------------
# Shaping the other tables
# ----------------------------------------------------------------------------------------


def source_transaction() -> dict:
    """A transaction as it reaches the load: posted_at (not posted_at_utc), plus the columns
    that are not loaded (reference, source_row)."""
    row = fact_row()
    row["posted_at"] = row.pop("posted_at_utc")  # the name used before the load
    row["reference"] = "ATM withdrawal"  # a source column that is not a warehouse column
    row["source_row"] = {"transaction_id": "T0000007"}  # the pipeline's own bookkeeping
    return row


@pytest.mark.unit
def test_verify_posted_at_is_loaded_as_posted_at_utc():
    """Verify the fact_transaction row has posted_at_utc with the posting time. Setup | R7"""
    tables = build_tables([], [], [source_transaction()], [], [], config())
    row = tables["fact_transaction"][0]

    assert row["posted_at_utc"] == datetime(2026, 3, 13, 12, 0), f"row: {row}"


@pytest.mark.unit
def test_verify_reference_and_source_row_are_not_loaded():
    """Verify the fact_transaction row has exactly the dictionary's 14 columns, so reference and
    source_row are left out. Setup | R6"""
    tables = build_tables([], [], [source_transaction()], [], [], config())
    row = tables["fact_transaction"][0]

    expected_columns = [name for name, _, _ in TABLES["fact_transaction"]]
    assert list(row) == expected_columns, f"row: {row}"


@pytest.mark.unit
def test_verify_the_accounts_opening_balance_is_not_loaded_into_dim_account():
    """Verify a dim_account row has no opening_balance, which only feeds daily_balance.
    Setup | R3"""
    account = {
        "account_id": "A00001",
        "customer_id": "C00001",
        "account_type": "current",
        "currency": "KES",
        "opened_date": date(2025, 6, 1),
        "closed_date": None,
        "status": "active",
        "opening_balance": "10000.00",  # text, as it comes from accounts.csv
    }

    tables = build_tables([], [account], [], [], [], config())
    row = tables["dim_account"][0]

    assert "opening_balance" not in row, f"row: {row}"


# ----------------------------------------------------------------------------------------
# Writing the warehouse
# ----------------------------------------------------------------------------------------


@pytest.mark.unit
def test_verify_a_load_of_empty_tables_still_creates_all_six_tables(tmp_path):
    """Verify loading six empty tables (a stopped run) leaves all six tables in the file.
    Setup | R1"""
    path = tmp_path / "warehouse.duckdb"  # tmp_path is a fresh temporary folder for this test

    load_warehouse(path, empty_tables(), config())

    connection = duckdb.connect(str(path), read_only=True)
    names = {row[0] for row in connection.execute("SHOW TABLES").fetchall()}
    connection.close()
    assert names == set(TABLES), f"tables found: {sorted(names)}"


@pytest.mark.unit
def test_verify_a_load_of_empty_tables_leaves_every_table_empty(tmp_path):
    """Verify loading six empty tables leaves no rows in any table. Setup | R1"""
    path = tmp_path / "warehouse.duckdb"  # a file name inside this test's own temporary folder

    load_warehouse(path, empty_tables(), config())

    counts = {table: count_rows(path, table) for table in TABLES}
    assert counts == {table: 0 for table in TABLES}, f"row counts: {counts}"


@pytest.mark.unit
def test_verify_the_load_reports_how_many_rows_each_table_got(tmp_path):
    """Verify load_warehouse returns the number of rows loaded into each table. Setup | R1"""
    counts = load_warehouse(tmp_path / "warehouse.duckdb", one_row_tables(), config())

    assert counts["fact_transaction"] == 1 and counts["dim_customer"] == 0, f"counts: {counts}"


@pytest.mark.unit
def test_verify_a_missing_output_folder_is_created(tmp_path):
    """Verify the load creates the output file's folder when it does not exist. Setup | R1"""
    path = tmp_path / "not" / "yet" / "warehouse.duckdb"  # neither folder exists

    load_warehouse(path, empty_tables(), config())

    assert path.is_file(), f"warehouse file not found at {path}"


@pytest.mark.unit
def test_verify_a_second_load_replaces_the_rows_of_the_first(tmp_path):
    """Verify loading again into the same file replaces the rows instead of adding to them.
    Setup | R1"""
    path = tmp_path / "warehouse.duckdb"  # a file name inside this test's own temporary folder
    load_warehouse(path, one_row_tables(), config())  # first run: 1 transaction

    load_warehouse(path, one_row_tables(transaction_id="T0000099"), config())  # second run

    connection = duckdb.connect(str(path), read_only=True)
    rows = connection.execute("SELECT transaction_id FROM fact_transaction").fetchall()
    connection.close()
    ids = [row[0] for row in rows]  # fetchall gives tuples like ("T0000099",): keep the ID
    assert ids == ["T0000099"], f"transaction ids after the second load: {ids}"


@pytest.mark.unit
def test_verify_a_second_load_with_no_rows_empties_the_tables(tmp_path):
    """Verify a stopped run after a good run leaves empty tables, not the old rows.
    Setup | R1"""
    path = tmp_path / "warehouse.duckdb"  # a file name inside this test's own temporary folder
    load_warehouse(path, one_row_tables(), config())  # a good run first

    load_warehouse(path, empty_tables(), config())  # then a run that stopped

    assert count_rows(path, "fact_transaction") == 0


@pytest.mark.unit
def test_verify_a_failed_load_leaves_the_earlier_rows_in_place(tmp_path):
    """Verify a load that fails midway rolls back, so the warehouse keeps its earlier rows.
    Setup | R1"""
    path = tmp_path / "warehouse.duckdb"  # a file name inside this test's own temporary folder
    load_warehouse(path, one_row_tables(), config())  # a good load: 1 row

    # transaction_id is required (NOT NULL), so a row without it makes the insert fail.
    with pytest.raises(duckdb.ConstraintException):
        load_warehouse(path, one_row_tables(transaction_id=None), config())

    assert count_rows(path, "fact_transaction") == 1  # the old row is still there


@pytest.mark.unit
def test_verify_a_required_column_refuses_an_empty_value(tmp_path):
    """Verify a column marked Required in the dictionary is NOT NULL: a transaction without an
    account_id cannot be loaded. Setup | R10"""
    with pytest.raises(duckdb.ConstraintException):
        load_warehouse(tmp_path / "warehouse.duckdb", one_row_tables(account_id=None), config())


@pytest.mark.unit
def test_verify_an_optional_column_accepts_an_empty_value(tmp_path):
    """Verify reverses_transaction_id, which is not required, loads as empty. Setup | R5"""
    path = tmp_path / "warehouse.duckdb"  # a file name inside this test's own temporary folder

    load_warehouse(path, one_row_tables(reverses_transaction_id=None), config())

    assert count_rows(path, "fact_transaction") == 1


@pytest.mark.unit
def test_verify_the_same_transaction_id_can_be_loaded_twice(tmp_path):
    """Verify the table has no unique key on transaction_id, so with F1 on a duplicate still
    loads and the uniqueness test has something to catch. Setup | R2 | F1"""
    tables = empty_tables()
    tables["fact_transaction"] = [fact_row(), fact_row()]  # the same ID twice
    path = tmp_path / "warehouse.duckdb"  # a file name inside this test's own temporary folder

    load_warehouse(path, tables, config())

    assert count_rows(path, "fact_transaction") == 2


@pytest.mark.unit
def test_verify_a_kes_amount_is_stored_exactly_with_2_decimal_places(tmp_path):
    """Verify 4,682.87 is read back from the warehouse as exactly Decimal 4682.87. EX-10 | R13"""
    path = tmp_path / "warehouse.duckdb"  # a file name inside this test's own temporary folder
    load_warehouse(path, one_row_tables(amount_kes=Decimal("4682.87")), config())

    connection = duckdb.connect(str(path), read_only=True)
    stored = connection.execute("SELECT amount_kes FROM fact_transaction").fetchone()[0]
    connection.close()

    assert stored == Decimal("4682.87"), f"stored: {stored!r}"


@pytest.mark.unit
@pytest.mark.parametrize("column", ["amount", "amount_kes"])
def test_verify_money_columns_are_decimal_18_2(tmp_path, column):
    """Verify amount and amount_kes in fact_transaction are DECIMAL(18,2), not floats.
    Setup | R13"""
    path = tmp_path / "warehouse.duckdb"  # a file name inside this test's own temporary folder
    load_warehouse(path, empty_tables(), config())

    assert column_type(path, "fact_transaction", column) == "DECIMAL(18,2)"


@pytest.mark.unit
def test_verify_the_exchange_rate_column_is_decimal_12_4(tmp_path):
    """Verify fx_rate in fact_transaction is DECIMAL(12,4). Setup | R13"""
    path = tmp_path / "warehouse.duckdb"  # a file name inside this test's own temporary folder
    load_warehouse(path, empty_tables(), config())

    assert column_type(path, "fact_transaction", "fx_rate") == "DECIMAL(12,4)"


@pytest.mark.unit
@pytest.mark.parametrize("column", ["amount", "amount_kes"])
def test_verify_f7_stores_amount_and_amount_kes_as_double(tmp_path, column):
    """Verify with F7 on amount and amount_kes in fact_transaction are DOUBLE. Setup | R13 | F7"""
    path = tmp_path / "warehouse.duckdb"  # a file name inside this test's own temporary folder
    load_warehouse(path, empty_tables(), config(F7=True))

    assert column_type(path, "fact_transaction", column) == "DOUBLE"


@pytest.mark.unit
def test_verify_f7_leaves_the_exchange_rate_as_decimal(tmp_path):
    """Verify F7 changes only amount and amount_kes: fx_rate stays DECIMAL(12,4).
    Setup | R13 | F7"""
    path = tmp_path / "warehouse.duckdb"  # a file name inside this test's own temporary folder
    load_warehouse(path, empty_tables(), config(F7=True))

    assert column_type(path, "fact_transaction", "fx_rate") == "DECIMAL(12,4)"
