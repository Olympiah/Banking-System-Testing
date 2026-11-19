"""Step 2: validate rows and quarantine the bad ones (BR-02 to BR-09, BR-04, BR-05).

Every row is checked against the business rules. A row that passes is accepted and goes on to
the next step. A row that fails is quarantined: it becomes a record with the file, the row's
ID, one reason code and the original row as JSON. Quarantine means the rest of the night's data
still loads, and nothing is silently lost: every rejected row can be counted and explained.

Order of validation: customers first, then accounts against the accepted customers, then
transactions against the accepted accounts. Each layer only trusts the one before it. That is
why a transaction of a rejected account is rejected too (unknown_account) instead of being
loaded against an account that is not in the warehouse.

Inside a row, checks run in the order of section 4 of the data dictionary and the first
failure wins, so every rejected row has exactly one reason. A check that needs something that
is missing is skipped: a transaction with an unknown account cannot be checked against that
account's currency or open dates.

Not here: duplicate transaction IDs (step 3) and the 5% threshold (end of step 3).
"""

import json
from dataclasses import dataclass, field

from pipeline.business_date import eat_business_date
from pipeline.config import Config
from pipeline.read import (
    parse_amount,
    parse_date,
    parse_date_of_birth,
    parse_timestamp,
)

# ----------------------------------------------------------------------------------------
# Rejection reason codes (data dictionary, section 4)
# ----------------------------------------------------------------------------------------
DUPLICATE_TRANSACTION_ID = "duplicate_transaction_id"  # used by step 3
INVALID_AMOUNT = "invalid_amount"
UNKNOWN_CURRENCY = "unknown_currency"
CURRENCY_MISMATCH = "currency_mismatch"
UNKNOWN_TRANSACTION_TYPE = "unknown_transaction_type"
INVALID_DIRECTION = "invalid_direction"
UNKNOWN_ACCOUNT = "unknown_account"
UNKNOWN_CUSTOMER = "unknown_customer"
ACCOUNT_NOT_OPEN = "account_not_open"
ACCOUNT_CLOSED = "account_closed"
INVALID_ACCOUNT_STATUS = "invalid_account_status"
INVALID_DATE = "invalid_date"

# ----------------------------------------------------------------------------------------
# Allowed values (data dictionary, section 1)
# ----------------------------------------------------------------------------------------
CURRENCIES = ("KES", "USD", "EUR", "GBP")
DIRECTIONS = ("credit", "debit")

# The direction each type must have (BR-05). A transfer can be either, and a correction takes
# the direction of the transaction it replaces, so neither is in this table.
REQUIRED_DIRECTION = {
    "deposit": "credit",
    "interest": "credit",
    "withdrawal": "debit",
    "fee": "debit",
}
TRANSACTION_TYPES = (*REQUIRED_DIRECTION, "transfer", "correction")


@dataclass
class ValidationResult:
    """What step 2 hands to step 3: accepted rows with their values cleaned, and the rejects."""

    customers: list[dict] = field(default_factory=list)
    accounts: list[dict] = field(default_factory=list)
    transactions: list[dict] = field(default_factory=list)
    # One record per rejected row: source_file, record_id, reason, raw_record.
    rejected: list[dict] = field(default_factory=list)


def rejection_record(source_file: str, id_column: str, row: dict, reason: str) -> dict:
    """The quarantine record for a rejected row. Public because step 3 (dedupe.py) also uses it."""
    return {
        "source_file": source_file,
        "record_id": row.get(id_column),
        # The original row, as it arrived. It is unmasked here: step 6 masks it (BR-17).
        # default=str writes Decimal values (exact amounts) as text, so no digit is lost.
        "raw_record": json.dumps(row, default=str, ensure_ascii=False),
        "reason": reason,
    }


# ----------------------------------------------------------------------------------------
# Customers
# ----------------------------------------------------------------------------------------


def validate_customers(rows: list[dict]) -> tuple[list[dict], list[dict]]:
    """Return (accepted rows, rejection records) for customers.csv.

    The data dictionary gives customers one rejection reason: a date that cannot be read
    (invalid_date). Both date fields are checked, even though the date of birth is never
    loaded, because an unreadable one means the CRM export is damaged.
    """
    accepted, rejected = [], []
    for row in rows:
        updated_at = parse_timestamp(row.get("updated_at"))
        if parse_date_of_birth(row.get("date_of_birth")) is None or updated_at is None:
            rejected.append(rejection_record("customers.csv", "customer_id", row, INVALID_DATE))
        else:
            accepted.append({**row, "updated_at": updated_at})  # keep the cleaned timestamp
    return accepted, rejected


# ----------------------------------------------------------------------------------------
# Accounts
# ----------------------------------------------------------------------------------------


def _account_reason(row: dict, customer_ids: set[str]) -> tuple[str | None, dict]:
    """Return (reason or None, cleaned dates) for one account row."""
    if row.get("customer_id") not in customer_ids:  # BR-07
        return UNKNOWN_CUSTOMER, {}

    # BR-09: an account is closed if and only if it has a closing date.
    closed_text = (row.get("closed_date") or "").strip()
    if (row.get("status") == "closed") != bool(closed_text):
        return INVALID_ACCOUNT_STATUS, {}

    opened = parse_date(row.get("opened_date"))
    closed = parse_date(closed_text) if closed_text else None
    if opened is None or (closed_text and closed is None):
        return INVALID_DATE, {}
    return None, {"opened_date": opened, "closed_date": closed}


def validate_accounts(rows: list[dict], customer_ids: set[str]) -> tuple[list[dict], list[dict]]:
    """Return (accepted rows, rejection records) for accounts.csv.

    `customer_ids` holds only the customers that passed validation, so an account of a rejected
    customer is rejected too.
    """
    accepted, rejected = [], []
    for row in rows:
        reason, dates = _account_reason(row, customer_ids)
        if reason is None:
            accepted.append({**row, **dates})  # dates are now date objects, closed may be None
        else:
            rejected.append(rejection_record("accounts.csv", "account_id", row, reason))
    return accepted, rejected


# ----------------------------------------------------------------------------------------
# Transactions
# ----------------------------------------------------------------------------------------


def _direction_is_valid(row: dict, original_directions: dict[str, str]) -> bool:
    """BR-05: the direction is credit or debit and matches the transaction type."""
    direction = row.get("direction")
    if direction not in DIRECTIONS:
        return False

    txn_type = row.get("txn_type")
    if txn_type in REQUIRED_DIRECTION:
        return direction == REQUIRED_DIRECTION[txn_type]

    if txn_type == "correction":
        # A correction takes the direction of the transaction it replaces. If that original
        # cannot be found (no ID given, or an ID that is not in the file), there is nothing to
        # compare with. BR-15 reports that case in recon_report instead of rejecting the row,
        # so it is accepted here with its direction only checked as credit or debit.
        original = original_directions.get(row.get("reverses_transaction_id"))
        return original is None or direction == original

    return True  # a transfer can be either


def _transaction_reason(
    row: dict, accounts: dict[str, dict], original_directions: dict[str, str]
) -> tuple[str | None, dict]:
    """Return (reason or None, cleaned values) for one transaction row.

    Checks run in the order of section 4 of the data dictionary. The first failure wins.
    """
    amount = parse_amount(row.get("amount"))
    posted_at = parse_timestamp(row.get("posted_at"))
    account = accounts.get(row.get("account_id"))
    currency = row.get("currency")

    if amount is None or amount <= 0:  # BR-02: unreadable, zero or negative
        return INVALID_AMOUNT, {}
    if currency not in CURRENCIES:  # BR-04
        return UNKNOWN_CURRENCY, {}
    if account is not None and currency != account["currency"]:  # BR-04, needs the account
        return CURRENCY_MISMATCH, {}
    if row.get("txn_type") not in TRANSACTION_TYPES:  # BR-05
        return UNKNOWN_TRANSACTION_TYPE, {}
    if not _direction_is_valid(row, original_directions):  # BR-05
        return INVALID_DIRECTION, {}
    if account is None:  # BR-06: never accepted, so also covers the rows of a rejected account
        return UNKNOWN_ACCOUNT, {}

    # BR-08 compares the EAT business date, not the UTC date, with the account's dates. A
    # posting at 22:00 UTC on the closing day belongs to the next day, after the account closed.
    # Needs a readable posting time, so it is skipped when there is none (invalid_date below).
    if posted_at is not None:
        business_date = eat_business_date(posted_at)
        if business_date < account["opened_date"]:
            return ACCOUNT_NOT_OPEN, {}
        if account["closed_date"] is not None and business_date > account["closed_date"]:
            return ACCOUNT_CLOSED, {}

    # invalid_account_status is an account-level rule, so it never applies to a transaction here:
    # such an account was already rejected and its transactions fail on unknown_account above.
    if posted_at is None:
        return INVALID_DATE, {}
    return None, {"amount": amount, "posted_at": posted_at}


def validate_transactions(
    rows: list[dict], accounts: dict[str, dict]
) -> tuple[list[dict], list[dict]]:
    """Return (accepted rows, rejection records) for transactions.json.

    `accounts` maps account ID to the accepted account rows only. Duplicate transaction IDs are
    not checked here: both copies pass this step and step 3 rejects the later one.
    """
    # The direction of every transaction in the file, whatever happens to it, so a correction
    # can be compared with its original. The first occurrence wins if an ID repeats.
    original_directions: dict[str, str] = {}
    for row in rows:
        original_directions.setdefault(row.get("transaction_id"), row.get("direction"))

    accepted, rejected = [], []
    for row in rows:
        reason, cleaned = _transaction_reason(row, accounts, original_directions)
        if reason is None:
            # amount is now an exact Decimal without thousands separators (D10), and the
            # posting time a datetime in UTC. Everything else is as it arrived.
            # source_row keeps the row exactly as it arrived (text amount, original timestamp),
            # because step 3 may still reject this row as a duplicate and its quarantine record
            # must show the original, not the cleaned values.
            accepted.append({**row, **cleaned, "source_row": row})
        else:
            rejected.append(rejection_record("transactions.json", "transaction_id", row, reason))
    return accepted, rejected


# ----------------------------------------------------------------------------------------
# All three layers
# ----------------------------------------------------------------------------------------


def validate_all(
    customer_rows: list[dict],
    account_rows: list[dict],
    transaction_rows: list[dict],
    config: Config,
) -> ValidationResult:
    """Run step 2 on all three files, each layer against the accepted rows of the one above.

    With fault F8 on, the bad rows are still kept out of the accepted rows, but no rejection
    record is made for them: they vanish without a trace instead of going to rejected_records.
    """
    customers, rejected_customers = validate_customers(customer_rows)
    customer_ids = {row["customer_id"] for row in customers}

    accounts, rejected_accounts = validate_accounts(account_rows, customer_ids)
    accounts_by_id = {row["account_id"]: row for row in accounts}

    transactions, rejected_transactions = validate_transactions(transaction_rows, accounts_by_id)

    rejected = rejected_customers + rejected_accounts + rejected_transactions
    if config.fault_on("F8"):
        # F8: silently drop bad rows. The rows are already out of the accepted lists above; here
        # the record that would explain them is thrown away too, so nothing counts them.
        rejected = []

    return ValidationResult(
        customers=customers,
        accounts=accounts,
        transactions=transactions,
        rejected=rejected,
    )
