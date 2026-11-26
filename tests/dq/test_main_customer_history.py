"""Main dataset: customer history (BK-050, BK-051, BK-052).

main_query (tests/conftest.py) runs SQL on the warehouse built from the full-size main dataset.
A customer who moved has one dim_customer row per version, each with valid_from and valid_to.
On failure, up to 10 offending rows are printed.
"""

import pytest

# lag(x) OVER (PARTITION BY customer_id ORDER BY valid_from) gives the value of x on the same
# customer's previous version, or NULL for the first version. "WITH versions AS (...)" names
# that result so the queries below can read from it like a table.
VERSIONS = (
    "WITH versions AS (SELECT customer_id, valid_from, valid_to, city, "
    "lag(valid_to) OVER (PARTITION BY customer_id ORDER BY valid_from) AS previous_valid_to, "
    "lag(city) OVER (PARTITION BY customer_id ORDER BY valid_from) AS previous_city "
    "FROM dim_customer) "
)
# A "pair" is a version together with the one before it. Only later versions have one.
COUNT_PAIRS = VERSIONS + "SELECT COUNT(*) FROM versions WHERE previous_valid_to IS NOT NULL"


@pytest.mark.dq
def test_verify_each_customer_has_exactly_one_current_row(main_query):
    """Verify each customer has exactly one current row. BK-050 | R12 | E3"""
    # How many different customers there are to look at.
    checked = main_query("SELECT COUNT(DISTINCT customer_id) FROM dim_customer")[0][0]
    # CASE turns is_current into 1 or 0, and SUM adds them up for each customer. HAVING keeps
    # the customers whose total is not 1: none current, or two or more.
    wrong = main_query(
        "SELECT customer_id, SUM(CASE WHEN is_current THEN 1 ELSE 0 END) FROM dim_customer "
        "GROUP BY customer_id HAVING SUM(CASE WHEN is_current THEN 1 ELSE 0 END) <> 1 "
        "ORDER BY customer_id"
    )

    # BR-18: no such customer, among more than zero customers.
    assert (checked > 0, len(wrong)) == (True, 0), (
        f"{len(wrong)} of {checked} customers do not have exactly one current row, first 10 "
        f"(customer_id, current rows): {wrong[:10]}"
    )


@pytest.mark.dq
def test_verify_a_customers_versions_do_not_overlap_or_leave_gaps(main_query):
    """Verify a customer's versions do not overlap or leave gaps. BK-051 | R12 | E3"""
    pairs = main_query(COUNT_PAIRS)[0][0]  # versions that follow an earlier one
    # Each version must start the day after the previous one ends. An earlier start is an
    # overlap, a later one a gap; <> (not equal) catches both. "+ 1" adds one day to a date.
    broken = main_query(
        VERSIONS + "SELECT customer_id, previous_valid_to, valid_from FROM versions "
        "WHERE previous_valid_to IS NOT NULL AND valid_from <> previous_valid_to + 1 "
        "ORDER BY customer_id, valid_from"
    )

    # BR-18: no broken pair. pairs > 0: if every customer had one version only, there would be
    # nothing to compare, and the main dataset has customers who moved (E3).
    assert (pairs > 0, len(broken)) == (True, 0), (
        f"{len(broken)} of {pairs} version pairs overlap or leave a gap, first 10 "
        f"(customer_id, previous valid_to, valid_from): {broken[:10]}"
    )


@pytest.mark.dq
def test_verify_every_address_change_moves_the_customer_to_a_different_city(main_query):
    """Verify every planted address change moves the customer to a different city.
    BK-052 | R12 | E3"""
    pairs = main_query(COUNT_PAIRS)[0][0]  # versions that follow an earlier one
    # The pairs where the city stayed the same. For a first version previous_city is NULL, and
    # NULL = anything is never true, so first versions are left out.
    same = main_query(
        VERSIONS + "SELECT customer_id, valid_from, city FROM versions "
        "WHERE city = previous_city ORDER BY customer_id, valid_from"
    )

    # BR-18 and E3: no pair shares a city, among more than zero pairs.
    assert (pairs > 0, len(same)) == (True, 0), (
        f"{len(same)} of {pairs} version pairs have the same city, first 10 "
        f"(customer_id, valid_from, city): {same[:10]}"
    )
