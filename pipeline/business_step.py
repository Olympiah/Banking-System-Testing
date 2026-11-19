"""Step 4: give every accepted transaction its EAT business date (BR-10).

The business date decides which day a posting belongs to: balances are per day, and the
exchange rate used for conversion is the rate of that day. The date itself comes from
business_date.py; this step only attaches it, so the rule lives in one place.

Fault F4 breaks this step on purpose: it uses the UTC date instead. Nothing looks wrong, but
every posting from 21:00:00 to 23:59:59 UTC lands on the wrong day.
"""

from pipeline.business_date import eat_business_date
from pipeline.config import Config


def add_business_date(transactions: list[dict], config: Config) -> list[dict]:
    """Return the transactions with a business_date column added.

    `transactions` are the rows kept by step 3, so posted_at is already a datetime in UTC.
    The input rows are not changed: each output row is a copy with the extra column.
    """
    use_utc_date = config.fault_on("F4")  # F4: the UTC date instead of the EAT date
    return [
        {
            **row,
            "business_date": row["posted_at"].date()
            if use_utc_date
            else eat_business_date(row["posted_at"]),
        }
        for row in transactions
    ]
