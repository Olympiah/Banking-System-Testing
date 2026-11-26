"""Main dataset: duplicate transactions and corrections of reversals (BK-023, BK-024, BK-056,
BK-057).

main_query (tests/conftest.py) runs SQL on the warehouse built from the full-size main dataset.
main_manifest is the generator's list of what it planted; it says which IDs to look up.
Each test also checks that there was something to look at, so an empty table cannot pass.
On failure, up to 10 offending rows are printed ([:10] keeps the first ten items of a list).
"""

from collections import Counter

import pytest


@pytest.mark.dq
def test_verify_a_transaction_id_sent_twice_is_loaded_only_once(main_query):
    """Verify a transaction ID sent twice is loaded only once. BK-023 | R2 | D1"""
    # COUNT(*) gives one row with one value; [0][0] takes the number out.
    checked = main_query("SELECT COUNT(*) FROM fact_transaction")[0][0]
    # GROUP BY puts rows with the same ID together; HAVING keeps only the groups with 2 or more.
    repeated = main_query(
        "SELECT transaction_id, COUNT(*) FROM fact_transaction "
        "GROUP BY transaction_id HAVING COUNT(*) > 1 ORDER BY transaction_id"
    )

    # BR-03: no ID appears twice, among more than zero transactions.
    assert (checked > 0, len(repeated)) == (True, 0), (
        f"{checked} transactions checked; {len(repeated)} IDs loaded more than once, first 10 "
        f"(transaction_id, times loaded): {repeated[:10]}"
    )


@pytest.mark.dq
def test_verify_the_second_copy_of_a_duplicate_is_rejected_as_duplicate_transaction_id(
    main_query, main_manifest
):
    """Verify the second copy of a duplicate transaction is rejected with reason
    duplicate_transaction_id. BK-024 | R2 | D1"""
    # The IDs the generator sent twice (one manifest entry for each planted second copy).
    ids = [entry["record_id"] for entry in main_manifest["entries"] if entry["id"] == "D1"]

    # Every loaded row with one of those IDs. list_contains(?, column) is true when the column's
    # value is in the list passed for the ? mark.
    loaded = main_query(
        "SELECT transaction_id FROM fact_transaction WHERE list_contains(?, transaction_id)", [ids]
    )
    # Every quarantined row with one of those IDs, with its file and reason.
    rejected = main_query(
        "SELECT source_file, record_id, reason FROM rejected_records "
        "WHERE list_contains(?, record_id)",
        [ids],  # the one ? is filled with the whole list
    )

    # What should be there: each ID once in each table. Rows come back as tuples, so a one-column
    # row is written (transaction_id,). Counter counts how often each row appears.
    expected_loaded = Counter((transaction_id,) for transaction_id in ids)
    expected_rejected = Counter(
        ("transactions.json", transaction_id, "duplicate_transaction_id") for transaction_id in ids
    )
    # a - b keeps what is in a and not in b: first the missing rows, then the extra ones.
    problems = {
        "not loaded": sorted((expected_loaded - Counter(loaded)).elements()),
        "loaded more than once": sorted((Counter(loaded) - expected_loaded).elements()),
        "missing from rejected_records": sorted((expected_rejected - Counter(rejected)).elements()),
        "unexpected in rejected_records": sorted(
            (Counter(rejected) - expected_rejected).elements()
        ),
    }
    # Keep only the kinds of problem that happened: {name: (how many, first 10 rows)}.
    found = {name: (len(rows), rows[:10]) for name, rows in problems.items() if rows}

    # len(ids) > 0: with no planted duplicate there would be nothing to check.
    assert (len(ids) > 0, found) == (True, {}), (
        f"{len(ids)} planted duplicates. Problems (count, first 10): {found}"
    )


@pytest.mark.dq
def test_verify_no_reversed_transaction_has_more_than_one_correction(main_query):
    """Verify no reversed transaction has more than one correction. BK-056 | R5 | E2"""
    # How many corrections were loaded, so that "none found" means something.
    count_sql = "SELECT COUNT(*) FROM fact_transaction WHERE txn_type = 'correction'"
    checked = main_query(count_sql)[0][0]
    # Group the corrections by the transaction they replace; keep targets with 2 or more.
    repeated = main_query(
        "SELECT reverses_transaction_id, COUNT(*) FROM fact_transaction "
        "WHERE txn_type = 'correction' "
        "GROUP BY reverses_transaction_id HAVING COUNT(*) > 1 ORDER BY reverses_transaction_id"
    )

    # BR-15: at most one correction each, among more than zero corrections.
    assert (checked > 0, len(repeated)) == (True, 0), (
        f"{checked} corrections checked; {len(repeated)} targets with more than one, first 10 "
        f"(reversed transaction, corrections): {repeated[:10]}"
    )


@pytest.mark.dq
def test_verify_every_correction_replaces_a_reversed_transaction_like_for_like(main_query):
    """Verify every correction points at a reversed transaction on the same account, direction
    and currency. BK-057 | R5 | E2"""
    count_sql = "SELECT COUNT(*) FROM fact_transaction WHERE txn_type = 'correction'"
    checked = main_query(count_sql)[0][0]
    # c is the correction, o is the original it points at. LEFT JOIN keeps a correction even when
    # no original is found (then every o. column is NULL). The WHERE keeps only broken ones.
    broken = main_query(
        "SELECT c.transaction_id, c.reverses_transaction_id, o.status, "
        "c.account_id, o.account_id, c.direction, o.direction, c.currency, o.currency "
        "FROM fact_transaction c "
        "LEFT JOIN fact_transaction o ON c.reverses_transaction_id = o.transaction_id "
        "WHERE c.txn_type = 'correction' AND ("
        "o.transaction_id IS NULL "  # the target is missing
        "OR o.status <> 'reversed' "  # the target was never reversed
        "OR c.account_id <> o.account_id "  # a different account
        "OR c.direction <> o.direction "  # an offset would have the opposite direction
        "OR c.currency <> o.currency) "  # a different currency
        "ORDER BY c.transaction_id"
    )

    # BR-15: no broken correction, among more than zero corrections.
    assert (checked > 0, len(broken)) == (True, 0), (
        f"{checked} corrections checked; {len(broken)} broken, first 10 (correction, target, "
        f"target status, account x2, direction x2, currency x2): {broken[:10]}"
    )
