"""Step 8: reconcile the source files with the warehouse and build recon_report (BR-19, BR-20).

Reconciliation answers one question: did everything that arrived end up either loaded or
quarantined, with nothing lost and nothing counted twice? For each check:

    difference = source_value - warehouse_value - rejected_value      (zero means it passed)

The check is only worth anything if the three numbers come from three separate places. The
source figure is counted from the rows exactly as they were read from the files, the warehouse
figure from the rows that were loaded, and the rejected figure from the rejection records. If
two of them were counted from the same list they would always agree and the check could never
fail, which defeats its purpose.

There are exactly eight checks, in this order (docs/04-expected-results.md, EX-41 to EX-48).
"""

import json
from collections import Counter
from decimal import Decimal

from pipeline.read import parse_amount
from pipeline.validate import CURRENCIES

TWO_PLACES = Decimal("0.01")  # recon_report values are Decimal (18, 2)


def _value(number) -> Decimal:
    """A count or a total as a Decimal with 2 decimal places, as the recon_report columns are."""
    return Decimal(number).quantize(TWO_PLACES)


def _check(check_name: str, source, warehouse, rejected) -> dict:
    """One recon_report row. The difference and the pass flag are worked out here, once."""
    source_value, warehouse_value, rejected_value = (
        _value(source),
        _value(warehouse),
        _value(rejected),
    )
    difference = source_value - warehouse_value - rejected_value  # BR-19 / BR-20
    return {
        "check_name": check_name,
        "source_value": source_value,
        "warehouse_value": warehouse_value,
        "rejected_value": rejected_value,
        "difference": difference,
        "passed": difference == 0,  # passes only when nothing is missing or double counted
    }


def _rejected_rows(rejected: list[dict], source_file: str) -> list[dict]:
    """The original rows (read back from raw_record JSON) of the rejections of one file."""
    return [json.loads(r["raw_record"]) for r in rejected if r["source_file"] == source_file]


def _total_by_currency(rows: list[dict]) -> Counter:
    """Sum of the readable amounts per currency code, for the four known currencies only.

    A row with an unknown currency code goes in no total (it is still counted in
    transaction_count). A row whose amount cannot be read adds nothing, the same on every side,
    so it cannot cause a difference by itself. Money stays exact: Decimal, never float.
    """
    totals: Counter = Counter()
    for row in rows:
        amount = parse_amount(row.get("amount"))  # exact Decimal, or None if unreadable
        if row.get("currency") in CURRENCIES and amount is not None:
            totals[row["currency"]] += amount
    return totals


def _is_transfer_debit(row: dict) -> bool:
    return row.get("txn_type") == "transfer" and row.get("direction") == "debit"


def _matched_transfer_debits(loaded_transactions: list[dict]) -> int:
    """How many loaded transfer debits have a matching transfer credit (BR-16).

    A match is a loaded transfer credit on the debit's counterparty account with the same amount,
    currency and business date. One credit matches one debit: two identical debits need two
    credits, so a credit cannot vouch for the same money twice.
    """
    # Count the available credits by the four things a debit must match: account, amount, currency, date.
    credits_available = Counter(
        (row["account_id"], row["amount"], row["currency"], row["business_date"])
        for row in loaded_transactions
        if row["txn_type"] == "transfer" and row["direction"] == "credit"
    )
    matched = 0
    for row in loaded_transactions:
        if not _is_transfer_debit(row):
            continue
        key = (row["counterparty_account_id"], row["amount"], row["currency"], row["business_date"])
        if credits_available[key] > 0:  # a credit is still free for this debit
            credits_available[key] -= 1  # use it up
            matched += 1
    return matched


def reconcile(
    *,
    source_customers: list[dict],
    source_accounts: list[dict],
    source_transactions: list[dict],
    loaded_customers: list[dict],
    loaded_accounts: list[dict],
    loaded_transactions: list[dict],
    rejected: list[dict],
) -> list[dict]:
    """Return the eight recon_report rows.

    `source_*` are the rows exactly as read from the three source files, `loaded_*` are the rows
    that will be loaded into the warehouse, and `rejected` is every quarantine record. Nothing
    is changed, and the three groups are never counted from the same list.
    """
    checks = []

    # Row counts (BR-19): rows in each file = rows loaded + rows rejected.
    for name, source, loaded, file_name in (
        ("customer_count", source_customers, loaded_customers, "customers.csv"),
        ("account_count", source_accounts, loaded_accounts, "accounts.csv"),
        ("transaction_count", source_transactions, loaded_transactions, "transactions.json"),
    ):
        rejected_in_file = sum(1 for record in rejected if record["source_file"] == file_name)
        checks.append(_check(name, len(source), len(loaded), rejected_in_file))

    # Totals per currency (BR-20), in the ORIGINAL currency, not converted: a USD total is a sum
    # of USD amounts. The rejected side is read back from the rejected transactions' raw_record.
    source_totals = _total_by_currency(source_transactions)
    loaded_totals = _total_by_currency(loaded_transactions)
    rejected_totals = _total_by_currency(_rejected_rows(rejected, "transactions.json"))
    for currency in CURRENCIES:
        checks.append(
            _check(
                f"total_amount_{currency}",
                source_totals[currency],
                loaded_totals[currency],
                rejected_totals[currency],
            )
        )

    # Transfer pairs (BR-16): every transfer debit should have a matching credit. Source counts
    # all transfer debits in the file, warehouse only the loaded ones that have a match, rejected
    # the rejected transfer debits. A loaded debit with no credit is in neither of the last two,
    # so it shows up as a non-zero difference.
    checks.append(
        _check(
            "transfer_pairs",
            sum(1 for row in source_transactions if _is_transfer_debit(row)),
            _matched_transfer_debits(loaded_transactions),
            sum(
                1
                for row in _rejected_rows(rejected, "transactions.json")
                if _is_transfer_debit(row)
            ),
        )
    )
    return checks
