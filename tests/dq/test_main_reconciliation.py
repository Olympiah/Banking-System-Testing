"""Main dataset: the reconciliation report (BK-066, BK-067, BK-068, BK-070).

main_query (tests/conftest.py) runs SQL on the warehouse built from the full-size main dataset.
BK-068 and BK-070 add up the source totals here, straight from transactions.json, so the
figures in recon_report are never used to check themselves. Each test counts what it examined,
and prints up to 10 offending rows on failure.
"""

import json
import re
from decimal import Decimal

import pytest

CURRENCIES = ["EUR", "GBP", "KES", "USD"]  # the four allowed codes, in alphabetical order

# An amount written as text: an optional minus sign, then either plain digits ("1250.00") or
# digits in groups of three with commas ("1,250.00"), then optional decimals.
TEXT_AMOUNT = re.compile(r"-?(\d+|\d{1,3}(,\d{3})+)(\.\d+)?")


def _source_totals(input_dir):
    """Add up the amounts in transactions.json per currency.

    Returns (totals, counted): {currency: total} and {currency: number of amounts added}.
    Every readable amount counts, including zero and negative ones and both copies of a
    duplicate. An unreadable amount adds nothing, and a row with an unknown currency code goes
    in no total.
    """
    text = (input_dir / "transactions.json").read_text(encoding="utf-8")
    # parse_float and parse_int make every JSON number an exact Decimal, never a float.
    records = json.loads(text, parse_float=Decimal, parse_int=Decimal)
    totals = {currency: Decimal("0.00") for currency in CURRENCIES}
    counted = {currency: 0 for currency in CURRENCIES}
    for record in records:
        amount = record.get("amount")
        if isinstance(amount, str):  # the amounts sent as text (D10)
            if not TEXT_AMOUNT.fullmatch(amount.strip()):
                continue  # unreadable: skip this record
            amount = Decimal(amount.strip().replace(",", ""))  # "1,250.00" -> 1250.00
        currency = record.get("currency")
        if isinstance(amount, Decimal) and currency in totals:
            totals[currency] += amount
            counted[currency] += 1
    return totals, counted


def _recon_totals(query):
    """The four total_amount rows of recon_report as {currency: (source, warehouse, rejected,
    difference, passed)}."""
    rows = query(
        "SELECT check_name, source_value, warehouse_value, rejected_value, difference, passed "
        "FROM recon_report WHERE check_name LIKE 'total_amount_%'"
    )
    # row[0] is such as "total_amount_USD"; the last three characters are the currency. row[1:]
    # is everything after the name.
    return {row[0][-3:]: row[1:] for row in rows}


@pytest.mark.dq
def test_verify_an_unmatched_transfer_debit_is_flagged_in_recon_report(main_query, main_manifest):
    """Verify an unmatched transfer debit is flagged in recon_report. BK-066 | R14 | D12"""
    # The transfer debits the generator planted with no matching credit.
    planted = sorted(
        entry["record_id"] for entry in main_manifest["entries"] if entry["id"] == "D12"
    )
    # The reconciliation row for transfers. [] if it is missing.
    check = main_query(
        "SELECT difference, passed FROM recon_report WHERE check_name = 'transfer_pairs'"
    )
    # Which loaded transfer debits have no credit. A credit matches a debit when it is on the
    # debit's counterparty account with the same amount, currency and business date (BR-16).
    # row_number() numbers identical debits 1, 2, ... and identical credits the same way, so
    # one credit can only match one debit. A debit whose LEFT JOIN finds nothing is unmatched.
    unmatched = [
        row[0]
        for row in main_query(
            "WITH debits AS (SELECT transaction_id, counterparty_account_id AS receiver, "
            "amount, currency, business_date, row_number() OVER (PARTITION BY "
            "counterparty_account_id, amount, currency, business_date ORDER BY transaction_id) "
            "AS n FROM fact_transaction WHERE txn_type = 'transfer' AND direction = 'debit'), "
            "credits AS (SELECT account_id AS receiver, amount, currency, business_date, "
            "row_number() OVER (PARTITION BY account_id, amount, currency, business_date "
            "ORDER BY transaction_id) AS n FROM fact_transaction "
            "WHERE txn_type = 'transfer' AND direction = 'credit') "
            "SELECT d.transaction_id FROM debits d LEFT JOIN credits c "
            "USING (receiver, amount, currency, business_date, n) "
            "WHERE c.receiver IS NULL ORDER BY d.transaction_id"
        )
    ]
    not_planted = sorted(set(unmatched) - set(planted))  # unmatched but not in the manifest
    not_found = sorted(set(planted) - set(unmatched))  # in the manifest but not unmatched

    # 10 D12 entries; recon_report shows that difference and passed = false; and the unmatched
    # debits are exactly the planted ones.
    assert (len(planted), check, not_planted, not_found) == (
        10,
        [(len(planted), False)],
        [],
        [],
    ), (
        f"{len(planted)} D12 entries; transfer_pairs (difference, passed): {check}; unmatched "
        f"but not planted, first 10: {not_planted[:10]}; planted but not unmatched, first 10: "
        f"{not_found[:10]}"
    )


@pytest.mark.dq
def test_verify_rows_in_each_source_file_equal_rows_loaded_plus_rejected(main_query):
    """Verify that for each source file, rows in the file = rows loaded + rows rejected.
    BK-067 | R1 | none"""
    rows = main_query(
        "SELECT check_name, source_value, warehouse_value, rejected_value, difference, passed "
        "FROM recon_report "
        "WHERE check_name IN ('customer_count', 'account_count', 'transaction_count') "
        "ORDER BY check_name"
    )
    # How many of the three checks counted at least one source row: proof of something examined.
    examined = sum(1 for row in rows if row[1] > 0)  # row[1] is source_value
    # (check name, difference, passed) for each row; BR-19 wants difference 0 and passed true.
    results = [(row[0], row[4], row[5]) for row in rows]
    expected = [
        ("account_count", 0, True),
        ("customer_count", 0, True),
        ("transaction_count", 0, True),
    ]

    assert (examined, results) == (3, expected), (
        f"(check, source, warehouse, rejected, difference, passed): {rows[:10]}"
    )


@pytest.mark.dq
def test_verify_each_currencys_source_total_equals_loaded_plus_rejected(main_run, main_query):
    """Verify that for each currency, the source total = loaded total + rejected total, to the
    cent. BK-068 | R1 | D1"""
    totals, counted = _source_totals(main_run.input_dir)  # added up from the source file
    recon = _recon_totals(main_query)

    problems = []
    for currency in CURRENCIES:
        if currency not in recon:
            problems.append((currency, "no row in recon_report"))
            continue
        _, warehouse, rejected, difference, passed = recon[currency]
        # Our own source total minus what recon_report says was loaded and rejected (BR-20).
        gap = totals[currency] - warehouse - rejected
        if (gap, difference, passed) != (0, 0, True):
            problems.append(
                (currency, totals[currency], warehouse, rejected, gap, difference, passed)
            )

    # min(counted.values()) > 0: every currency had amounts in the source to add up.
    assert (min(counted.values()) > 0, problems) == (True, []), (
        f"amounts counted per currency: {counted}; problems (currency, source total, loaded, "
        f"rejected, source - loaded - rejected, difference, passed): {problems[:10]}"
    )


@pytest.mark.dq
def test_verify_the_recon_source_totals_equal_independently_calculated_totals(main_run, main_query):
    """Verify the recon totals are independently correct, not just self-consistent.
    BK-070 | R1 | none"""
    totals, counted = _source_totals(main_run.input_dir)  # added up from the source file
    recon = _recon_totals(main_query)
    # source_value is the first item of each recon tuple.
    reported = {currency: values[0] for currency, values in recon.items()}
    # (currency, our total, recon's source_value) wherever the two differ.
    different = [
        (currency, str(totals[currency]), str(reported.get(currency)))
        for currency in CURRENCIES
        if reported.get(currency) != totals[currency]
    ]

    # BR-20: no currency differs, and every currency had amounts to add up.
    assert (min(counted.values()) > 0, different) == (True, []), (
        f"amounts counted per currency: {counted}; (currency, independent total, recon "
        f"source_value): {different[:10]}"
    )
