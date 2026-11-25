"""Golden dataset: customer history (BK-049).

The test queries the golden warehouse through the golden_query fixture (tests/conftest.py).
Expected values are typed in from docs/04-expected-results.md.
"""

from datetime import date

import pytest


@pytest.mark.integration
def test_verify_an_address_change_adds_a_version_and_keeps_the_old_one(golden_query):
    """Verify an address change creates a new customer version and keeps the old one.
    BK-049 | R12 | E3"""
    # Every version of Amina (C00001), oldest first.
    rows = golden_query(
        "SELECT city, valid_from, valid_to, is_current FROM dim_customer "
        "WHERE customer_id = 'C00001' ORDER BY valid_from"
    )

    expected = [
        # EX-16: the old version ends the day before the new one starts, and is not current.
        ("Nairobi", date(2026, 3, 1), date(2026, 3, 13), False),
        # EX-17: the new version is open-ended (9999-12-31) and current.
        ("Mombasa", date(2026, 3, 14), date(9999, 12, 31), True),
    ]

    assert rows == expected, f"C00001 (city, valid_from, valid_to, is_current) rows: {rows}"
