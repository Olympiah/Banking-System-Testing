"""Unit tests for the whole run (pipeline/main.py): the golden dataset through to the warehouse.

"Setup" where a test docstring has a test case ID means this test has no BK ID: no case in the
workbook (BK-001 to BK-089) matches it. It is a supporting unit test for the pipeline code.
Tests that check a value worked out by hand in docs/04-expected-results.md carry its EX ID.

The four source files of the golden dataset (docs/04-expected-results.md, section 2) are typed
out below and written into a temporary folder by pytest, so these tests need no generated data
and never touch data/. Every expected value is typed in by hand from that document.
"""

import json
from datetime import date, datetime
from decimal import Decimal

import duckdb
import pytest

import pipeline.main as main_module
from pipeline.config import FAULT_IDS, Config
from pipeline.load import TABLES
from pipeline.main import main, run

# ----------------------------------------------------------------------------------------
# The golden dataset as source files
# ----------------------------------------------------------------------------------------

CUSTOMERS_CSV = """customer_id,first_name,last_name,date_of_birth,national_id,phone,email,address,city,kyc_status,updated_at
C00001,Amina,Wanjiru,1988-04-23,23456789,0712345678,amina.wanjiru@example.com,14 Ngong Road,Nairobi,verified,2026-03-01T08:00:00
C00001,Amina,Wanjiru,1988-04-23,23456789,0712345678,amina.wanjiru@example.com,7 Moi Avenue,Mombasa,verified,2026-03-13T22:15:00
C00002,Brian,Otieno,14/07/1990,31234567,+254722334455,brian.otieno@example.com,3 Oginga Odinga Street,Kisumu,verified,2026-02-20T09:00:00
C00003,Grace,Muthoni,1995-11-02,28765432,0733112233,grace.m@example.com,22 Kenyatta Avenue,Nakuru,verified,2026-01-05T09:00:00
"""

ACCOUNTS_CSV = """account_id,customer_id,account_type,currency,opened_date,closed_date,status,opening_balance
A00001,C00001,current,KES,2025-06-01,,active,10000.00
A00002,C00001,savings,USD,2025-08-15,,active,500.00
A00003,C00002,current,EUR,2026-01-10,,active,1200.00
A00004,C00002,savings,GBP,2026-03-13,,active,0.00
A00005,C00003,current,KES,2024-02-01,2026-03-13,closed,3000.00
"""

FX_RATES_CSV = """rate_date,currency,rate_to_kes
2026-03-12,USD,129.4000
2026-03-12,EUR,140.2500
2026-03-12,GBP,163.7500
2026-03-13,USD,129.5000
2026-03-13,EUR,140.5000
2026-03-13,GBP,164.0000
2026-03-16,USD,129.8000
2026-03-16,EUR,140.1000
2026-03-16,GBP,164.2500
"""

# One line per transaction: (id, account, type, direction, amount as it appears in the JSON file,
# currency, posted_at, status, reverses, counterparty). The amount is written as the exact text of
# the file, so 5000.00 stays a JSON number and "1,250.00" stays text (D10).
TRANSACTION_LINES = [
    ("T0000001", "A00001", "deposit", "credit", "5000.00", "KES", "2026-03-12T07:30:00", "posted", None, None),
    ("T0000002", "A00001", "withdrawal", "debit", "2000.00", "KES", "2026-03-12T21:45:00", "posted", None, None),
    ("T0000003", "A00002", "deposit", "credit", "250.00", "USD", "2026-03-12T10:00:00", "posted", None, None),
    ("T0000004", "A00002", "fee", "debit", "2.50", "USD", "2026-03-14T09:00:00", "posted", None, None),
    ("T0000005", "A00003", "deposit", "credit", "1000.00", "EUR", "2026-03-12T11:00:00", "reversed", None, None),
    ("T0000006", "A00003", "correction", "credit", "100.00", "EUR", "2026-03-16T08:00:00", "posted", "T0000005", None),
    ("T0000007", "A00003", "withdrawal", "debit", "33.33", "EUR", "2026-03-13T12:00:00", "posted", None, None),
    ("T0000008", "A00005", "transfer", "debit", "3000.00", "KES", "2026-03-13T06:00:00", "posted", None, "A00001"),
    ("T0000009", "A00001", "transfer", "credit", "3000.00", "KES", "2026-03-13T06:00:00", "posted", None, "A00005"),
    ("T0000010", "A00004", "deposit", "credit", '"1,250.00"', "GBP", "2026-03-15T23:30:00", "posted", None, None),
    ("T0000011", "A00001", "interest", "credit", "12.35", "KES", "2026-03-15T20:59:59", "posted", None, None),
    ("T0000012", "A00002", "withdrawal", "debit", "100.00", "USD", "2026-03-13T21:00:00", "posted", None, None),
]  # fmt: skip


def transactions_json(lines=None) -> str:
    """The text of transactions.json: a JSON array with one object per transaction line."""
    records = []
    for txn_id, account, txn_type, direction, amount, currency, posted, status, reverses, other in (
        lines or TRANSACTION_LINES
    ):
        # json.dumps writes the strings (with quotes and escapes); the amount is added as its
        # own literal text afterwards, so a number stays a number and "1,250.00" stays text.
        text = json.dumps(
            {
                "transaction_id": txn_id,
                "account_id": account,
                "txn_type": txn_type,
                "direction": direction,
                "amount": "AMOUNT",  # placeholder, replaced just below
                "currency": currency,
                "posted_at": posted,
                "status": status,
                "reverses_transaction_id": reverses,
                "counterparty_account_id": other,
                "reference": None,
            }
        )
        records.append(text.replace('"AMOUNT"', amount))
    return "[" + ",\n".join(records) + "]"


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


def write_golden(data_dir, scenario="golden", **replacements) -> None:
    """Write the four golden source files into data_dir/<scenario>/.

    A keyword replaces one file's text, for example transactions="..." (used to break a file on
    purpose). Names: customers, accounts, transactions, fx_rates.
    """
    folder = data_dir / scenario
    folder.mkdir(parents=True, exist_ok=True)
    files = {
        "customers": CUSTOMERS_CSV,
        "accounts": ACCOUNTS_CSV,
        "transactions": transactions_json(),
        "fx_rates": FX_RATES_CSV,
        **replacements,
    }
    extensions = {"customers": "csv", "accounts": "csv", "transactions": "json", "fx_rates": "csv"}
    for name, text in files.items():
        (folder / f"{name}.{extensions[name]}").write_text(text, encoding="utf-8")


def query(path, sql, parameters=None) -> list[tuple]:
    """Run one SQL query against a warehouse file and return its rows (a list of tuples)."""
    connection = duckdb.connect(str(path), read_only=True)  # read-only: a test never edits it
    try:
        return connection.execute(sql, parameters or []).fetchall()
    finally:
        connection.close()


@pytest.fixture(scope="module")
def golden(tmp_path_factory):
    """Run the pipeline once on the golden dataset; the tests below only read the result.

    scope="module" means pytest runs this once for the whole file and shares the result, so the
    tests do not each run the pipeline again. It returns the warehouse file and the RunResult.
    """
    data_dir = tmp_path_factory.mktemp("golden_data")  # a temporary folder pytest cleans up
    write_golden(data_dir)
    path = data_dir / "golden" / "warehouse.duckdb"
    result = run("golden", path, config(), data_dir)  # no faults on
    return path, result


# ----------------------------------------------------------------------------------------
# The golden run (docs/04-expected-results.md, section 3)
# ----------------------------------------------------------------------------------------


@pytest.mark.unit
def test_verify_the_golden_run_completes_without_a_run_error(golden):
    """Verify the run on the golden dataset completes with no run error. EX-01 | R9"""
    _, result = golden  # keep the RunResult, drop the warehouse file

    assert (result.status, result.error) == ("completed", None), f"result: {result}"


@pytest.mark.unit
def test_verify_rejected_records_is_empty_on_the_golden_dataset(golden):
    """Verify no golden row is rejected, so rejected_records is empty. EX-02 | R1"""
    path, _ = golden  # the fixture gives (warehouse file, RunResult); _ drops the result

    assert query(path, "SELECT count(*) FROM rejected_records") == [
        (0,)
    ]  # count(*) comes back as one row with one number


@pytest.mark.unit
def test_verify_dim_customer_has_4_rows(golden):
    """Verify dim_customer holds 4 rows: Amina twice, Brian and Grace once. EX-03 | R12"""
    path, _ = golden  # the fixture gives (warehouse file, RunResult); _ drops the result

    assert query(path, "SELECT count(*) FROM dim_customer") == [
        (4,)
    ]  # count(*) comes back as one row with one number


@pytest.mark.unit
def test_verify_dim_account_has_5_rows(golden):
    """Verify dim_account holds 5 rows. EX-03 | R1"""
    path, _ = golden  # the fixture gives (warehouse file, RunResult); _ drops the result

    assert query(path, "SELECT count(*) FROM dim_account") == [
        (5,)
    ]  # count(*) comes back as one row with one number


@pytest.mark.unit
def test_verify_fact_transaction_has_12_rows(golden):
    """Verify fact_transaction holds 12 rows, one per golden transaction. EX-03 | R1"""
    path, _ = golden  # the fixture gives (warehouse file, RunResult); _ drops the result

    assert query(path, "SELECT count(*) FROM fact_transaction") == [
        (12,)
    ]  # count(*) comes back as one row with one number


@pytest.mark.unit
def test_verify_daily_balance_has_21_rows(golden):
    """Verify daily_balance holds 21 rows: 5 + 5 + 5 + 4 + 2 account-days. EX-03 | R3"""
    path, _ = golden  # the fixture gives (warehouse file, RunResult); _ drops the result

    assert query(path, "SELECT count(*) FROM daily_balance") == [
        (21,)
    ]  # count(*) comes back as one row with one number


@pytest.mark.unit
def test_verify_the_result_reports_the_rows_loaded_per_table(golden):
    """Verify RunResult.rows_loaded gives the counts of EX-03 for the four tables, and 8 for
    recon_report. EX-03 | R1"""
    _, result = golden  # keep the RunResult, drop the warehouse file

    expected = {
        "dim_customer": 4,
        "dim_account": 5,
        "fact_transaction": 12,
        "daily_balance": 21,
        "rejected_records": 0,
        "recon_report": 8,
    }
    assert result.rows_loaded == expected, f"rows loaded: {result.rows_loaded}"


@pytest.mark.unit
def test_verify_a_late_evening_posting_loads_with_the_next_eat_business_date(golden):
    """Verify T0000002, posted at 21:45 UTC on 12 March, loads with business_date 2026-03-13.
    EX-05 | R7"""
    path, _ = golden  # the fixture gives (warehouse file, RunResult); _ drops the result

    rows = query(
        path, "SELECT business_date FROM fact_transaction WHERE transaction_id = 'T0000002'"
    )
    assert rows == [(date(2026, 3, 13),)], f"rows: {rows}"


@pytest.mark.unit
def test_verify_the_posting_time_is_loaded_in_utc(golden):
    """Verify T0000002's posted_at_utc is 2026-03-12 21:45:00, the time as in the source file.
    EX-05 | R7"""
    path, _ = golden  # the fixture gives (warehouse file, RunResult); _ drops the result

    rows = query(
        path, "SELECT posted_at_utc FROM fact_transaction WHERE transaction_id = 'T0000002'"
    )
    assert rows == [(datetime(2026, 3, 12, 21, 45),)], f"rows: {rows}"


@pytest.mark.unit
def test_verify_half_a_cent_rounds_up_to_4682_87_in_the_warehouse(golden):
    """Verify T0000007 is stored with amount_kes 4,682.87, not 4,682.86. EX-10 | R13"""
    path, _ = golden  # the fixture gives (warehouse file, RunResult); _ drops the result

    rows = query(path, "SELECT amount_kes FROM fact_transaction WHERE transaction_id = 'T0000007'")
    assert rows == [(Decimal("4682.87"),)], f"rows: {rows}"


def dim_customer_row(path, customer_id, city) -> tuple:
    """(valid_from, valid_to, is_current) of one customer version, read from the warehouse."""
    rows = query(
        path,
        "SELECT valid_from, valid_to, is_current FROM dim_customer "
        "WHERE customer_id = ? AND city = ?",
        [customer_id, city],
    )
    assert len(rows) == 1, f"expected one row for {customer_id} in {city}, got {rows}"
    return rows[0]


@pytest.mark.unit
def test_verify_amina_nairobi_version_is_closed_on_13_march(golden):
    """Verify Amina's Nairobi row runs 2026-03-01 to 2026-03-13 and is not current.
    EX-16 | R12"""
    path, _ = golden  # the fixture gives (warehouse file, RunResult); _ drops the result

    assert dim_customer_row(path, "C00001", "Nairobi") == (
        date(2026, 3, 1),
        date(2026, 3, 13),
        False,
    )


@pytest.mark.unit
def test_verify_amina_mombasa_version_is_current_from_14_march(golden):
    """Verify Amina's Mombasa row runs 2026-03-14 to 9999-12-31 and is current. EX-17 | R12"""
    path, _ = golden  # the fixture gives (warehouse file, RunResult); _ drops the result

    assert dim_customer_row(path, "C00001", "Mombasa") == (
        date(2026, 3, 14),
        date(9999, 12, 31),
        True,
    )


@pytest.mark.unit
def test_verify_brian_has_one_current_row_from_20_february(golden):
    """Verify Brian's row runs 2026-02-20 to 9999-12-31 and is current. EX-18 | R12"""
    path, _ = golden  # the fixture gives (warehouse file, RunResult); _ drops the result

    assert dim_customer_row(path, "C00002", "Kisumu") == (
        date(2026, 2, 20),
        date(9999, 12, 31),
        True,
    )


@pytest.mark.unit
def test_verify_grace_has_one_current_row_from_5_january(golden):
    """Verify Grace's row runs 2026-01-05 to 9999-12-31 and is current. EX-19 | R12"""
    path, _ = golden  # the fixture gives (warehouse file, RunResult); _ drops the result

    assert dim_customer_row(path, "C00003", "Nakuru") == (
        date(2026, 1, 5),
        date(9999, 12, 31),
        True,
    )


@pytest.mark.unit
def test_verify_no_raw_national_id_is_in_dim_customer(golden):
    """Verify Amina's raw national ID 23456789 is not in dim_customer, only *****789.
    Setup | R6"""
    path, _ = golden  # the fixture gives (warehouse file, RunResult); _ drops the result

    rows = query(
        path, "SELECT national_id_masked FROM dim_customer WHERE national_id_masked = '23456789'"
    )
    assert rows == [], f"unmasked national IDs found: {rows}"


@pytest.mark.unit
def test_verify_the_warehouse_has_all_8_recon_checks_and_all_pass(golden):
    """Verify recon_report has 8 rows and every one has passed true. EX-41 to EX-48 | R1"""
    path, _ = golden  # the fixture gives (warehouse file, RunResult); _ drops the result

    rows = query(path, "SELECT check_name, passed FROM recon_report")
    assert len(rows) == 8 and all(passed for _, passed in rows), f"rows: {rows}"


@pytest.mark.unit
def test_verify_every_warehouse_money_column_is_a_decimal_not_a_float(golden):
    """Verify no column in the warehouse has a floating-point type. Setup | R13"""
    path, _ = golden  # the fixture gives (warehouse file, RunResult); _ drops the result

    rows = query(
        path,
        "SELECT table_name, column_name, data_type FROM information_schema.columns "
        "WHERE data_type IN ('DOUBLE', 'FLOAT')",
    )
    assert rows == [], f"floating-point columns: {rows}"


# ----------------------------------------------------------------------------------------
# A second run, and runs that stop
# ----------------------------------------------------------------------------------------


@pytest.mark.unit
def test_verify_a_second_run_on_the_same_file_does_not_double_the_rows(tmp_path):
    """Verify running twice into the same warehouse file leaves 12 transactions, not 24.
    Setup | R1"""
    write_golden(tmp_path)
    path = tmp_path / "golden" / "warehouse.duckdb"
    run("golden", path, config(), tmp_path)  # the first run: writes the six tables

    run("golden", path, config(), tmp_path)  # the second run, same file

    assert query(path, "SELECT count(*) FROM fact_transaction") == [
        (12,)
    ]  # count(*) comes back as one row with one number


@pytest.mark.unit
def test_verify_the_warehouse_goes_to_the_scenario_folder_by_default(tmp_path):
    """Verify without an output path the warehouse is data/<scenario>/warehouse.duckdb.
    Setup | R1"""
    write_golden(tmp_path)  # the files are in tmp_path/golden/

    run("golden", data_dir=tmp_path, config=config())  # no output given

    assert (tmp_path / "golden" / "warehouse.duckdb").is_file()


def broken_transactions(**changes) -> str:
    """transactions.json text with one change: for example amount_text for T0000011."""
    lines = [
        # A line is a tuple; swap in the changed amount for T0000011 and keep the rest.
        (*line[:4], changes.get("amount", line[4]), *line[5:]) if line[0] == "T0000011" else line
        for line in TRANSACTION_LINES
    ]
    return transactions_json(lines)


@pytest.mark.unit
def test_verify_a_run_that_stops_for_too_many_rejects_reports_the_error(tmp_path):
    """Verify one unreadable amount in 12 transactions (8.3%) stops the run with the message
    from the data dictionary. Setup | R1"""
    write_golden(tmp_path, transactions=broken_transactions(amount='"abc"'))

    result = run("golden", tmp_path / "w.duckdb", config(), tmp_path)

    expected = (
        "rejection_threshold_exceeded: transactions.json: 8.3% of rows rejected (1 of 12), "
        "threshold is 5%"
    )
    assert str(result.error) == expected, f"result: {result}"


@pytest.mark.unit
def test_verify_a_changed_file_layout_stops_the_run_with_schema_mismatch(tmp_path):
    """Verify a transactions.json whose amount column is renamed stops the run with
    schema_mismatch. Setup | R9"""
    broken = transactions_json().replace('"amount"', '"txn_amount"')
    write_golden(tmp_path, transactions=broken)

    result = run("golden", tmp_path / "w.duckdb", config(), tmp_path)

    expected = (
        'schema_mismatch: transactions.json: column "amount" missing; '
        'found unexpected column "txn_amount"'
    )
    assert str(result.error) == expected, f"result: {result}"


@pytest.mark.unit
def test_verify_a_missing_weekday_rate_stops_the_run_with_missing_fx_rate(tmp_path):
    """Verify removing USD's rate for Friday 13 March stops the run with missing_fx_rate.
    Setup | R4"""
    without_usd_friday = "\n".join(
        line for line in FX_RATES_CSV.splitlines() if line != "2026-03-13,USD,129.5000"
    )
    write_golden(tmp_path, fx_rates=without_usd_friday + "\n")

    result = run("golden", tmp_path / "w.duckdb", config(), tmp_path)

    assert (
        str(result.error) == "missing_fx_rate: fx_rates.csv: no USD rate for 2026-03-13 (a Friday)"
    )


@pytest.mark.unit
def test_verify_a_stopped_run_leaves_all_six_tables_in_the_file(tmp_path):
    """Verify a run that stops still creates all six tables. Setup | R1"""
    write_golden(tmp_path, transactions=broken_transactions(amount='"abc"'))
    path = tmp_path / "w.duckdb"

    run("golden", path, config(), tmp_path)

    names = {row[0] for row in query(path, "SHOW TABLES")}
    assert names == set(TABLES), f"tables found: {sorted(names)}"


@pytest.mark.unit
def test_verify_a_stopped_run_leaves_every_table_empty(tmp_path):
    """Verify a run that stops leaves no rows in any table, not even rejected_records or
    recon_report. Setup | R1"""
    write_golden(tmp_path, transactions=broken_transactions(amount='"abc"'))
    path = tmp_path / "w.duckdb"

    run("golden", path, config(), tmp_path)

    counts = {table: query(path, f"SELECT count(*) FROM {table}")[0][0] for table in TABLES}
    assert counts == {table: 0 for table in TABLES}, f"row counts: {counts}"


@pytest.mark.unit
def test_verify_a_stopped_run_wipes_the_rows_of_the_run_before_it(tmp_path):
    """Verify a stopped run after a good run leaves the tables empty, not last night's rows.
    Setup | R1"""
    write_golden(tmp_path)
    path = tmp_path / "w.duckdb"
    run("golden", path, config(), tmp_path)  # a good run: 12 transactions

    write_golden(
        tmp_path, transactions=broken_transactions(amount='"abc"')
    )  # tonight's file is bad
    run("golden", path, config(), tmp_path)

    assert query(path, "SELECT count(*) FROM fact_transaction") == [
        (0,)
    ]  # count(*) comes back as one row with one number


# ----------------------------------------------------------------------------------------
# The command line
# ----------------------------------------------------------------------------------------


@pytest.mark.unit
def test_verify_the_command_line_exits_0_when_the_run_completes(tmp_path, monkeypatch):
    """Verify main() returns exit code 0 for a run that completes. Setup | R1"""
    write_golden(tmp_path)
    monkeypatch.setattr(main_module, "DATA_DIR", tmp_path)  # look for scenarios in tmp_path

    exit_code = main(["--scenario", "golden", "--output", str(tmp_path / "w.duckdb")])

    assert exit_code == 0


@pytest.mark.unit
def test_verify_the_command_line_exits_1_when_the_run_stops(tmp_path, monkeypatch):
    """Verify main() returns exit code 1 for a run that stops. Setup | R1"""
    write_golden(tmp_path, transactions=broken_transactions(amount='"abc"'))
    monkeypatch.setattr(main_module, "DATA_DIR", tmp_path)

    exit_code = main(["--scenario", "golden", "--output", str(tmp_path / "w.duckdb")])

    assert exit_code == 1


@pytest.mark.unit
def test_verify_the_command_line_prints_the_stop_message(tmp_path, monkeypatch, capsys):
    """Verify a stopped run prints the error message from the data dictionary. Setup | R1"""
    broken = transactions_json().replace('"amount"', '"txn_amount"')
    write_golden(tmp_path, transactions=broken)
    monkeypatch.setattr(main_module, "DATA_DIR", tmp_path)

    main(["--scenario", "golden", "--output", str(tmp_path / "w.duckdb")])

    printed = capsys.readouterr().out  # capsys captures what main() printed
    assert printed.strip() == (
        'schema_mismatch: transactions.json: column "amount" missing; '
        'found unexpected column "txn_amount"'
    ), f"printed: {printed!r}"


# ----------------------------------------------------------------------------------------
# F9 and the reconciliation
# ----------------------------------------------------------------------------------------


@pytest.mark.unit
def test_verify_f9_loses_one_customer_row_in_the_warehouse(tmp_path):
    """Verify with F9 on the golden run loads 3 dim_customer rows instead of 4.
    Setup | R12 | F9"""
    write_golden(tmp_path)  # the four golden source files, in tmp_path/golden/
    path = tmp_path / "w.duckdb"  # the warehouse file this run will write

    run("golden", path, config(F9=True), tmp_path)  # F9 on: keep only the latest customer version

    assert query(path, "SELECT count(*) FROM dim_customer") == [
        (3,)
    ]  # count(*) comes back as one row with one number


@pytest.mark.unit
def test_verify_f9_makes_the_customer_count_check_fail_in_recon_report(tmp_path):
    """Verify with F9 on recon_report's customer_count shows source 4, warehouse 3, rejected 0,
    difference 1 and passed false, so the lost version is reported. Setup | R12 | F9"""
    write_golden(tmp_path)  # the four golden source files, in tmp_path/golden/
    path = tmp_path / "w.duckdb"  # the warehouse file this run will write

    run("golden", path, config(F9=True), tmp_path)  # F9 on: keep only the latest customer version

    rows = query(
        path,
        "SELECT source_value, warehouse_value, rejected_value, difference, passed "
        "FROM recon_report WHERE check_name = 'customer_count'",
    )
    expected = [(Decimal("4.00"), Decimal("3.00"), Decimal("0.00"), Decimal("1.00"), False)]
    assert rows == expected, f"rows: {rows}"


@pytest.mark.unit
def test_verify_f7_loads_half_a_cent_as_4682_86_in_the_warehouse(tmp_path):
    """Verify with F7 on the golden run stores T0000007's amount_kes as 4,682.86 in a DOUBLE
    column, one cent less than the correct 4,682.87. EX-10 | R13 | F7"""
    write_golden(tmp_path)  # the four golden source files, in tmp_path/golden/
    path = tmp_path / "w.duckdb"  # the warehouse file this run will write

    run("golden", path, config(F7=True), tmp_path)  # F7 on: float conversion, DOUBLE columns

    rows = query(path, "SELECT amount_kes FROM fact_transaction WHERE transaction_id = 'T0000007'")
    assert rows == [(4682.86,)], f"rows: {rows}"


@pytest.mark.unit
def test_verify_f7_leaves_the_other_golden_amounts_unchanged(tmp_path):
    """Verify with F7 on, T0000001 (5,000.00 KES) still loads with amount_kes 5000.0.
    Setup | R13 | F7"""
    write_golden(tmp_path)
    path = tmp_path / "w.duckdb"

    run("golden", path, config(F7=True), tmp_path)

    rows = query(path, "SELECT amount_kes FROM fact_transaction WHERE transaction_id = 'T0000001'")
    assert rows == [(5000.0,)], f"rows: {rows}"
