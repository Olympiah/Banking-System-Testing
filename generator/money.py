"""Exact decimal helpers. Money is never a float (amounts: 2 places, rates: 4 places).

Why this file exists: a float stores 33.33 * 140.5 as just under 4682.865, so it rounds to 4682.86
instead of 4682.87. That one-cent error is the planted fault F7. Every money value in the
generator goes through these helpers, so it is always an exact Decimal.
"""

from decimal import ROUND_HALF_UP, Decimal

# The smallest step for each kind of number: one cent, and one ten-thousandth for rates.
AMOUNT_QUANTUM = Decimal("0.01")
RATE_QUANTUM = Decimal("0.0001")


def _exact(value) -> Decimal:
    # Refuse floats outright: by the time a float exists, the value may already be wrong.
    if isinstance(value, float):
        raise TypeError(f"Money must not be a float: {value!r}. Use Decimal, int or str.")
    return value if isinstance(value, Decimal) else Decimal(value)


def to_amount(value) -> Decimal:
    """Round to 2 decimal places, halves away from zero (BR-14)."""
    # ROUND_HALF_UP in Python's decimal module means "away from zero" on a tie: 0.005 -> 0.01.
    return _exact(value).quantize(AMOUNT_QUANTUM, rounding=ROUND_HALF_UP)


def to_rate(value) -> Decimal:
    """Round to 4 decimal places, halves away from zero."""
    return _exact(value).quantize(RATE_QUANTUM, rounding=ROUND_HALF_UP)


def amount_from_cents(cents: int) -> Decimal:
    """Build an amount from a whole number of cents, e.g. 125050 becomes 1250.50."""
    # Random amounts are drawn as whole cents (integers), then converted here. No float is used.
    # scaleb(-2) moves the decimal point two places left.
    return to_amount(Decimal(cents).scaleb(-2))


def rate_from_units(units: int) -> Decimal:
    """Build a rate from a whole number of ten-thousandths, e.g. 1295000 becomes 129.5000."""
    return to_rate(Decimal(units).scaleb(-4))
