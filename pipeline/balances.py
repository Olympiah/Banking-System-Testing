"""Step 7: calculate the daily balance of every loaded account (BR-13, BR-14, BR-15).

daily_balance has one row per account per day the account is open, including days with no
transactions. Each day follows one equation: closing = opening + credits - debits, and the next
day opens with this day's close. Because every day is built from the one before, a single wrong
transaction would carry forward into every later day, which is why this table is checked so
closely.

Which days get a row: from the later of the account's opened_date and the first date in
fx_rates.csv, to the earlier of its closed_date and the last date in fx_rates.csv. The closing
day itself gets a row, because that is the day the account's last transactions land.

Fault F5 breaks this step on purpose: it counts reversed transactions.
"""

from datetime import date, timedelta
from decimal import Decimal

from pipeline.config import Config
from pipeline.fx import (
    AMOUNT_PLACES,
    KES_RATE,
    clean_rates,
    raise_if_missing,
    rate_date_for,
    to_kes,
)

ZERO = Decimal("0.00")


def _totals_by_account_and_day(
    transactions: list[dict], count_reversed: bool
) -> dict[tuple[str, date], list[Decimal]]:
    """Add up credits and debits per (account, business date): {key: [credits, debits]}.

    A reversed transaction was posted in error and does not count towards a balance (BR-15). Its
    correction is a separate, ordinary transaction and counts on its own business date, so no
    special handling is needed for corrections here. `count_reversed` is only for fault F5.
    """
    totals: dict[tuple[str, date], list[Decimal]] = {}
    for row in transactions:
        if row["status"] == "reversed" and not count_reversed:
            continue
        credits_and_debits = totals.setdefault(
            (row["account_id"], row["business_date"]), [ZERO, ZERO]
        )
        # direction is "credit" or "debit": step 2 has already rejected anything else.
        position = 0 if row["direction"] == "credit" else 1
        credits_and_debits[position] += row["amount"]
    return totals


def _days_open(account: dict, first_rate_date: date, last_rate_date: date) -> list[date]:
    """Every date the account gets a row, oldest first. Empty if it was never open in the period."""
    first_day = max(account["opened_date"], first_rate_date)
    last_day = last_rate_date
    if account["closed_date"] is not None:
        last_day = min(account["closed_date"], last_rate_date)  # the closing day is included
    return [first_day + timedelta(days=n) for n in range((last_day - first_day).days + 1)]


def calculate_daily_balances(
    accounts: list[dict], transactions: list[dict], rate_rows: list[dict], config: Config
) -> list[dict]:
    """Return one daily_balance row per account per open day.

    `accounts` are the accounts accepted by step 2 (dates already read as dates). `transactions`
    are the rows after step 5, so each has a business_date. `rate_rows` are the rows of
    fx_rates.csv. Raises RunError(missing_fx_rate) before building anything if a rate a balance
    needs is missing. The input rows are not changed.
    """
    rates = clean_rates(rate_rows)
    if not rates:
        return []  # no rate dates means no period to build balances for
    first_rate_date = min(rate_date for rate_date, _ in rates)
    last_rate_date = max(rate_date for rate_date, _ in rates)

    days_by_account = {
        account["account_id"]: _days_open(account, first_rate_date, last_rate_date)
        for account in accounts
    }

    # Stop first, build second: collect every rate the balances need (a weekend day needs
    # Friday's) and stop the run with the same message as step 5 if any is absent. KES needs none.
    needed = {
        (rate_date_for(day), account["currency"])
        for account in accounts
        if account["currency"] != "KES"
        for day in days_by_account[account["account_id"]]
    }
    raise_if_missing(rates, needed)

    totals = _totals_by_account_and_day(transactions, config.fault_on("F5"))  # F5: count reversed

    rows = []
    for account in accounts:
        # The first day opens with the balance from the source file (BR-13). Every later day
        # opens with the closing balance of the day before, so the chain is never broken.
        opening = Decimal(account["opening_balance"]).quantize(AMOUNT_PLACES)
        for day in days_by_account[account["account_id"]]:
            credits_, debits = totals.get((account["account_id"], day), (ZERO, ZERO))
            closing = opening + credits_ - debits

            # The rate for the day, with the weekend rule: Saturday and Sunday use Friday's.
            if account["currency"] == "KES":
                rate = KES_RATE
            else:
                rate = rates[(rate_date_for(day), account["currency"])]

            rows.append(
                {
                    "account_id": account["account_id"],
                    "balance_date": day,
                    "opening_balance": opening,
                    "total_credits": credits_,
                    "total_debits": debits,
                    "closing_balance": closing,
                    "currency": account["currency"],
                    "fx_rate": rate,
                    "closing_balance_kes": to_kes(closing, rate),
                }
            )
            opening = closing  # tomorrow opens with today's close
    return rows
