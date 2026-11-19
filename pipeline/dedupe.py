"""Step 3: remove duplicate transactions (BR-03).

The core banking feed can send the same transaction twice (D1). Loading both would double the
money in the account and break every balance and total, so a transaction ID loads only once.
The first occurrence in the feed wins. Each later copy is quarantined as
duplicate_transaction_id, not silently dropped, so it is still counted and the totals still
reconcile (rows in = rows loaded + rows rejected).
"""

from pipeline.config import Config
from pipeline.validate import DUPLICATE_TRANSACTION_ID, rejection_record


def deduplicate_transactions(
    transactions: list[dict], config: Config
) -> tuple[list[dict], list[dict]]:
    """Return (kept rows, rejection records) from the transactions accepted by step 2.

    "First" means first in file order, among the rows that passed step 2. A row that step 2
    rejected never reaches this step, so it cannot make a later valid copy a duplicate: if
    the first copy was bad and the second is fine, the second is the one that loads.
    """
    if config.fault_on("F1"):
        # F1: skip the deduplication step. Every row is kept, so a transaction sent twice is
        # loaded twice, and nothing is rejected for being a duplicate. Money is double counted
        # in balances and totals, which is what the fault is meant to cause.
        return list(transactions), []

    seen_ids: set[str] = set()
    kept, rejected = [], []
    for row in transactions:
        transaction_id = row["transaction_id"]
        if transaction_id in seen_ids:
            # The record shows the row as it arrived (source_row), not the cleaned copy.
            rejected.append(
                rejection_record(
                    "transactions.json",
                    "transaction_id",
                    row["source_row"],
                    DUPLICATE_TRANSACTION_ID,
                )
            )
        else:
            seen_ids.add(transaction_id)
            kept.append(row)
    return kept, rejected
