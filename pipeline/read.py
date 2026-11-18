"""Read the four source files into rows, and clean the messy values (D10).

A row is a plain dict from column name to value. Reading does not judge anything: whether a
value is acceptable is decided in step 2 (validate.py). What this file adds is the cleaning
functions that step 2 uses to turn text into exact numbers and dates.

The two rules that matter most here:
- Money is never a float. A float stores 33.33 as a binary approximation, and the error shows
  up as a wrong cent after conversion (fault F7). So JSON numbers are read as Decimal.
- A value that cannot be read gives None, not an exception, so one bad row is quarantined
  instead of crashing the whole night's run.
"""

import csv
import json
import re
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

# ----------------------------------------------------------------------------------------
# Reading the files
# ----------------------------------------------------------------------------------------


def _read_csv(path: Path) -> list[dict]:
    # utf-8-sig drops the invisible byte-order mark Excel adds. Every value stays text here,
    # including empty ones (a blank closed_date is the empty string).
    with path.open(newline="", encoding="utf-8-sig") as handle:
        return list(csv.DictReader(handle))


def read_customers(path: Path) -> list[dict]:
    return _read_csv(path)


def read_accounts(path: Path) -> list[dict]:
    return _read_csv(path)


def read_fx_rates(path: Path) -> list[dict]:
    return _read_csv(path)


def read_transactions(path: Path) -> list[dict]:
    # parse_float=Decimal: a JSON number such as 59.38 becomes Decimal("59.38"), exact, and
    # never passes through a float. Amounts sent as text (D10) stay text until parse_amount.
    with path.open(encoding="utf-8") as handle:
        return json.load(handle, parse_float=Decimal)


# ----------------------------------------------------------------------------------------
# Cleaning amounts
# ----------------------------------------------------------------------------------------

# Two accepted shapes of text: plain "1250.50", or with thousands separators "1,250.50".
# Anything else ("12,50", "1e3", "abc", "NaN") is unreadable. Being strict stops a malformed
# value from being read as a different amount.
_PLAIN_NUMBER = re.compile(r"-?\d+(\.\d+)?")
_GROUPED_NUMBER = re.compile(r"-?\d{1,3}(,\d{3})+(\.\d+)?")


def parse_amount(value) -> Decimal | None:
    """An exact Decimal for a readable amount, or None if it cannot be read as a number.

    This only reads the value. Whether it is allowed (greater than zero) is a business rule
    and is checked in validate.py.
    """
    if isinstance(value, bool):  # in Python, True is an int; a boolean is not an amount
        return None
    if isinstance(value, Decimal):  # a JSON number, already exact
        return value if value.is_finite() else None
    if isinstance(value, int):
        return Decimal(value)
    if isinstance(value, str):  # the D10 case: text, possibly with thousands separators
        text = value.strip()
        if _PLAIN_NUMBER.fullmatch(text) or _GROUPED_NUMBER.fullmatch(text):
            return Decimal(text.replace(",", ""))
    return None  # includes floats: money is never a float, so one here is not readable


# ----------------------------------------------------------------------------------------
# Cleaning dates
# ----------------------------------------------------------------------------------------

# Each pattern checks the exact shape first, because Python's own date parsers also accept
# looser shapes (such as 20260305 or 2026-3-5) that the data dictionary does not allow.
_ISO_DATE = re.compile(r"(\d{4})-(\d{2})-(\d{2})")
_DAY_FIRST_DATE = re.compile(r"(\d{2})/(\d{2})/(\d{4})")
_ISO_TIMESTAMP = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}")


def _make_date(year: str, month: str, day: str) -> date | None:
    try:
        return date(int(year), int(month), int(day))
    except ValueError:  # the shape is right but the date is not real, for example 2026-02-30
        return None


def parse_date(value) -> date | None:
    """A date in the form YYYY-MM-DD, or None."""
    if not isinstance(value, str):
        return None
    match = _ISO_DATE.fullmatch(value.strip())
    return _make_date(*match.groups()) if match else None


def parse_date_of_birth(value) -> date | None:
    """A date of birth in either allowed form, YYYY-MM-DD or DD/MM/YYYY (D10), or None."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if match := _ISO_DATE.fullmatch(text):
        return _make_date(*match.groups())
    if match := _DAY_FIRST_DATE.fullmatch(text):
        day, month, year = match.groups()  # day comes first in this form
        return _make_date(year, month, day)
    return None


def parse_timestamp(value) -> datetime | None:
    """A timestamp in the form YYYY-MM-DDTHH:MM:SS, or None. No time zone marker: it is UTC."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not _ISO_TIMESTAMP.fullmatch(text):
        return None
    try:
        return datetime.fromisoformat(text)
    except ValueError:  # right shape, impossible value, for example hour 25
        return None
