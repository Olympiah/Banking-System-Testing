"""Clean data: every row valid, no defects and no edge cases yet.

This is the foundation. Defects are added afterwards by defects.py, so there is always a
known-good version of the data to compare against.
"""

import random
import re
from datetime import date, datetime, timedelta
from decimal import Decimal

from faker import Faker

from generator import config
from generator.money import amount_from_cents, rate_from_units


def make_rng(name: str) -> random.Random:
    """A random generator for one part of the data, so changing one part does not shift another."""
    # Seeded from "42:<name>". Each part (customers, accounts, ...) has its own stream, so adding
    # a random draw to one part does not change the numbers another part receives.
    # A text seed is deterministic in Python, unlike hash(), which can vary between runs.
    return random.Random(f"{config.SEED}:{name}")


def _spread(n: int, percents: dict, rng: random.Random) -> list:
    """n labels in the exact given percentages (largest remainder), in shuffled order."""
    # Example: 750 accounts at 70/18/7/5% gives exactly 525/135/53/37 labels, not "about" that.
    # Exact counts matter in the small scenarios, where random choice would drift a lot.
    assert sum(percents.values()) == 100, f"Percentages must add up to 100: {percents}"
    counts = {label: n * pct // 100 for label, pct in percents.items()}  # round down first
    # Hand the leftover units to the labels with the biggest remainders (largest remainder method).
    by_remainder = sorted(percents, key=lambda label: -(n * percents[label] % 100))
    for label in by_remainder[: n - sum(counts.values())]:
        counts[label] += 1
    labels = [label for label, count in counts.items() for _ in range(count)]
    rng.shuffle(labels)  # shuffled, so the labels are not grouped
    return labels


def _random_date(first: date, last: date, rng: random.Random) -> date:
    return first + timedelta(days=rng.randint(0, (last - first).days))


def _email_name(first_name: str, last_name: str, number: int) -> str:
    # first.last plus the customer number, with anything but a-z removed (apostrophes, spaces).
    # The number keeps every email unique even when two customers share a name.
    name = (
        re.sub(r"[^a-z]", "", first_name.lower()) + "." + re.sub(r"[^a-z]", "", last_name.lower())
    )
    return f"{name}{number}"


def generate_customers(n: int) -> list[dict]:
    """One row per customer (E3 adds address-change versions later)."""
    rng = make_rng("customers")
    fake = Faker(config.FAKER_LOCALE)
    fake.seed_instance(config.SEED)  # Faker has its own random state; seed it too

    # sample() gives n different national IDs (8 digits, no repeats).
    national_ids = rng.sample(range(10_000_000, 100_000_000), n)
    kyc_statuses = _spread(n, config.KYC_STATUS_PERCENT, rng)
    # Date-of-birth window: customers are between 18 and 75 years old at the start of the period.
    youngest, oldest = config.CUSTOMER_AGE_RANGE
    born_from = config.PERIOD_START - timedelta(days=366 * oldest)
    born_to = config.PERIOD_START - timedelta(days=365 * youngest)
    updated_from = datetime.combine(config.CUSTOMER_UPDATED_FROM, datetime.min.time())
    updated_days = (config.PERIOD_START - config.CUSTOMER_UPDATED_FROM).days

    customers = []
    for i in range(1, n + 1):
        first_name, last_name = fake.first_name(), fake.last_name()
        customers.append(
            {
                "customer_id": f"C{i:05d}",  # C00001: "C" plus 5 digits, zero padded
                "first_name": first_name,
                "last_name": last_name,
                "date_of_birth": _random_date(born_from, born_to, rng),
                "national_id": str(national_ids[i - 1]),
                # Kenyan mobile 07XXXXXXXX. The +254 form is added later as edge case E5.
                "phone": f"07{rng.choice('12')}{rng.randrange(10**7):07d}",
                "email": f"{_email_name(first_name, last_name, i)}@{config.EMAIL_DOMAIN}",
                "address": f"{rng.randint(*config.HOUSE_NUMBER_RANGE)} "
                f"{rng.choice(config.KENYAN_STREETS)}",
                "city": rng.choice(config.KENYAN_CITIES),
                "kyc_status": kyc_statuses[i - 1],
                # A random moment in 2025, before the period, as the customer's first version.
                "updated_at": updated_from
                + timedelta(seconds=rng.randrange(updated_days * 86_400)),
            }
        )
    return customers


def generate_accounts(customers: list[dict]) -> list[dict]:
    """About 1.5 accounts per customer, with the currency, type and status mixes from config."""
    rng = make_rng("accounts")
    # How many accounts each customer has (1, 2 or 3), then one entry per account naming its owner.
    per_customer = _spread(len(customers), config.ACCOUNTS_PER_CUSTOMER_PERCENT, rng)
    owners = [
        customer["customer_id"]
        for customer, count in zip(customers, per_customer)
        for _ in range(count)
    ]
    n = len(owners)
    currencies = _spread(n, config.CURRENCY_PERCENT, rng)
    types = _spread(n, config.ACCOUNT_TYPE_PERCENT, rng)
    # "kind" decides the account's life: active, new (opens in the period), dormant or closed.
    kinds = _spread(n, config.ACCOUNT_KIND_PERCENT, rng)

    accounts = []
    for i in range(n):
        kind, currency = kinds[i], currencies[i]
        closed_date = None
        if kind == "new":
            # Opens during the period with a 0.00 balance (BR-13: first day's opening balance).
            first, last = config.NEW_ACCOUNT_OPEN_DAYS
            opened_date = config.PERIOD_START + timedelta(days=rng.randint(first, last))
            opening_balance = amount_from_cents(0)
        else:
            # Existing account: opened before the period, with a starting balance above zero.
            opened_date = _random_date(
                config.OLD_ACCOUNT_OPENED_FROM, config.OLD_ACCOUNT_OPENED_TO, rng
            )
            low, high = config.OPENING_BALANCE_RANGE[currency]
            opening_balance = amount_from_cents(rng.randint(low * 100, high * 100))
        if kind == "closed":
            first, last = config.CLOSED_ACCOUNT_CLOSE_DAYS
            closed_date = config.PERIOD_START + timedelta(days=rng.randint(first, last))
        # status is "closed" if and only if there is a closed_date (BR-09).
        status = {"dormant": "dormant", "closed": "closed"}.get(kind, "active")
        accounts.append(
            {
                "account_id": f"A{i + 1:05d}",
                "customer_id": owners[i],
                "account_type": types[i],
                "currency": currency,
                "opened_date": opened_date,
                "closed_date": closed_date,
                "status": status,
                "opening_balance": opening_balance,
            }
        )
    return accounts


def _draw_amount(txn_type: str, currency: str, rng: random.Random) -> Decimal:
    """A random amount in integer cents, skewed towards smaller values."""
    low, high = config.KES_AMOUNT_RANGE[txn_type]
    divisor = config.AMOUNT_DIVISOR[currency]  # USD, EUR and GBP amounts are much smaller
    low_cents = max(1, low * 100 // divisor)
    high_cents = max(low_cents, high * 100 // divisor)
    # r*r/1,000,000 is between 0 and 1 but bunches near 0, so small amounts are more common than
    # large ones, like a real bank. All integer maths: no float ever touches the money.
    r = rng.randint(0, 1000)
    return amount_from_cents(low_cents + (high_cents - low_cents) * r * r // 1_000_000)


def _build_transactions(accounts: list[dict], n_slots: int, rng: random.Random) -> list[dict]:
    """Clean transactions, all posted, with balances that never go negative.

    Slots (day, time, account) are picked first and processed in time order, so each account's
    running balance is known when a debit is considered. A debit the balance cannot cover, or a
    transfer with no counterparty, becomes a deposit. A transfer adds a second row, so the
    number of transactions is a little more than `n_slots`.
    """
    days = [
        config.PERIOD_START + timedelta(days=d)
        for d in range((config.PERIOD_END - config.PERIOD_START).days + 1)
    ]
    day_weights = [100 if day.weekday() < 5 else config.WEEKEND_TRAFFIC_PERCENT for day in days]
    # For each day, the accounts allowed to transact: not dormant, already opened, not yet closed
    # (a closed account can still post on its closed_date, BR-08).
    eligible = {
        day: [
            a
            for a in accounts
            if a["status"] != "dormant"
            and a["opened_date"] <= day
            and (a["closed_date"] is None or day <= a["closed_date"])
        ]
        for day in days
    }

    # Step 1: pick the slots. Each is a (day, time of day, account). Weekdays are chosen twice as
    # often as weekend days.
    slots = []
    for day in rng.choices(days, weights=day_weights, k=n_slots):
        account = rng.choice(eligible[day])
        seconds = rng.randint(config.POSTING_SECONDS_FROM, config.POSTING_SECONDS_TO)
        slots.append((day, seconds, account))
    slots.sort(key=lambda slot: (slot[0], slot[1]))  # oldest first, so balances build up in order

    # Running state while walking through time: each account's balance, and which accounts have
    # already had their first transaction (existing accounts count as started; new ones do not).
    balances = {a["account_id"]: a["opening_balance"] for a in accounts}
    started = {a["account_id"] for a in accounts if a["opened_date"] <= config.PERIOD_START}
    types = list(config.TXN_TYPE_PERCENT)
    base_weights = list(config.TXN_TYPE_PERCENT.values())
    transactions = []

    def add(account, txn_type, direction, amount, posted_at, counterparty=None, reference=None):
        # Creates one transaction row and updates the account's running balance. The ID is the
        # next number in time order, so IDs are unique and increase with posting time.
        transactions.append(
            {
                "transaction_id": f"T{len(transactions) + 1:07d}",
                "account_id": account["account_id"],
                "txn_type": txn_type,
                "direction": direction,
                "amount": amount,
                "currency": account["currency"],  # always the account's own currency (BR-04)
                "posted_at": posted_at,
                "status": "posted",  # no reversals yet (E2 comes later)
                "reverses_transaction_id": None,
                "counterparty_account_id": counterparty,
                "reference": reference or rng.choice(config.REFERENCES[txn_type]),
            }
        )
        balances[account["account_id"]] += amount if direction == "credit" else -amount

    # Step 2: walk through the slots in time order and decide what each one becomes.
    for day, seconds, account in slots:
        account_id, currency = account["account_id"], account["currency"]
        posted_at = datetime.combine(day, datetime.min.time()) + timedelta(seconds=seconds)
        if account_id not in started:  # a new account's first transaction is a deposit
            txn_type = "deposit"
        else:
            # Interest only goes to savings accounts, so its weight is 0 for any other account.
            weights = [
                0 if t == "interest" and account["account_type"] != "savings" else w
                for t, w in zip(types, base_weights)
            ]
            txn_type = rng.choices(types, weights=weights)[0]
        amount = _draw_amount(txn_type, currency, rng)

        counterparty = None
        if txn_type == "transfer":
            # The other side must be in the same currency, open that day, not the same account,
            # and already started (so a new account's first transaction is never a transfer).
            candidates = [
                b
                for b in eligible[day]
                if b["currency"] == currency
                and b["account_id"] != account_id
                and b["account_id"] in started
            ]
            # Non-negative balances: only send money the account has. If it cannot be sent, or
            # nobody can receive it, the slot becomes a deposit instead.
            if candidates and balances[account_id] >= amount:
                counterparty = rng.choice(candidates)
            else:
                txn_type, amount = "deposit", _draw_amount("deposit", currency, rng)
        elif txn_type in ("withdrawal", "fee") and balances[account_id] < amount:
            # Same rule for debits: not enough balance, so it becomes a deposit.
            txn_type, amount = "deposit", _draw_amount("deposit", currency, rng)

        started.add(account_id)
        if counterparty:
            # A transfer is always a pair, created together: a debit on the sender and a credit
            # on the receiver, with the same amount and timestamp (BR-16). The two rows get
            # consecutive IDs (debit first), and each names the other account.
            other_id = counterparty["account_id"]
            add(
                account, "transfer", "debit", amount, posted_at, other_id, f"Transfer to {other_id}"
            )
            add(counterparty, "transfer", "credit", amount, posted_at, account_id,
                f"Transfer from {account_id}")  # fmt: skip
        else:
            # Direction follows the type (BR-05): withdrawals and fees are debits, the rest credits.
            direction = "debit" if txn_type in ("withdrawal", "fee") else "credit"
            add(account, txn_type, direction, amount, posted_at)
    return transactions


MAX_EXACT_ATTEMPTS = 500


def generate_transactions(accounts: list[dict], target: int, exact: bool = False) -> list[dict]:
    """About `target` clean transactions, or exactly `target` when `exact` is True.

    For an exact count, each attempt uses its own random stream and a slot count nudged towards
    the target, until one attempt lands on the target. The attempts are fixed, so the result is
    still the same every run.
    """
    # Transfers make two rows, so start with fewer slots than the target (15% of slots are
    # transfers, so roughly target / 1.15 slots give roughly `target` rows).
    n_slots = target * 100 // (100 + config.TXN_TYPE_PERCENT["transfer"])
    if not exact:
        return _build_transactions(accounts, n_slots, make_rng("transactions"))
    # Exact mode: the row count cannot be set directly (fallbacks and transfer pairs change it),
    # so try, compare and adjust. Attempt 0 uses the same stream as the normal mode.
    for attempt in range(MAX_EXACT_ATTEMPTS):
        rng = make_rng("transactions" if attempt == 0 else f"transactions:{attempt}")
        transactions = _build_transactions(accounts, n_slots, rng)
        if len(transactions) == target:
            return transactions
        n_slots += target - len(transactions)
    raise RuntimeError(f"No exact count of {target} transactions in {MAX_EXACT_ATTEMPTS} attempts")


def generate_fx_rates() -> list[dict]:
    """One row per currency per weekday in the period. No rows on Saturday or Sunday (E4)."""
    rng = make_rng("fx_rates")
    # Rates are kept as whole ten-thousandths (e.g. 1295000 = 129.5000) so the daily move is
    # integer maths. Each day's rate is the previous day's rate plus or minus a small move.
    units = {cur: int(rate.scaleb(4)) for cur, rate in config.FX_START_RATE.items()}
    move = config.FX_MAX_DAILY_MOVE_UNITS
    rates = []
    day = config.PERIOD_START
    while day <= config.PERIOD_END:
        if day.weekday() < 5:  # Monday to Friday only. Saturday and Sunday get no rows (E4).
            for currency, previous in units.items():
                units[currency] = previous + rng.randint(-move, move)
                rates.append(
                    {
                        "rate_date": day,
                        "currency": currency,
                        "rate_to_kes": rate_from_units(units[currency]),
                    }
                )
        day += timedelta(days=1)
    return rates
