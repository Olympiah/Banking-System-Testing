"""The EAT business date of a posting (BR-10).

The bank's day is the East Africa Time day, UTC+3, but the source files stamp every posting in
UTC. A deposit made at 00:45 on 13 March in Nairobi is stamped 21:45 UTC on 12 March, and it
belongs on the 13th's books. Getting this wrong moves money between days, so balances and
conversion rates would be off for every late-evening posting.
"""

from datetime import date, datetime, timedelta

# Kenya has no daylight saving, so EAT is always exactly three hours ahead of UTC.
EAT_OFFSET = timedelta(hours=3)


def eat_business_date(posted_at_utc: datetime) -> date:
    """The EAT calendar date of a UTC timestamp.

    Adding three hours and taking the date gives the rule directly: 21:00:00 UTC becomes
    00:00:00 the next day (moves), and 20:59:59 UTC becomes 23:59:59 the same day (stays).
    The timestamp has no time zone marker in the files; it is read as UTC.
    """
    return (posted_at_utc + EAT_OFFSET).date()
