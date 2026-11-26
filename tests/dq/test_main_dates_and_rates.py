"""Main dataset: business dates, exchange rates and column types (BK-030, BK-037, BK-038,
BK-042).

main_query (tests/conftest.py) runs SQL on the warehouse built from the full-size main dataset.
Expected values come from docs/03-data-dictionary.md and the source file fx_rates.csv, never
from the pipeline's own output. On failure, up to 10 offending rows are printed.
"""

import csv
from datetime import timedelta
from decimal import Decimal

import pytest


@pytest.mark.dq
def test_verify_every_late_night_utc_transaction_is_booked_on_the_next_day(main_query):
    """Verify every transaction posted from 21:00 to 23:59 UTC carries the next calendar day as
    its business date. BK-030 | R7 | E1"""
    # How many late-night rows there are to look at. [0][0] takes the number out of the result.
    count_sql = "SELECT COUNT(*) FROM fact_transaction WHERE hour(posted_at_utc) >= 21"
    checked = main_query(count_sql)[0][0]
    # hour() gives 0 to 23, so ">= 21" is 21:00:00 to 23:59:59. CAST(... AS DATE) is the UTC
    # date, and "+ 1" the day after it, which is the date in Kenya (UTC+3) by then.
    wrong = main_query(
        "SELECT transaction_id, posted_at_utc, business_date FROM fact_transaction "
        "WHERE hour(posted_at_utc) >= 21 "
        "AND business_date <> CAST(posted_at_utc AS DATE) + 1 ORDER BY transaction_id"
    )

    # BR-10: none is booked on another day, among more than zero late-night rows.
    assert (checked > 0, len(wrong)) == (True, 0), (
        f"{len(wrong)} of {checked} late-night transactions have another business date, first 10 "
        f"(transaction_id, posted_at_utc, business_date): {wrong[:10]}"
    )


@pytest.mark.dq
def test_verify_every_non_kes_transaction_has_a_rate_and_a_rate_date(main_query):
    """Verify every non-KES transaction found an exchange rate. BK-037 | R4 | E4"""
    # USD, EUR and GBP rows: the ones that need a rate from the treasury file.
    checked = main_query("SELECT COUNT(*) FROM fact_transaction WHERE currency <> 'KES'")[0][0]
    # IS NULL means the cell is empty: no rate was found.
    without = main_query(
        "SELECT transaction_id, currency, fx_rate, fx_rate_date FROM fact_transaction "
        "WHERE currency <> 'KES' AND (fx_rate IS NULL OR fx_rate_date IS NULL) "
        "ORDER BY transaction_id"
    )

    # BR-12: none is missing, among more than zero non-KES rows.
    assert (checked > 0, len(without)) == (True, 0), (
        f"{len(without)} of {checked} non-KES transactions have no rate, first 10: {without[:10]}"
    )


@pytest.mark.dq
def test_verify_each_rate_equals_the_treasury_rate_for_its_rate_date(main_run, main_query):
    """Verify each transaction's rate equals the treasury rate for its rate date.
    BK-038 | R4 | E4"""
    # Read the treasury file ourselves. main_run.input_dir is the folder with the source files.
    with open(main_run.input_dir / "fx_rates.csv", encoding="utf-8", newline="") as file:
        # A lookup table, for example ("USD", "2026-01-02") -> Decimal("129.5000"). Decimal
        # reads the text exactly, with no floating-point rounding.
        treasury = {
            (row["currency"], row["rate_date"]): Decimal(row["rate_to_kes"])
            for row in csv.DictReader(file)  # one dict per line, keyed by the header names
        }
    rows = main_query(
        "SELECT transaction_id, currency, business_date, fx_rate, fx_rate_date "
        "FROM fact_transaction ORDER BY transaction_id"
    )

    # KES has no row in the file, so only the other currencies are compared with it.
    # str() turns the rate date into "2026-01-02", the same text the file uses. .get returns
    # None when the file has no rate for that day, which also counts as a mismatch.
    # Each result: (transaction_id, currency, rate date, rate used, treasury rate).
    wrong_rates = [
        (
            transaction_id,
            currency,
            str(rate_date),
            str(rate),  # the rate the pipeline used
            str(treasury.get((currency, str(rate_date)))),  # the rate in the treasury file
        )
        for transaction_id, currency, _, rate, rate_date in rows
        if currency != "KES" and rate != treasury.get((currency, str(rate_date)))
    ]
    # weekday() is 0 for Monday up to 6 for Sunday, so 5 and 6 are the weekend. This includes
    # KES rows, which record Friday's date too (BR-12).
    weekend = [row for row in rows if row[2].weekday() >= 5]  # row[2] is business_date
    # Going back (weekday - 4) days lands on Friday: 1 day for Saturday, 2 for Sunday.
    wrong_fridays = [
        (transaction_id, str(business_date), str(rate_date))
        for transaction_id, _, business_date, _, rate_date in weekend
        if rate_date != business_date - timedelta(days=business_date.weekday() - 4)
    ]
    non_kes = sum(1 for row in rows if row[1] != "KES")  # row[1] is the currency

    # BR-11 and BR-12: no wrong rate and no wrong Friday, with rows of both kinds to look at.
    assert (non_kes > 0, len(weekend) > 0, len(wrong_rates), len(wrong_fridays)) == (
        True,
        True,
        0,
        0,
    ), (
        f"{len(wrong_rates)} of {non_kes} non-KES rows have a wrong rate, first 10 "
        f"(transaction_id, currency, rate date, rate used, treasury rate): {wrong_rates[:10]}; "
        f"{len(wrong_fridays)} of {len(weekend)} weekend rows have a wrong rate date, first 10 "
        f"(transaction_id, business date, rate date): {wrong_fridays[:10]}"
    )


@pytest.mark.dq
def test_verify_every_money_and_rate_column_is_stored_as_a_decimal(main_query):
    """Verify every money and rate column in the warehouse is stored as a decimal, not
    floating-point. BK-042 | R13 | none"""
    # information_schema.columns is the database's own list of its columns and their types.
    # % in LIKE means "any characters", so '%amount%' also finds amount_kes.
    columns = main_query(
        "SELECT table_name, column_name, data_type FROM information_schema.columns "
        "WHERE column_name LIKE '%amount%' OR column_name LIKE '%balance%' "
        "OR column_name LIKE '%credits%' OR column_name LIKE '%debits%' "
        "OR column_name LIKE 'fx_rate'"
    )
    # '%balance%' also finds balance_date, which is a date and not money, so it is left out.
    found = sorted(column for column in columns if column[1] != "balance_date")

    # Typed in from section 2 of docs/03-data-dictionary.md.
    money, rate = "DECIMAL(18,2)", "DECIMAL(12,4)"
    expected = sorted(
        [
            ("fact_transaction", "amount", money),
            ("fact_transaction", "amount_kes", money),
            ("fact_transaction", "fx_rate", rate),
            ("daily_balance", "opening_balance", money),
            ("daily_balance", "total_credits", money),
            ("daily_balance", "total_debits", money),
            ("daily_balance", "closing_balance", money),
            ("daily_balance", "closing_balance_kes", money),
            ("daily_balance", "fx_rate", rate),
        ]
    )

    # Comparing the whole list also fails if a column is missing, so nothing passes by absence.
    assert found == expected, (
        f"columns not as expected: {[c for c in found if c not in expected]}; "
        f"expected but not found: {[c for c in expected if c not in found]}"
    )
