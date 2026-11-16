"""Planted data defects. Each takes clean rows and returns changed copies plus what it planted.

A planted defect is bad (or awkward) data put into the source files on purpose, so the tests
have something to catch. Each defect function:
  1. copies the clean rows (the clean data is never changed in place),
  2. changes a chosen set of rows,
  3. records every change in a `planted` list, which becomes the defect manifest later. The
     manifest is how the detection rate is calculated: it says exactly what was planted and where.
"""

from generator import config
from generator.clean_data import make_rng


def _share(n: int, percent: int) -> int:
    """percent of n, rounded half up, in whole numbers."""
    # Integer maths only (no 0.1 * n), so the count is exact and the same on every machine.
    return (n * percent + 50) // 100


def apply_d10(customers: list[dict], transactions: list[dict]) -> tuple[list, list, list]:
    """D10: messy formats that must be cleaned and loaded, never rejected.

    About 10% of amounts of 1,000 or more become text with thousands separators ("1,250.00"),
    and about 30% of customers' dates of birth become DD/MM/YYYY (the rest stay YYYY-MM-DD).
    Returns the changed customers, the changed transactions and one entry per planted row.
    """
    # Own random stream for D10, so changing this defect never shifts the clean data.
    rng = make_rng("D10")
    # Copy every row so the caller's clean data is left untouched.
    customers = [dict(row) for row in customers]
    transactions = [dict(row) for row in transactions]
    planted = []

    # Part 1: amounts as text. Only amounts of 1,000 or more, because only those have a
    # thousands separator to write. rng.sample picks exactly 10% of them, without repeats.
    large = [i for i, t in enumerate(transactions) if t["amount"] >= config.D10_AMOUNT_MIN]
    for i in sorted(rng.sample(large, _share(len(large), config.D10_AMOUNT_TEXT_PERCENT))):
        # ",.2f" on a Decimal adds the separators and keeps 2 decimals, exactly (no float).
        transactions[i]["amount"] = f"{transactions[i]['amount']:,.2f}"
        planted.append(
            {
                "id": "D10",
                "kind": "defect",
                "file": "transactions.json",
                "record_id": transactions[i]["transaction_id"],
                "expected_reason": None,  # nothing is rejected: the pipeline must clean it
                "detail": f"amount written as text with thousands separators: "
                f'"{transactions[i]["amount"]}"',
            }
        )

    # Part 2: dates of birth. 30% of customers get DD/MM/YYYY. The rest keep YYYY-MM-DD,
    # which the writer produces. The pipeline has to read both formats.
    n_dob = _share(len(customers), config.D10_DOB_DDMMYYYY_PERCENT)
    for i in sorted(rng.sample(range(len(customers)), n_dob)):
        customers[i]["date_of_birth"] = customers[i]["date_of_birth"].strftime("%d/%m/%Y")
        planted.append(
            {
                "id": "D10",
                "kind": "defect",
                "file": "customers.csv",
                "record_id": customers[i]["customer_id"],
                "expected_reason": None,
                "detail": f"date_of_birth written as DD/MM/YYYY: {customers[i]['date_of_birth']}",
            }
        )
    return customers, transactions, planted
