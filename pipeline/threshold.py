"""The rejection threshold: stop the run when too much of a file was rejected (BR-21).

Quarantining a few bad rows is normal. A large share is a different problem: it usually means
something is wrong upstream (a wrong currency format, a broken export), and loading the rest
would give the bank a warehouse that looks complete but is missing a big slice of its data.
So the run stops before anything is loaded.

This lives in its own file, not in validate.py, because it is a different kind of decision:
validate.py judges one row, this judges a whole file, using the rejections from steps 2 and 3
together. It runs at the end of step 3, so nothing has been written when it stops the run.
"""

from decimal import ROUND_HALF_UP, Decimal

from pipeline.result import REJECTION_THRESHOLD_EXCEEDED, RunError

# Fixed order, as agreed: the first file over the limit is the one named in the error.
FILES_IN_ORDER = ("customers.csv", "accounts.csv", "transactions.json")


def _show_percent(value: Decimal, decimals: int) -> str:
    """Round half up to a number of decimals, for the message (for example '8.0')."""
    return str(value.quantize(Decimal(1).scaleb(-decimals), rounding=ROUND_HALF_UP))


def _percent_text(rejected: int, total: int, threshold_percent: Decimal) -> str:
    """The rejected share as text: one decimal, for example 8.0.

    A file just over the limit can round to the limit itself (1,001 rejected of 20,000 is
    5.005%, which one decimal shows as 5.0%), and "5.0% rejected, threshold is 5%" would look
    like a wrong error. So add decimals until the shown number is different from the limit.
    """
    percent = Decimal(rejected) * 100 / Decimal(total)
    decimals = 1
    while _show_percent(percent, decimals) == _show_percent(threshold_percent, decimals):
        decimals += 1
        if decimals > 6:  # safety stop; unreachable in practice
            break
    return _show_percent(percent, decimals)


def check_thresholds(row_counts: dict[str, int], rejected: list[dict], threshold: Decimal) -> None:
    """Raise RunError(rejection_threshold_exceeded) if any file is over the threshold.

    `row_counts` is the number of rows in each source file as read, `rejected` is every
    quarantine record from steps 2 and 3, and `threshold` is the share from thresholds.yaml
    (Decimal("0.05") for 5%). More than the threshold stops the run; exactly the threshold
    still loads (BR-21).
    """
    for file_name in FILES_IN_ORDER:
        total = row_counts[file_name]
        rejected_count = sum(1 for record in rejected if record["source_file"] == file_name)

        # Exact Decimal arithmetic, and multiplication instead of division: "rejected / total >
        # 5%" on floats could land a hair either side of 5% for a file at exactly the limit.
        # A file with no rows has nothing rejected, so 0 > 0 is false: it counts as 0%, and
        # there is no division by zero.
        if rejected_count > threshold * total:
            threshold_percent = threshold * 100
            message = (
                f"{file_name}: {_percent_text(rejected_count, total, threshold_percent)}% of rows "
                f"rejected ({rejected_count} of {total}), "
                f"threshold is {format(threshold_percent.normalize(), 'f')}%"
            )
            raise RunError(REJECTION_THRESHOLD_EXCEEDED, message)
