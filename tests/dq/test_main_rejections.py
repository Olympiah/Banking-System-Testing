"""Main dataset: bad rows are quarantined with the right reason (BK-004 to BK-010, BK-013,
BK-014, BK-019, BK-022).

Two fixtures from tests/conftest.py are used:
- main_query runs SQL on the warehouse built from the full-size main dataset.
- main_manifest is the generator's list of what it planted and where. It says which IDs to look
  up. The expected reason codes are typed in from docs/05-defect-catalogue.md and
  docs/03-data-dictionary.md, never read from the pipeline's output.
"""

import csv
import json
from collections import Counter

import pytest

# The 12 reason codes, typed in from section 4 of docs/03-data-dictionary.md.
ALLOWED_REASONS = {
    "duplicate_transaction_id",
    "invalid_amount",
    "unknown_currency",
    "currency_mismatch",
    "unknown_transaction_type",
    "invalid_direction",
    "unknown_account",
    "unknown_customer",
    "account_not_open",
    "account_closed",
    "invalid_account_status",
    "invalid_date",
}


def _planted_ids(manifest, defect_id, source_file="transactions.json", detail_start=""):
    """The IDs of the rows the generator planted for one defect in one source file.

    For example, _planted_ids(manifest, "D6", detail_start="zero amount") returns the IDs of the
    D6 transactions whose manifest detail begins with "zero amount", leaving out the negative ones.
    """
    return [
        entry["record_id"]  # the transaction_id or account_id of the planted row
        for entry in manifest["entries"]  # one entry per planted row
        if entry["id"] == defect_id  # only this defect, such as "D6"
        and entry["file"] == source_file  # only rows planted in this source file
        # Every text starts with "", so the default keeps all rows of the defect.
        and entry["detail"].startswith(detail_start)
    ]


def _assert_quarantined(query, ids, reason, source_file, table, id_column):
    """Check that none of the IDs was loaded and each is rejected exactly once with `reason`.

    For example, ids=["T0040001"], reason="invalid_amount", table="fact_transaction" means:
    T0040001 is not in fact_transaction, and rejected_records holds it once, as invalid_amount.
    """
    # Without this, an empty list of planted IDs would pass because there was nothing to check.
    assert ids, f"the manifest lists no planted rows for reason {reason} in {source_file}"

    # Planted IDs that reached the warehouse table anyway. list_contains(?, column) is true when
    # the column's value is in the Python list passed for the ? mark. table and id_column are
    # fixed names typed in by the tests below, so putting them into the SQL text is safe.
    loaded = query(f"SELECT {id_column} FROM {table} WHERE list_contains(?, {id_column})", [ids])
    # Every rejected_records row for the planted IDs, with the reason the pipeline gave.
    rejected = query(
        "SELECT record_id, reason FROM rejected_records "
        "WHERE source_file = ? AND list_contains(?, record_id)",
        [source_file, ids],  # first ? is the file name, second ? is the list of IDs
    )

    # Counter counts how many times each (ID, reason) pair appears. What we want: each once.
    expected = Counter((record_id, reason) for record_id in ids)
    found = Counter(rejected)
    # Subtracting Counters leaves only the difference: pairs that should be there and are not,
    # and pairs that are there but should not be (wrong reason, or a second copy).
    missing = sorted((expected - found).elements())
    unexpected = sorted((found - expected).elements())

    assert (loaded, missing, unexpected) == ([], [], []), (
        f"{len(ids)} planted rows. Loaded into {table}: {sorted(loaded)}; "
        f"missing from rejected_records: {missing}; unexpected rejected rows: {unexpected}"
    )


@pytest.mark.dq
def test_verify_a_transaction_with_a_zero_amount_is_rejected(main_query, main_manifest):
    """Verify a transaction with a zero amount is rejected with reason invalid_amount.
    BK-004 | R8 | D6"""
    ids = _planted_ids(main_manifest, "D6", detail_start="zero amount")  # D6 zero rows only
    # BR-02: rejected as invalid_amount, and absent from fact_transaction.
    _assert_quarantined(
        main_query, ids, "invalid_amount", "transactions.json", "fact_transaction", "transaction_id"
    )


@pytest.mark.dq
def test_verify_a_transaction_with_a_negative_amount_is_rejected(main_query, main_manifest):
    """Verify a transaction with a negative amount is rejected with reason invalid_amount.
    BK-005 | R8 | D6"""
    ids = _planted_ids(main_manifest, "D6", detail_start="negative amount")  # D6 negative rows
    # BR-02: rejected as invalid_amount, and absent from fact_transaction.
    _assert_quarantined(
        main_query, ids, "invalid_amount", "transactions.json", "fact_transaction", "transaction_id"
    )


@pytest.mark.dq
def test_verify_a_transaction_with_currency_ksh_is_rejected(main_query, main_manifest):
    """Verify a transaction with currency code KSH is rejected with reason unknown_currency.
    BK-006 | R8 | D7"""
    # The trailing space stops the match at the end of the code.
    ids = _planted_ids(main_manifest, "D7", detail_start="currency written as KSH ")
    # BR-04: rejected as unknown_currency, and absent from fact_transaction.
    _assert_quarantined(
        main_query,
        ids,
        "unknown_currency",
        "transactions.json",
        "fact_transaction",
        "transaction_id",
    )


@pytest.mark.dq
def test_verify_a_transaction_with_currency_us_dollar_sign_is_rejected(main_query, main_manifest):
    """Verify a transaction with currency code US$ is rejected with reason unknown_currency.
    BK-007 | R8 | D7"""
    ids = _planted_ids(main_manifest, "D7", detail_start="currency written as US$ ")
    # BR-04: rejected as unknown_currency, and absent from fact_transaction.
    _assert_quarantined(
        main_query,
        ids,
        "unknown_currency",
        "transactions.json",
        "fact_transaction",
        "transaction_id",
    )


@pytest.mark.dq
def test_verify_a_transaction_with_type_refund_is_rejected(main_query, main_manifest):
    """Verify a transaction with type refund is rejected with reason unknown_transaction_type.
    BK-008 | R8 | D8"""
    ids = _planted_ids(main_manifest, "D8")  # every D8 row is a "refund"
    # BR-05: rejected as unknown_transaction_type, and absent from fact_transaction.
    _assert_quarantined(
        main_query,
        ids,
        "unknown_transaction_type",
        "transactions.json",
        "fact_transaction",
        "transaction_id",
    )


@pytest.mark.dq
def test_verify_a_transaction_for_an_unknown_account_is_rejected(main_query, main_manifest):
    """Verify a transaction for an account that does not exist is rejected with reason
    unknown_account. BK-009 | R10 | D2"""
    ids = _planted_ids(main_manifest, "D2")  # transactions on made-up account IDs
    # BR-06: rejected as unknown_account, and absent from fact_transaction.
    _assert_quarantined(
        main_query,
        ids,
        "unknown_account",
        "transactions.json",
        "fact_transaction",
        "transaction_id",
    )


@pytest.mark.dq
def test_verify_an_account_of_an_unknown_customer_is_rejected(main_query, main_manifest):
    """Verify an account whose customer is not in customers.csv is rejected with reason
    unknown_customer. BK-010 | R10 | D3"""
    # D3 plants rows in two files: the bad accounts, and the transactions posted on them.
    account_ids = _planted_ids(main_manifest, "D3", source_file="accounts.csv")
    transaction_ids = _planted_ids(main_manifest, "D3", source_file="transactions.json")

    # BR-07: the account is not in dim_account and is rejected as unknown_customer.
    _assert_quarantined(
        main_query, account_ids, "unknown_customer", "accounts.csv", "dim_account", "account_id"
    )
    # The other half of the same expected result: because the account was never loaded, each of
    # its transactions is rejected as unknown_account.
    _assert_quarantined(
        main_query,
        transaction_ids,
        "unknown_account",
        "transactions.json",
        "fact_transaction",
        "transaction_id",
    )


@pytest.mark.dq
def test_verify_a_transaction_after_its_account_closed_is_rejected(main_query, main_manifest):
    """Verify a transaction dated after its account closed is rejected with reason
    account_closed. BK-013 | R11 | D4"""
    ids = _planted_ids(main_manifest, "D4")  # transactions dated after the closed_date
    # BR-08: rejected as account_closed, and absent from fact_transaction.
    _assert_quarantined(
        main_query, ids, "account_closed", "transactions.json", "fact_transaction", "transaction_id"
    )


@pytest.mark.dq
def test_verify_a_transaction_before_its_account_opened_is_rejected(main_query, main_manifest):
    """Verify a transaction dated before its account opened is rejected with reason
    account_not_open. BK-014 | R11 | D5"""
    ids = _planted_ids(main_manifest, "D5")  # transactions dated before the opened_date
    # BR-08: rejected as account_not_open, and absent from fact_transaction.
    _assert_quarantined(
        main_query,
        ids,
        "account_not_open",
        "transactions.json",
        "fact_transaction",
        "transaction_id",
    )


@pytest.mark.dq
def test_verify_every_rejected_row_has_a_reason_code_from_the_data_dictionary(main_query):
    """Verify every rejected row carries a reason code from the data dictionary.
    BK-019 | R8 | none"""
    # Every rejected row, with enough columns to find it again if it is wrong.
    rows = main_query("SELECT source_file, record_id, reason FROM rejected_records")
    # row[2] is the reason. An empty value arrives as None or "", and neither is in the allowed
    # set, so missing reasons are caught by the same line.
    offending = [row for row in rows if row[2] not in ALLOWED_REASONS]

    # len(rows) > 0: main has planted bad rows, so an empty table must not pass.
    assert (len(rows) > 0, offending) == (True, []), (
        f"{len(rows)} rejected rows checked; rows with a reason not in the list: {offending}"
    )


@pytest.mark.dq
def test_verify_the_main_run_completes_with_at_most_5_percent_of_each_file_rejected(
    main_run, main_query
):
    """Verify the main dataset run completes with less than 5% of each source file rejected.
    BK-022 | R1 | none"""
    # Count the rows of each source file straight from the file, not from the pipeline.
    # main_run.input_dir is the generated folder that holds the four source files.
    source_rows = {}
    for name in ("customers.csv", "accounts.csv", "fx_rates.csv"):
        # newline="" is what Python's csv module asks for; DictReader skips the header line.
        with open(main_run.input_dir / name, encoding="utf-8", newline="") as file:
            source_rows[name] = sum(1 for _ in csv.DictReader(file))  # 1 for each data row
    # transactions.json is one JSON array, so its length is the number of transactions.
    text = (main_run.input_dir / "transactions.json").read_text(encoding="utf-8")
    source_rows["transactions.json"] = len(json.loads(text))

    # dict() turns [("accounts.csv", 3), ...] into {"accounts.csv": 3, ...}. A file with no
    # rejected rows has no entry.
    rejected = dict(
        main_query("SELECT source_file, COUNT(*) FROM rejected_records GROUP BY source_file")
    )
    # Files over the limit, as {file: (rejected, source rows)}. "rejected * 100 > rows * 5" is
    # "rejected / rows > 0.05" in whole numbers, so exactly 5% is allowed (BR-21) with no float
    # rounding. .get(name, 0) gives 0 for a file with no entry.
    over_limit = {
        name: (rejected.get(name, 0), rows)
        for name, rows in source_rows.items()
        if rejected.get(name, 0) * 100 > rows * 5
    }

    # sum(rejected.values()) > 0: main has planted bad rows, so "nothing rejected at all" would
    # mean there was nothing to measure, and must not pass.
    assert (main_run.result.status, over_limit, sum(rejected.values()) > 0) == (
        "completed",
        {},
        True,
    ), (
        f"status: {main_run.result.status}; files over 5% (rejected, rows): {over_limit}; "
        f"rejected per file: {rejected}; rows per file: {source_rows}"
    )
