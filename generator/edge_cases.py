"""Edge cases E1-E5: valid data that is easy to get wrong. Nothing here should be rejected.

An edge case is not a bug in the data. It is a legitimate row that a careless pipeline would
mishandle, for example putting a 22:00 UTC posting on the wrong day. The tests check that the
pipeline gets each one right.

E1 (late-night postings) and E2 (reversals and corrections) are built into transaction generation
in clean_data.py, because they have to respect account balances. This file adds E3 (address
changes) and E5 (phone formats) to the customers, and writes the manifest entries for every edge
case. The entries for E1, E2 and E4 are read from what was actually created, so the manifest can
never disagree with the data.
"""

from datetime import datetime, timedelta

from generator import config
from generator.clean_data import make_rng
from generator.defects import _share


def _entry(edge_id: str, file: str, record_id: str, detail: str) -> dict:
    # One manifest entry. Same fields as a defect entry, so step 7 can write them all the same way.
    # expected_reason is None: edge cases are valid rows, so nothing is ever rejected.
    return {
        "id": edge_id,
        "kind": "edge_case",
        "file": file,
        "record_id": record_id,
        "expected_reason": None,
        "detail": detail,
    }


def apply_e5(customers: list[dict]) -> tuple[list[dict], list[dict]]:
    """E5: 30% of phone numbers as +2547XXXXXXXX. The rest stay 07XXXXXXXX.

    Why it matters: the same Kenyan number can be written two ways, and masking (BR-17) has to
    put both into the 07XXXXXXXX form first, so the pipeline must handle both.
    """
    # Own random stream for E5, so changing it never shifts any other part of the data.
    rng = make_rng("E5")
    # Copy every row: the caller's clean customers are left untouched.
    customers = [dict(row) for row in customers]
    planted = []
    # Exactly 30% (150 of 500), by integer maths. sample() picks that many different customers.
    n_plus = _share(len(customers), config.E5_PLUS254_PERCENT)
    for i in sorted(rng.sample(range(len(customers)), n_plus)):
        # 0712345678 becomes +254712345678: the leading 0 is replaced by the country code.
        customers[i]["phone"] = "+254" + customers[i]["phone"][1:]
        planted.append(
            _entry(
                "E5",
                "customers.csv",
                customers[i]["customer_id"],
                f"phone written as {customers[i]['phone']}",
            )
        )
    return customers, planted


def apply_e3(customers: list[dict]) -> tuple[list[dict], list[dict]]:
    """E3: some customers move. Each move is a new row: same customer_id, later updated_at,
    a different city and a new street address.

    Every move has its own EAT date, later than the version before it (BR-18). Moves fall on
    2 January to 30 March, so every updated_at is inside the period and none is on its last day.
    Some updated_at values are from 21:00 to 23:59 UTC, which is already the next day in EAT.
    Run this after E5 and D10, so a moved customer keeps the same phone form and date format.

    Why it matters: the warehouse keeps history (dim_customer has valid_from and valid_to).
    Two versions of one customer must not overlap or leave a gap, and exactly one is current.
    That only works if each version starts on its own, later, EAT date.
    """
    rng = make_rng("E3")
    n_once, n_twice = config.E3_MOVE_ONCE, config.E3_MOVE_TWICE
    # Pick all movers at once so nobody is picked twice. The first 25 move once, the last 3 twice.
    movers = rng.sample(range(len(customers)), n_once + n_twice)

    # The allowed move dates, as EAT dates: 2 January to 30 March.
    #  - Not 1 January: a late-night (21:00 UTC) move on that EAT date would be stamped 31 December
    #    UTC, which is before the period.
    #  - Not 31 March: the brief says no moves on the last day.
    first_eat = config.PERIOD_START + timedelta(days=1)
    last_eat = config.PERIOD_END - timedelta(days=1)
    eat_days = [first_eat + timedelta(days=d) for d in range((last_eat - first_eat).days + 1)]

    # Plan every move first, as (customer index, EAT date). Dates are picked on the EAT calendar
    # because that is what the warehouse uses for valid_from (BR-18). sample() gives different
    # dates and sorted() puts them in order, so a customer moving twice has distinct, increasing
    # versions. That is what stops two versions from sharing a valid_from.
    moves = []
    for n, index in enumerate(movers):
        count = 2 if n >= n_once else 1
        moves += [(index, eat_date) for eat_date in sorted(rng.sample(eat_days, count))]
    # Which 5 of the 31 moves are late-night (21:00 to 23:59 UTC), chosen by position in `moves`.
    late = set(rng.sample(range(len(moves)), config.E3_LATE_NIGHT_MOVES))

    latest = {}  # each moving customer's newest version so far (the second move builds on the first)
    new_rows, planted = [], []
    for n, (index, eat_date) in enumerate(moves):
        previous = latest.get(index, customers[index])
        if n in late:
            # A late-night timestamp belongs to the next day in EAT (UTC+3). To land on the
            # planned EAT date, the UTC date is the day before.
            utc_day = eat_date - timedelta(days=1)
            seconds = rng.randint(config.LATE_NIGHT_SECONDS_FROM, config.LATE_NIGHT_SECONDS_TO)
        else:
            # Before 21:00 UTC the UTC date and the EAT date are the same day.
            utc_day = eat_date
            seconds = rng.randint(0, config.LATE_NIGHT_SECONDS_FROM - 1)
        # The new version is a copy of the old one, so name, national ID, email, phone form and
        # date-of-birth format all carry over. Only the fields below change.
        row = dict(previous)
        row["updated_at"] = datetime.combine(utc_day, datetime.min.time()) + timedelta(
            seconds=seconds
        )
        # A different city every time (the warehouse loads city but not street address), picked
        # from the other cities so it can never be the same one.
        row["city"] = rng.choice([c for c in config.KENYAN_CITIES if c != previous["city"]])
        # A new street address too. Draw again in the rare case it matches the old one.
        while row["address"] == previous["address"]:
            row["address"] = (
                f"{rng.randint(*config.HOUSE_NUMBER_RANGE)} {rng.choice(config.KENYAN_STREETS)}"
            )
        latest[index] = row
        new_rows.append(row)
        planted.append(
            _entry(
                "E3",
                "customers.csv",
                row["customer_id"],
                f"moved from {previous['city']} to {row['city']}, updated_at "
                f"{row['updated_at'].isoformat()} UTC, EAT date {eat_date.isoformat()}",
            )
        )

    # One export: a customer's versions sit together, oldest first (like a real CRM extract).
    everyone = sorted(customers + new_rows, key=lambda r: (r["customer_id"], r["updated_at"]))
    return everyone, planted


def e1_entries(transactions: list[dict]) -> list[dict]:
    """E1: one entry per transaction posted from 21:00:00 UTC, and per one posted at 20:59:59.

    The rows themselves are created in clean_data.py. This only describes them. It reads the
    finished transactions, so a normal row that happens to land on 20:59:59 is listed too.
    """
    planted = []
    for row in transactions:
        posted = row["posted_at"]
        seconds = posted.hour * 3600 + posted.minute * 60 + posted.second
        # BR-10: the business date is the date in EAT, which is UTC+3. 21:00 UTC is 00:00 EAT,
        # so anything from 21:00:00 UTC belongs to the next day and 20:59:59 does not.
        # (Written out by hand here, never taken from the pipeline.)
        business_date = (posted + timedelta(hours=config.EAT_OFFSET_HOURS)).date()
        if seconds >= config.LATE_NIGHT_SECONDS_FROM:
            kind = "exactly 21:00:00" if seconds == config.LATE_NIGHT_SECONDS_FROM else "late night"
            detail = f"{kind}: posted {posted.isoformat()} UTC, business date {business_date}"
        elif seconds == config.POSTING_SECONDS_TO:
            # One second before the cut-off: this one must stay on the same day.
            detail = (
                f"exactly 20:59:59: posted {posted.isoformat()} UTC, business date {business_date}"
            )
        else:
            continue  # an ordinary daytime row, not an edge case
        planted.append(_entry("E1", "transactions.json", row["transaction_id"], detail))
    return planted


def e2_entries(transactions: list[dict]) -> list[dict]:
    """E2: one entry per reversed transaction and one per correction.

    A reversed transaction is excluded from balances (BR-15). Its correction is a replacement
    posting, never an offset, and it counts on its own later date.
    """
    # Two lookups: any transaction by ID, and "which correction replaces this reversed row".
    by_id = {row["transaction_id"]: row for row in transactions}
    correction_of = {
        row["reverses_transaction_id"]: row
        for row in transactions
        if row["txn_type"] == "correction"
    }
    planted = []
    for row in transactions:
        if row["status"] == "reversed":
            # A reversed row has at most one correction. None means it was posted entirely in error.
            correction = correction_of.get(row["transaction_id"])
            outcome = (
                f"corrected by {correction['transaction_id']}" if correction else "no correction"
            )
            detail = f"reversed {row['txn_type']}, {outcome}"
        elif row["txn_type"] == "correction":
            # How many days after the reversed row it was posted (1 to 5).
            original = by_id[row["reverses_transaction_id"]]
            days = (row["posted_at"].date() - original["posted_at"].date()).days
            detail = (
                f"correction of {original['transaction_id']}, posted {days} days later, "
                f"same account, {row['direction']}"
            )
        else:
            continue  # a normal posted row
        planted.append(_entry("E2", "transactions.json", row["transaction_id"], detail))
    return planted


def e4_entries(fx_rates: list[dict]) -> list[dict]:
    """E4: one entry per Saturday and Sunday in the period, none of which has a rate row.

    No new data is created for E4. The rate generator already skips weekends. This lists those
    dates so the tests know where the gaps are: weekend rows must use Friday's rate (BR-12).
    """
    rate_dates = {row["rate_date"] for row in fx_rates}
    planted = []
    day = config.PERIOD_START
    while day <= config.PERIOD_END:
        if day.weekday() >= 5:  # Monday is 0, so Saturday is 5 and Sunday is 6
            # Safety check: if a weekend rate row ever appeared, the manifest would be wrong.
            assert day not in rate_dates, f"E4: a rate row exists for the weekend date {day}"
            planted.append(
                _entry("E4", "fx_rates.csv", day.isoformat(), f"no rates published on a {day:%A}")
            )
        day += timedelta(days=1)
    return planted
