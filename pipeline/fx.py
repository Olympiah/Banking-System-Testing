"""Step 5: convert every transaction amount to KES (BR-11, BR-12, BR-14).

The bank reports in Kenya shillings, so a USD, EUR or GBP amount is multiplied by that day's
exchange rate. Three things can go wrong, and each has a rule:
- Rates exist only for weekdays (E4). A weekend posting uses the most recent earlier weekday's
  rate, which is Friday's, and fx_rate_date shows that Friday.
- A weekday with no rate means a wrong or missing KES amount, so the run stops before anything
  is loaded (missing_fx_rate).
- Money is exact: amount x rate is worked out as a Decimal and rounded half away from zero.

Faults F2, F3 and F7 break this step on purpose (docs/05-defect-catalogue.md, section 3). F7 is
also completed at load time, where the two money columns become DOUBLE (pipeline/load.py).
"""

from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from pipeline.config import Config
from pipeline.read import parse_date
from pipeline.result import MISSING_FX_RATE, RunError
from pipeline.validate import CURRENCIES

# The currencies that have a rate row. KES is the home currency: its rate is always 1.0000.
FOREIGN_CURRENCIES = tuple(code for code in CURRENCIES if code != "KES")
KES_RATE = Decimal("1.0000")

RATE_PLACES = Decimal("0.0001")  # exchange rates have 4 decimal places
AMOUNT_PLACES = Decimal("0.01")  # KES amounts have 2

# Fixed English names, because strftime("%A") follows the computer's language settings.
WEEKDAY_NAMES = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")

RateTable = dict[tuple[date, str], Decimal]  # (rate_date, currency) -> rate


# ----------------------------------------------------------------------------------------
# Rates
# ----------------------------------------------------------------------------------------


def clean_rates(rows: list[dict]) -> RateTable:
    """Turn the rows of fx_rates.csv (all text) into exact rates with 4 decimal places.

    A row whose date or rate cannot be read is left out, so the rate counts as missing and
    the run stops with a message that names it, instead of crashing on the bad value.
    """
    # The result is a lookup table: (date, currency) -> rate. Looking a rate up by key later is
    # simpler and faster than searching the list of rows for every transaction.
    rates: RateTable = {}
    for row in rows:
        rate_date = parse_date(row.get("rate_date"))
        try:
            # Decimal(text) is exact: "129.3668" stays 129.3668. A float would store a binary
            # approximation, and that error would show up as a wrong cent after conversion.
            rate = Decimal((row.get("rate_to_kes") or "").strip())
        except ArithmeticError:  # not a number at all
            continue
        if rate_date is None or not rate.is_finite() or rate <= 0:
            continue
        # quantize fixes the number of decimal places, so "129.37" is stored as 129.3700.
        rates[(rate_date, row.get("currency"))] = rate.quantize(RATE_PLACES)
    return rates


def _is_weekday(day: date) -> bool:
    return day.weekday() < 5  # Monday is 0, Friday is 4


def rate_date_for(business_date: date) -> date:
    """The date whose rate applies: the day itself on a weekday, Friday on a Saturday or Sunday."""
    # Step back one day at a time until a weekday is reached: Saturday needs one step back,
    # Sunday two, and a weekday none. Both weekend days therefore land on the same Friday.
    while not _is_weekday(business_date):
        business_date -= timedelta(days=1)
    return business_date


def _previous_weekday(day: date) -> date:
    day -= timedelta(days=1)
    while not _is_weekday(day):
        day -= timedelta(days=1)
    return day


def check_rates(rates: RateTable, transactions: list[dict]) -> None:
    """Raise RunError(missing_fx_rate) if a rate that is needed is not there.

    Two kinds of rate are needed: one for every weekday from the first to the last date in the
    file (for each of USD, EUR and GBP), and one for the date of every transaction that is not
    in KES. The second catches a transaction outside the file's dates. With several gaps, the
    earliest date is reported, and on one date USD before EUR before GBP.
    """
    # Collect every (date, currency) pair that must have a rate, then see which are absent.
    # A set is used so a pair needed twice is only checked once.
    needed: set[tuple[date, str]] = set()

    dates = [rate_date for rate_date, _ in rates]
    if dates:
        day, last = min(dates), max(dates)
        while day <= last:
            if _is_weekday(day):
                needed.update((day, currency) for currency in FOREIGN_CURRENCIES)
            day += timedelta(days=1)

    for row in transactions:
        if row["currency"] != "KES":
            needed.add((rate_date_for(row["business_date"]), row["currency"]))

    raise_if_missing(rates, needed)


def raise_if_missing(rates: RateTable, needed: set[tuple[date, str]]) -> None:
    """Raise RunError(missing_fx_rate) for the earliest (date, currency) pair with no rate.

    Public because step 7 (daily balances) has its own needed dates and must stop the run with
    the same message. The conversion step and the balance step therefore cannot disagree.
    """
    missing = [key for key in needed if key not in rates]
    if missing:
        # min() with this sort key picks the earliest date, and on the same date the currency
        # that comes first in USD, EUR, GBP order, so the message is the same on every run.
        day, currency = min(missing, key=lambda key: (key[0], FOREIGN_CURRENCIES.index(key[1])))
        message = (
            f"fx_rates.csv: no {currency} rate for {day.isoformat()} "
            f"(a {WEEKDAY_NAMES[day.weekday()]})"
        )
        raise RunError(MISSING_FX_RATE, message)


# ----------------------------------------------------------------------------------------
# Conversion
# ----------------------------------------------------------------------------------------


def to_kes(amount: Decimal, rate: Decimal, divide: bool = False) -> Decimal:
    """amount x rate in KES, rounded to 2 decimal places, halves away from zero (BR-14).

    Python's Decimal does the multiplication exactly and ROUND_HALF_UP does the rounding. For
    a positive amount, "half up" is "half away from zero": 4,682.865 becomes 4,682.87.
    `divide` is only for fault F3, which divides by the rate instead of multiplying.
    """
    result = amount / rate if divide else amount * rate
    return result.quantize(AMOUNT_PLACES, rounding=ROUND_HALF_UP)


def to_kes_float(amount: Decimal, rate: Decimal) -> float:
    """Fault F7 only: amount x rate in floating point, rounded with Python's round().

    float(33.33) is stored as a binary approximation just under 33.33, so 33.33 x 140.5 comes out
    as 4682.865 held a hair below the half, and round() takes it down to 4,682.86 instead of the
    correct 4,682.87 (EX-10). That one cent is the visible sign that money is held as floats.
    """
    return round(float(amount) * float(rate), 2)


def convert_to_kes(transactions: list[dict], rate_rows: list[dict], config: Config) -> list[dict]:
    """Return the transactions with fx_rate, fx_rate_date and amount_kes added.

    `transactions` are the rows from step 4, so each has a business_date. Raises RunError
    before converting anything if a needed rate is missing. The input rows are not changed.
    """
    rates = clean_rates(rate_rows)
    # The stop check runs before any conversion: nothing is converted, and later nothing is
    # loaded, if even one needed rate is missing.
    check_rates(rates, transactions)

    first_rate_date = min(rate_date for rate_date, _ in rates) if rates else None
    previous_day_rate = config.fault_on("F2")  # F2: the previous weekday's rate
    divide = config.fault_on("F3")  # F3: divide by the rate instead of multiplying
    use_floats = config.fault_on("F7")  # F7: do the conversion in floating point

    converted = []  # new rows: the rows given in are never edited
    for row in transactions:
        # KES follows the same weekend rule for the date, even though its rate never changes.
        fx_rate_date = rate_date_for(row["business_date"])
        if row["currency"] == "KES":
            fx_rate = KES_RATE
        else:
            # F2 reads the row of the day before but still reports the correct date, so the
            # wrong rate hides behind a correct-looking fx_rate_date. On the first date in the
            # file there is no earlier row, so that date's own rate is used.
            source_date = fx_rate_date
            if previous_day_rate and fx_rate_date != first_rate_date:
                source_date = _previous_weekday(fx_rate_date)
            fx_rate = rates[(source_date, row["currency"])]
        converted.append(
            {
                **row,
                "fx_rate": fx_rate,
                "fx_rate_date": fx_rate_date,
                # F7 on: a float rounded with round(). F7 off: the exact Decimal, as always.
                "amount_kes": to_kes_float(row["amount"], fx_rate)
                if use_floats
                else to_kes(row["amount"], fx_rate, divide),
            }
        )
    return converted
