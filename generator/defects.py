"""Planted data defects. Each takes clean rows and returns changed copies plus what it planted.

A planted defect is bad (or awkward) data put into the source files on purpose, so the tests
have something to catch. Each defect function:
  1. copies the clean rows (the clean data is never changed in place),
  2. changes a chosen set of rows,
  3. records every change in a `planted` list, which becomes the defect manifest later. The
     manifest says exactly what was planted and where, so the tests can find the planted rows.
     The detection rate comes from the test results.
"""

import bisect
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from generator import config, writers
from generator.clean_data import _draw_amount, _random_date, make_rng
from generator.money import amount_from_cents


def _share(n: int, percent: int) -> int:
    """percent of n, rounded half up, in whole numbers."""
    # Integer maths only (no 0.1 * n), so the count is exact and the same on every machine.
    return (n * percent + 50) // 100


def apply_d10(customers: list[dict], transactions: list[dict]) -> tuple[list, list, list]:
    """D10: messy formats that must be cleaned and loaded, never rejected.

    About 10% of amounts of 1,000 or more become text with thousands separators ("1,250.00"),
    and about 30% of customers' dates of birth become DD/MM/YYYY (the rest stay YYYY-MM-DD).
    Returns the changed customers, the changed transactions and one entry per planted row.
    """
    # Own random stream for D10, so changing this defect never shifts the clean data.
    rng = make_rng("D10")
    # Copy every row so the caller's clean data is left untouched.
    customers = [dict(row) for row in customers]
    transactions = [dict(row) for row in transactions]
    planted = []

    # Part 1: amounts as text. Only amounts of 1,000 or more, because only those have a
    # thousands separator to write. rng.sample picks exactly 10% of them, without repeats.
    large = [i for i, t in enumerate(transactions) if t["amount"] >= config.D10_AMOUNT_MIN]
    for i in sorted(rng.sample(large, _share(len(large), config.D10_AMOUNT_TEXT_PERCENT))):
        # ",.2f" on a Decimal adds the separators and keeps 2 decimals, exactly (no float).
        transactions[i]["amount"] = f"{transactions[i]['amount']:,.2f}"
        planted.append(
            {
                "id": "D10",
                "kind": "defect",
                "file": "transactions.json",
                "record_id": transactions[i]["transaction_id"],
                "expected_reason": None,  # nothing is rejected: the pipeline must clean it
                "detail": f"amount written as text with thousands separators: "
                f'"{transactions[i]["amount"]}"',
            }
        )

    # Part 2: dates of birth. 30% of customers get DD/MM/YYYY. The rest keep YYYY-MM-DD,
    # which the writer produces. The pipeline has to read both formats.
    n_dob = _share(len(customers), config.D10_DOB_DDMMYYYY_PERCENT)
    for i in sorted(rng.sample(range(len(customers)), n_dob)):
        customers[i]["date_of_birth"] = customers[i]["date_of_birth"].strftime("%d/%m/%Y")
        planted.append(
            {
                "id": "D10",
                "kind": "defect",
                "file": "customers.csv",
                "record_id": customers[i]["customer_id"],
                "expected_reason": None,
                "detail": f"date_of_birth written as DD/MM/YYYY: {customers[i]['date_of_birth']}",
            }
        )
    return customers, transactions, planted


# ---------------------------------------------------------------------------------------------
# D1-D8 and D12: the defects that come with the main dataset.
#
# Design rule: each one ADDS new rows (or accounts). No clean row is ever changed, so the rows
# that should load are exactly the clean data. D1 adds a copy of a clean row, and D12 adds
# transfer debits that load.
# ---------------------------------------------------------------------------------------------

CURRENCIES = list(config.CURRENCY_PERCENT)
PLAIN_TYPES = ["deposit", "withdrawal", "fee"]  # types with no counterparty and no restrictions


def _defect_entry(defect_id: str, file: str, record_id: str, reason: str | None, detail: str):
    """Builds one manifest entry (id, kind, file, record_id, expected_reason, detail).

    Every planted row gets one, so the tests can find the planted rows.
    """
    return {
        "id": defect_id,
        "kind": "defect",
        "file": file,
        "record_id": record_id,
        "expected_reason": reason,  # None: loads, and is flagged in recon_report (D12)
        "detail": detail,
    }


def _amount_of(row: dict) -> Decimal:
    """Returns a transaction's amount as a number.

    D10 turns some amounts into text like "1,250.00", so this strips the comma.
    D12 needs it to add up balances.
    """
    amount = row["amount"]
    return Decimal(amount.replace(",", "")) if isinstance(amount, str) else amount


def _direction(txn_type: str) -> str:
    """Applies BR-05: withdrawals and fees are debits, everything else is a credit."""
    return "debit" if txn_type in ("withdrawal", "fee") else "credit"  # BR-05


def _open_day(account: dict, rng) -> date:
    """Picks a random day in the period on which the account is open, so a planted row is
    otherwise valid."""
    first = max(account["opened_date"], config.PERIOD_START)
    last = min(account["closed_date"] or config.PERIOD_END, config.PERIOD_END)
    return first + timedelta(days=rng.randint(0, (last - first).days))


def _time_on(day: date, rng) -> datetime:
    """Picks a daytime posting time on the given day.

    It never returns exactly 20:59:59, so a planted row can't be mistaken for an E1 boundary row.
    """
    seconds = rng.randint(config.POSTING_SECONDS_FROM, config.POSTING_SECONDS_TO - 1)
    return datetime.combine(day, datetime.min.time()) + timedelta(seconds=seconds)


def apply_main_defects(
    customers: list[dict], accounts: list[dict], transactions: list[dict], switches: dict
) -> tuple[list[dict], list[dict], list[dict]]:
    """Plant D1-D8 and D12 (each only if its switch is on). Returns the accounts, the transactions
    and one manifest entry per planted row.

    Every defect has its own random stream (like D10), so switching one off never changes the
    clean data. New transactions get the next IDs after the clean ones, in the order D2, D3, ...
    (so switching an earlier defect off moves the IDs of the later ones, never those of clean
    rows). New rows are placed in the file by posting time, like the clean rows. Only D1's
    copies are placed later than their original.
    """
    posted_times = [row["posted_at"] for row in transactions]
    new_accounts, planted = [], []
    additions = []  # (position in the clean list, order added, new row)
    next_id = max(int(row["transaction_id"][1:]) for row in transactions) + 1

    def add_row(position: int, **fields) -> dict:
        # Creates a transaction with the next free ID. A planted row is valid except for its
        # one defect, so the fields not given here are the valid defaults.
        nonlocal next_id
        row = {
            "transaction_id": f"T{next_id:07d}",
            "status": "posted",
            "reverses_transaction_id": None,
            "counterparty_account_id": None,
            **fields,
        }
        next_id += 1
        additions.append((position, len(additions), row))
        return row

    def position_of(posted_at: datetime) -> int:
        # How many clean rows are posted at or before this time: the new row goes after them.
        return bisect.bisect_right(posted_times, posted_at)

    def plain_row(account: dict, day: date, rng, **override) -> dict:
        """A valid deposit, withdrawal or fee on `account`, with the `override` fields changed."""
        txn_type = rng.choice(PLAIN_TYPES)
        posted_at = _time_on(day, rng)
        fields = {
            "account_id": account["account_id"],
            "txn_type": txn_type,
            "direction": _direction(txn_type),
            "amount": _draw_amount(txn_type, account["currency"], rng),
            "currency": account["currency"],
            "posted_at": posted_at,
            "reference": rng.choice(config.REFERENCES[txn_type]),
        } | override
        return add_row(position_of(posted_at), **fields)

    if switches.get("D1"):
        # D1: the same transaction sent twice. The copy is identical to the original and appears
        # later in the file. The first one loads; the second is a duplicate (BR-03).
        rng = make_rng("D1")
        # Only ordinary rows are copied: posted, not a transfer, reversal or correction, an
        # amount that is a real number (not D10 text), and not at an E1 time.
        usable = [
            i
            for i, row in enumerate(transactions)
            if row["status"] == "posted"
            and row["txn_type"] in ("deposit", "withdrawal", "fee", "interest")
            and not isinstance(row["amount"], str)
            and row["posted_at"].time() < time(20, 59, 59)
        ]
        for i in sorted(rng.sample(usable, config.D1_COUNT)):
            delay = rng.randint(*config.D1_COPY_DELAY_ROWS)
            position = min(i + 1 + delay, len(transactions))
            # A copy keeps the original's ID, so it takes no new ID.
            copy = dict(transactions[i])
            additions.append((position, len(additions), copy))
            planted.append(
                _defect_entry(
                    "D1", "transactions.json", copy["transaction_id"], "duplicate_transaction_id",
                    f"second copy of {copy['transaction_id']}, {delay} rows after the first",
                )
            )  # fmt: skip

    if switches.get("D2"):
        # D2: transactions on an account ID that does not exist (BR-06).
        rng = make_rng("D2")
        unknown = rng.sample(range(config.UNKNOWN_ID_FROM, 100_000), config.D2_COUNT)
        for number in unknown:
            account = {"account_id": f"A{number:05d}", "currency": rng.choice(CURRENCIES)}
            day = _random_date(config.PERIOD_START, config.PERIOD_END, rng)
            row = plain_row(account, day, rng)
            planted.append(
                _defect_entry(
                    "D2", "transactions.json", row["transaction_id"], "unknown_account",
                    f"{row['txn_type']} on account {row['account_id']}, which does not exist",
                )
            )  # fmt: skip

    if switches.get("D3"):
        # D3: accounts whose customer is not in customers.csv (BR-07). The account is rejected,
        # and so is each of its few transactions, because their account was never loaded.
        rng = make_rng("D3")
        existing_customers = {row["customer_id"] for row in customers}
        candidates = rng.sample(range(config.UNKNOWN_ID_FROM, 100_000), config.D3_ACCOUNTS + 20)
        unknown = [n for n in candidates if f"C{n:05d}" not in existing_customers]
        last_account = max(int(row["account_id"][1:]) for row in accounts)
        for k, number in enumerate(unknown[: config.D3_ACCOUNTS], start=1):
            currency = rng.choice(CURRENCIES)
            low, high = config.OPENING_BALANCE_RANGE[currency]
            account = {
                "account_id": f"A{last_account + k:05d}",
                "customer_id": f"C{number:05d}",
                "account_type": rng.choice(list(config.ACCOUNT_TYPE_PERCENT)),
                "currency": currency,
                "opened_date": _random_date(
                    config.OLD_ACCOUNT_OPENED_FROM, config.OLD_ACCOUNT_OPENED_TO, rng
                ),
                "closed_date": None,
                "status": "active",
                "opening_balance": amount_from_cents(rng.randint(low * 100, high * 100)),
            }
            new_accounts.append(account)
            planted.append(
                _defect_entry(
                    "D3", "accounts.csv", account["account_id"], "unknown_customer",
                    f"account of customer {account['customer_id']}, who is not in customers.csv",
                )
            )  # fmt: skip
            for _ in range(rng.randint(*config.D3_TXNS_PER_ACCOUNT)):
                day = _random_date(config.PERIOD_START, config.PERIOD_END, rng)
                row = plain_row(account, day, rng)
                planted.append(
                    _defect_entry(
                        "D3", "transactions.json", row["transaction_id"], "unknown_account",
                        f"{row['txn_type']} on {account['account_id']}, which is rejected "
                        f"(customer {account['customer_id']} does not exist)",
                    )
                )  # fmt: skip

    if switches.get("D4"):
        # D4: dated after the account closed (BR-08). Accounts close from day 14 to day 74, so
        # there are always days left in the period after the close.
        rng = make_rng("D4")
        closed = [a for a in accounts if a["closed_date"] is not None]
        for _ in range(config.D4_COUNT):
            account = rng.choice(closed)
            days_left = (config.PERIOD_END - account["closed_date"]).days
            day = account["closed_date"] + timedelta(days=rng.randint(1, days_left))
            row = plain_row(account, day, rng)
            planted.append(
                _defect_entry(
                    "D4", "transactions.json", row["transaction_id"], "account_closed",
                    f"{row['txn_type']} on {day}, after {account['account_id']} closed on "
                    f"{account['closed_date']}",
                )
            )  # fmt: skip

    if switches.get("D5"):
        # D5: dated before the account opened (BR-08). Only accounts opened during the period
        # qualify, so the early date is still inside the period.
        rng = make_rng("D5")
        opened_late = [a for a in accounts if a["opened_date"] > config.PERIOD_START]
        for _ in range(config.D5_COUNT):
            account = rng.choice(opened_late)
            days_before = (account["opened_date"] - config.PERIOD_START).days
            day = account["opened_date"] - timedelta(days=rng.randint(1, days_before))
            row = plain_row(account, day, rng)
            planted.append(
                _defect_entry(
                    "D5", "transactions.json", row["transaction_id"], "account_not_open",
                    f"{row['txn_type']} on {day}, before {account['account_id']} opened on "
                    f"{account['opened_date']}",
                )
            )  # fmt: skip

    # D6 to D8 and D12 use ordinary accounts: not dormant, on a day the account is open.
    usable_accounts = [a for a in accounts if a["status"] != "dormant"]

    if switches.get("D6"):
        # D6: negative and zero amounts (BR-02).
        rng = make_rng("D6")
        for label, count in (("negative", config.D6_NEGATIVE), ("zero", config.D6_ZERO)):
            for _ in range(count):
                account = rng.choice(usable_accounts)
                amount = _draw_amount("deposit", account["currency"], rng)
                bad_amount = -amount if label == "negative" else amount_from_cents(0)
                row = plain_row(account, _open_day(account, rng), rng, amount=bad_amount)
                planted.append(
                    _defect_entry(
                        "D6", "transactions.json", row["transaction_id"], "invalid_amount",
                        f"{label} amount {row['amount']} on {row['account_id']}",
                    )
                )  # fmt: skip

    if switches.get("D7"):
        # D7: invalid currency codes (BR-04). KSH goes on a KES account and US$ on a USD
        # account, the way a real typo would. The code is unknown, so that is the one reason.
        rng = make_rng("D7")
        for bad_code, real, count in (
            ("KSH", "KES", config.D7_KSH),
            ("US$", "USD", config.D7_USD_SIGN),
        ):
            accounts_in = [a for a in usable_accounts if a["currency"] == real]
            for _ in range(count):
                account = rng.choice(accounts_in)
                row = plain_row(account, _open_day(account, rng), rng, currency=bad_code)
                planted.append(
                    _defect_entry(
                        "D7", "transactions.json", row["transaction_id"], "unknown_currency",
                        f"currency written as {bad_code} on {real} account {row['account_id']}",
                    )
                )  # fmt: skip

    if switches.get("D8"):
        # D8: an unknown transaction type, "refund" (BR-05). A refund pays money back, so it is a
        # credit.
        rng = make_rng("D8")
        for _ in range(config.D8_COUNT):
            account = rng.choice(usable_accounts)
            row = plain_row(
                account, _open_day(account, rng), rng,
                txn_type="refund", direction="credit", reference="Refund",
            )  # fmt: skip
            planted.append(
                _defect_entry(
                    "D8", "transactions.json", row["transaction_id"], "unknown_transaction_type",
                    f"type refund on {row['account_id']}",
                )
            )  # fmt: skip

    if switches.get("D12"):
        _plant_d12(usable_accounts, transactions, add_row, position_of, planted)

    # Merge the new rows into the clean ones. Each new row goes before the clean row at its
    # position; rows with the same position keep the order they were added.
    additions.sort(key=lambda item: (item[0], item[1]))
    merged, j = [], 0
    for i, row in enumerate(transactions):
        while j < len(additions) and additions[j][0] <= i:
            merged.append(additions[j][2])
            j += 1
        merged.append(row)
    merged += [item[2] for item in additions[j:]]
    return accounts + new_accounts, merged, planted


def _plant_d12(usable_accounts, transactions, add_row, position_of, planted) -> None:
    """D12: transfer debits with no matching credit on the receiving account (BR-16).

    I add new transfer debits (with a counterparty, and no credit leg) instead of removing the
    credit from existing pairs. Removing a credit would lower the receiver's balance from then
    on, which could push a later debit of theirs below zero, and the only fix would be to change
    other clean rows. A new debit is safe if its amount is no more than the account's lowest
    balance from that moment on, so that is how it is capped. Every existing pair stays intact.
    """
    rng = make_rng("D12")
    # Each account's loaded (posted) rows in time order, kept up to date as D12 rows are added.
    rows_by_account = defaultdict(list)
    for row in transactions:
        if row["status"] == "posted":
            rows_by_account[row["account_id"]].append(row)

    for _ in range(config.D12_COUNT):
        for _attempt in range(config.D12_MAX_ATTEMPTS):
            account = rng.choice(usable_accounts)
            day = _open_day(account, rng)
            posted_at = _time_on(day, rng)
            receivers = [
                b
                for b in usable_accounts
                if b["currency"] == account["currency"]
                and b["account_id"] != account["account_id"]
                and b["opened_date"] <= day
                and (b["closed_date"] is None or day <= b["closed_date"])
            ]
            if not receivers:
                continue
            rows = rows_by_account[account["account_id"]]
            amount = min(
                _draw_amount("transfer", account["currency"], rng),
                _safe_debit_cap(account, rows, posted_at),
            )
            if amount < config.D12_MIN_AMOUNT:
                continue  # this account's balance cannot take a debit here: try another
            receiver = rng.choice(receivers)["account_id"]
            row = add_row(
                position_of(posted_at),
                account_id=account["account_id"],
                txn_type="transfer",
                direction="debit",
                amount=amount,
                currency=account["currency"],
                posted_at=posted_at,
                counterparty_account_id=receiver,
                reference=f"Transfer to {receiver}",
            )
            bisect.insort_right(rows, row, key=lambda r: r["posted_at"])
            planted.append(
                _defect_entry(
                    "D12", "transactions.json", row["transaction_id"], None,
                    f"transfer debit of {amount} {row['currency']} to {receiver} with no "
                    f"matching credit",
                )
            )  # fmt: skip
            break
        else:
            raise RuntimeError("D12: no account could take another unmatched transfer debit")


def _safe_debit_cap(account: dict, rows: list[dict], posted_at: datetime) -> Decimal:
    """The largest debit that can be posted at `posted_at` without any balance going negative.

    That is the smaller of the balance just before the debit and the lowest balance after it
    (a debit lowers every later balance by its amount).
    """
    # Rows posted at the same second go before the new row, matching how it is placed in the file.
    split = bisect.bisect_right([r["posted_at"] for r in rows], posted_at)
    balance = account["opening_balance"]
    cap = None
    for i, row in enumerate(rows):
        if i == split:
            cap = balance  # the balance just before the new debit
        balance += _amount_of(row) if row["direction"] == "credit" else -_amount_of(row)
        if i >= split:
            cap = min(cap, balance)  # a later balance, which the debit also lowers
    return balance if cap is None else cap  # no rows after the debit: the balance before it


# ---------------------------------------------------------------------------------------------
# D13, D11 and D9: the run-stopping defects. Each lives in its own small scenario, which is
# otherwise clean, because the run stops before anything is loaded and so no other test would
# have data to check.
# ---------------------------------------------------------------------------------------------


def apply_d13(transactions: list[dict]) -> tuple[list[dict], list[dict]]:
    """D13: more than 5% of the transactions file is bad, so the run must stop (BR-21).

    36 of the 450 transactions (8.0%) get the currency code US$. Unlike D1-D8, this CHANGES
    existing clean rows instead of adding new ones: the run stops, so nothing loads and it does
    not matter that the rows are no longer clean. The other 414 rows stay exactly as they were.
    """
    rng = make_rng("D13")
    # Only ordinary USD rows: posted, not a transfer, reversal or correction. The bad code is on
    # a USD account, the way a real "US$" typo would be. Every other field stays valid, so each
    # of the 36 is rejected for one reason only: unknown_currency.
    usable = [
        i
        for i, row in enumerate(transactions)
        if row["status"] == "posted"
        and row["txn_type"] in ("deposit", "withdrawal", "fee", "interest")
        and row["currency"] == "USD"
    ]
    assert len(usable) >= config.D13_BAD_ROWS, "D13: not enough ordinary USD rows"
    chosen = set(rng.sample(usable, config.D13_BAD_ROWS))
    # Rows are copied, never changed in place, so the caller's clean list is left untouched.
    transactions = [
        {**row, "currency": config.D13_BAD_CURRENCY} if i in chosen else dict(row)
        for i, row in enumerate(transactions)
    ]
    planted = [
        _defect_entry(
            "D13", "transactions.json", transactions[i]["transaction_id"], None,
            f"currency written as {config.D13_BAD_CURRENCY}: {config.D13_BAD_ROWS} of "
            f"{len(transactions)} rows are bad, so the run stops with rejection_threshold_exceeded",
        )
        for i in sorted(chosen)
    ]  # fmt: skip
    return transactions, planted


def apply_d11(transactions: list[dict]) -> tuple[list[dict], list[str], list[dict]]:
    """D11: a renamed column. Every record in transactions.json has txn_amount, not amount.

    Nothing else changes. Returns the transactions with the key renamed, the column order to
    write them with, and one manifest entry for the file (the record_id is the column name).
    """
    expected, found = config.D11_RENAMED_COLUMN
    renamed = [
        {(found if key == expected else key): value for key, value in row.items()}
        for row in transactions
    ]
    columns = [found if c == expected else c for c in writers.TRANSACTION_COLUMNS]
    planted = [
        _defect_entry(
            "D11", "transactions.json", found, None,
            f'column "{expected}" renamed to "{found}" in every record: the run stops with '
            f"schema_mismatch",
        )
    ]  # fmt: skip
    return renamed, columns, planted


def apply_d9(accounts: list[dict], fx_rates: list[dict]) -> tuple[list[dict], list[dict]]:
    """D9: one currency's exchange rate is missing on a weekday, so the run must stop (BR-12).

    The USD row for 2026-03-17 (a Tuesday) is removed. Every other weekday keeps all three
    currencies. A weekend would not do: weekends use Friday's rate, so only a weekday gap stops
    the run.
    """
    currency, day = config.D9_MISSING_RATE
    assert day.weekday() < 5, f"D9: {day} is not a weekday"
    # The gap only matters if some account in that currency is open that day (every open account
    # has a daily balance row, and it needs that day's rate).
    assert any(
        a["currency"] == currency
        and a["status"] != "dormant"
        and a["opened_date"] <= day
        and (a["closed_date"] is None or day <= a["closed_date"])
        for a in accounts
    ), f"D9: no open {currency} account on {day}"
    remaining = [r for r in fx_rates if not (r["rate_date"] == day and r["currency"] == currency)]
    assert len(remaining) == len(fx_rates) - 1, "D9: expected exactly one rate row to remove"
    planted = [
        _defect_entry(
            "D9", "fx_rates.csv", f"{currency}|{day.isoformat()}", None,
            f"no {currency} rate on {day} ({day:%A}), a weekday: the run stops with "
            f"missing_fx_rate",
        )
    ]  # fmt: skip
    return remaining, planted
