"""Golden dataset: masking of personal data (BK-043, BK-044, BK-045).

Each test queries the golden warehouse through the golden_query fixture (tests/conftest.py).
Expected values are typed in from docs/04-expected-results.md.
"""

import pytest


@pytest.mark.integration
def test_verify_national_ids_are_masked_to_their_last_3_digits(golden_query):
    """Verify national IDs are masked to their last 3 digits.
    BK-043 | R6 | E5"""
    # ORDER BY fixes the row order, so the result can be compared with a list. valid_from puts
    # C00001's two versions oldest first.
    rows = golden_query(
        "SELECT customer_id, national_id_masked FROM dim_customer ORDER BY customer_id, valid_from"
    )

    expected = [
        ("C00001", "*****789"),  # EX-16: 23456789, Nairobi version
        ("C00001", "*****789"),  # EX-17: the same ID on the Mombasa version
        ("C00002", "*****567"),  # EX-18: 31234567
        ("C00003", "*****432"),  # EX-19: 28765432
    ]

    assert rows == expected, f"(customer_id, national_id_masked) rows: {rows}"


@pytest.mark.integration
def test_verify_a_254_phone_number_is_converted_to_07_format_before_masking(golden_query):
    """Verify phone numbers in the +254 format are converted to 07XXXXXXXX before masking.
    BK-044 | R6 | E5"""
    rows = golden_query("SELECT phone_masked FROM dim_customer WHERE customer_id = 'C00002'")

    # EX-18: +254722334455 becomes 0722334455 (10 digits), then 7 asterisks and the last 3
    # digits. Masking without converting first would leave more than 7 characters hidden.
    expected = [("*******455",)]

    assert rows == expected, f"C00002 (phone_masked): {rows}"


@pytest.mark.integration
def test_verify_the_part_of_each_email_before_the_at_sign_is_5_asterisks(golden_query):
    """Verify the part of each email before @ is replaced with exactly 5 asterisks.
    BK-045 | R6 | E5"""
    rows = golden_query(
        "SELECT customer_id, email_masked FROM dim_customer ORDER BY customer_id, valid_from"
    )

    # The names before @ have different lengths (amina.wanjiru, grace.m), but each becomes
    # exactly five asterisks.
    expected = [
        ("C00001", "*****@example.com"),  # EX-16
        ("C00001", "*****@example.com"),  # EX-17
        ("C00002", "*****@example.com"),  # EX-18
        ("C00003", "*****@example.com"),  # EX-19
    ]

    assert rows == expected, f"(customer_id, email_masked) rows: {rows}"
