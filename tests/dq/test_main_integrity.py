"""Main dataset: loaded rows are consistent with each other (BK-011, BK-012, BK-015).

Each test runs SQL on the warehouse built from the full-size main dataset, through the
main_query fixture (tests/conftest.py). Each looks for rows that break a rule, so the expected
result is no rows. Each also counts the rows it had to look at, so that an empty table cannot
pass just because there was nothing to check.
"""

import pytest


@pytest.mark.dq
def test_verify_every_loaded_transaction_has_its_account_in_dim_account(main_query):
    """Verify every loaded transaction's account exists in dim_account.
    BK-011 | R10 | D2"""
    # COUNT(*) returns one row with one value; [0][0] takes that value out.
    checked = main_query("SELECT COUNT(*) FROM fact_transaction")[0][0]
    # LEFT JOIN keeps every transaction. Where no account matches, the account columns are NULL,
    # so "a.account_id IS NULL" leaves only the transactions without an account.
    orphans = main_query(
        "SELECT f.transaction_id, f.account_id FROM fact_transaction f "
        "LEFT JOIN dim_account a ON f.account_id = a.account_id "
        "WHERE a.account_id IS NULL"
    )

    # BR-06: no orphans, among more than zero transactions.
    assert (checked > 0, orphans) == (True, []), (
        f"{checked} transactions checked; (transaction_id, account_id) with no account: {orphans}"
    )


@pytest.mark.dq
def test_verify_every_loaded_account_has_its_customer_in_dim_customer(main_query):
    """Verify every loaded account's customer exists in dim_customer.
    BK-012 | R10 | D3"""
    checked = main_query("SELECT COUNT(*) FROM dim_account")[0][0]  # accounts to look at
    # A customer has one dim_customer row per version, so an account may match several rows.
    # That does not matter here: only accounts that match none are kept.
    orphans = main_query(
        "SELECT a.account_id, a.customer_id FROM dim_account a "
        "LEFT JOIN dim_customer c ON a.customer_id = c.customer_id "
        "WHERE c.customer_id IS NULL"
    )

    # BR-07: no orphans, among more than zero accounts.
    assert (checked > 0, orphans) == (True, []), (
        f"{checked} accounts checked; (account_id, customer_id) with no customer: {orphans}"
    )


@pytest.mark.dq
def test_verify_no_loaded_transaction_is_outside_its_accounts_open_period(main_query):
    """Verify no loaded transaction falls outside its account's open and close dates.
    BK-015 | R11 | D4, D5"""
    # How many transactions have an account to compare their date with.
    checked = main_query(
        "SELECT COUNT(*) FROM fact_transaction f JOIN dim_account a USING (account_id)"
    )[0][0]
    # Rows dated before the account opened, or after it closed. closed_date is NULL while an
    # account is open, so the second half applies only to closed accounts. A posting on the
    # opening day or the closing day itself is allowed, which is why < and > are strict.
    outside = main_query(
        "SELECT f.transaction_id, f.account_id, f.business_date, a.opened_date, a.closed_date "
        "FROM fact_transaction f JOIN dim_account a USING (account_id) "
        "WHERE f.business_date < a.opened_date "
        "OR (a.closed_date IS NOT NULL AND f.business_date > a.closed_date)"
    )

    # BR-08: no rows outside the open period, among more than zero transactions.
    assert (checked > 0, outside) == (True, []), (
        f"{checked} transactions checked; outside the open period (transaction_id, account_id, "
        f"business_date, opened_date, closed_date): {outside}"
    )
