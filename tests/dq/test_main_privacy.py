"""Main dataset: personal data is masked or not loaded at all (BK-046, BK-047, BK-048).

main_query (tests/conftest.py) runs SQL on the warehouse built from the full-size main dataset.
Each test counts what it searched, so it cannot pass because there was nothing to search.
On failure, up to 10 offending values are printed. All the data is made up by the generator.
"""

import csv
import re

import pytest

# The three patterns of BK-046. "\d{8}" means eight digits in a row.
EIGHT_DIGITS = re.compile(r"\d{8}")  # a raw national ID, such as 98619287
PHONE = re.compile(r"(?:07|\+2547)\d{8}")  # 07 or +2547, then 8 digits
# Text, an @, then a domain. The brackets capture the part before the @. Spaces, quotes, colons,
# commas and braces end a match, so only the address itself is picked out of a JSON raw_record.
EMAIL = re.compile(r'([^\s"@:,{}]+)@[^\s",{}]+')

# The six warehouse tables (section 2 of docs/03-data-dictionary.md).
TABLES = {
    "dim_customer",
    "dim_account",
    "fact_transaction",
    "daily_balance",
    "rejected_records",
    "recon_report",
}


def _raw_personal_data(value):
    """The names of the patterns found in one piece of text. [] means it holds none.

    For example, "*****@example.com" gives [], and "eric@example.com" gives ["email"].
    """
    found = []
    if EIGHT_DIGITS.search(value):  # search looks anywhere inside the text
        found.append("8 digits")
    if PHONE.search(value):
        found.append("phone")
    # findall returns the captured part before each @. Only "*****" counts as masked.
    if any(local != "*****" for local in EMAIL.findall(value)):
        found.append("email")
    return found


def _text_columns(query):
    """Every text column in the warehouse, as (table, column) pairs."""
    # VARCHAR is DuckDB's name for a text column.
    return query(
        "SELECT table_name, column_name FROM information_schema.columns "
        "WHERE data_type = 'VARCHAR' ORDER BY table_name, column_name"
    )


@pytest.mark.dq
def test_verify_no_raw_national_id_phone_or_email_is_in_any_table(main_query):
    """Verify no raw national ID, phone number or email appears in any warehouse table.
    BK-046 | R6 | E5"""
    searched = set()  # the tables in which at least one value was looked at
    offending = []  # (table, column, value, patterns found)
    for table, column in _text_columns(main_query):
        # The names come from the database's own column list, so they are safe to put in the SQL.
        # DISTINCT looks at each different value once; empty cells are skipped.
        values = main_query(f"SELECT DISTINCT {column} FROM {table} WHERE {column} IS NOT NULL")
        for (value,) in values:  # each row is a one-item tuple; (value,) unpacks it
            searched.add(table)
            patterns = _raw_personal_data(value)
            if patterns:  # a non-empty list counts as True
                offending.append((table, column, value, patterns))

    # BR-17: nothing found, after looking at values in all six tables.
    assert (searched, len(offending)) == (TABLES, 0), (
        f"tables with nothing to search: {sorted(TABLES - searched)}; {len(offending)} values "
        f"hold raw personal data, first 10: {offending[:10]}"
    )


@pytest.mark.dq
def test_verify_personal_data_in_rejected_raw_records_is_masked(main_query):
    """Verify personal data in the raw rows stored in rejected_records is masked.
    BK-047 | R6 | D3, E5"""
    # Every quarantined row is searched. The main dataset rejects no customer rows, so limiting
    # this to customers.csv would leave nothing to check.
    rows = main_query(
        "SELECT source_file, record_id, raw_record FROM rejected_records "
        "ORDER BY source_file, record_id"
    )
    offending = [
        (source_file, record_id, _raw_personal_data(raw), raw)
        for source_file, record_id, raw in rows
        if _raw_personal_data(raw)  # keep only rows where a pattern was found
    ]

    # The guard: len(rows) > 0, so an empty rejected_records cannot pass.
    assert (len(rows) > 0, len(offending)) == (True, 0), (
        f"{len(rows)} raw records checked; {len(offending)} hold raw personal data, first 10: "
        f"{offending[:10]}"
    )


@pytest.mark.dq
def test_verify_date_of_birth_and_street_address_are_not_loaded(main_run, main_query):
    """Verify date of birth and street address are not loaded into the warehouse.
    BK-048 | R6 | E5"""
    # The real values, read from the source file. A set ({...}) keeps each value once.
    with open(main_run.input_dir / "customers.csv", encoding="utf-8", newline="") as file:
        secrets = {
            row[name]
            for row in csv.DictReader(file)  # one dict per customer row
            for name in ("date_of_birth", "address")  # the two columns that must not be loaded
        }
    # First half: no table may even have a column with either name. lower() ignores capitals.
    named = main_query(
        "SELECT table_name, column_name FROM information_schema.columns "
        "WHERE lower(column_name) IN ('date_of_birth', 'address')"
    )

    # Second half: the values must not sit inside any text column under another name.
    searched = 0  # how many different values were looked at
    offending = []  # (table, column, text found in the warehouse, source value inside it)
    for table, column in _text_columns(main_query):
        searched += main_query(f"SELECT COUNT(DISTINCT {column}) FROM {table}")[0][0]
        # unnest(?) turns the list passed for ? into rows, one source value each. Every
        # different warehouse value is paired with every source value, and contains(a, b) keeps
        # the pairs where b appears somewhere inside a.
        matches = main_query(
            f"SELECT w.value, s.secret "
            f"FROM (SELECT DISTINCT {column} AS value FROM {table}) w, "
            "(SELECT unnest(?) AS secret) s "
            "WHERE contains(w.value, s.secret)",
            [sorted(secrets)],
        )
        offending += [(table, column, value, secret) for value, secret in matches]

    # BR-17: no such column and no such value, with source values to look for and text to
    # look in.
    assert (len(secrets) > 0, searched > 0, named, len(offending)) == (True, True, [], 0), (
        f"{len(secrets)} source values, {searched} warehouse values searched; columns that must "
        f"not exist: {named}; {len(offending)} matches, first 10: {offending[:10]}"
    )
