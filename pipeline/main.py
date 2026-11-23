"""Run the whole pipeline on one scenario: python -m pipeline.main --scenario main

The steps run in this order (docs/02-test-plan.md, docs/03-data-dictionary.md):

    1 schema check -> 2 validate -> 3 dedupe -> threshold check -> 4 business date
    -> 5 KES conversion -> 6 masking -> 7 daily balances -> 8 reconcile -> load

Nothing is written to the warehouse until the very last step. If any step stops the run (a
RunError), the load still runs but with six empty tables, so a stopped run never leaves partial
or old data behind. Exit code: 0 when the run completes, 1 when it stops.
"""

import argparse
import sys
from collections import Counter
from pathlib import Path

from pipeline.balances import calculate_daily_balances
from pipeline.business_step import add_business_date
from pipeline.config import REPO_ROOT, Config, load_config
from pipeline.dedupe import deduplicate_transactions
from pipeline.fx import convert_to_kes
from pipeline.load import build_tables, empty_tables, load_warehouse
from pipeline.mask import mask_customers, mask_rejections
from pipeline.read import read_accounts, read_customers, read_fx_rates, read_transactions
from pipeline.reconcile import reconcile
from pipeline.result import RunError, RunResult
from pipeline.schema import check_schemas
from pipeline.threshold import check_thresholds
from pipeline.validate import validate_all

# Source files live in data/<scenario>/ at the repo root; the warehouse is written next to them.
DATA_DIR = REPO_ROOT / "data"


def _transform(input_dir: Path, config: Config) -> tuple[dict[str, list[dict]], list[dict]]:
    """Steps 1 to 8: read the files and build the rows of the six tables.

    Returns (the six tables as lists of rows, the rejection records). Raises RunError when a
    step stops the run. Nothing here touches the warehouse.
    """
    check_schemas(input_dir)  # step 1: stops with schema_mismatch before anything is read

    # Read the four files exactly as they are. These are the "source" figures that step 8
    # reconciles against, so they must never be edited after this point.
    source_customers = read_customers(input_dir / "customers.csv")
    source_accounts = read_accounts(input_dir / "accounts.csv")
    source_transactions = read_transactions(input_dir / "transactions.json")
    fx_rows = read_fx_rates(input_dir / "fx_rates.csv")

    # Step 2: accepted rows and rejection records. Step 3: remove duplicate transaction IDs.
    validated = validate_all(source_customers, source_accounts, source_transactions, config)
    transactions, duplicate_rejections = deduplicate_transactions(validated.transactions, config)
    rejected = validated.rejected + duplicate_rejections

    # The threshold check closes step 3: it counts the rejections of steps 2 and 3 together,
    # per file, against the number of rows in each file as read. It stops the run if too many.
    check_thresholds(
        {
            "customers.csv": len(source_customers),
            "accounts.csv": len(source_accounts),
            "transactions.json": len(source_transactions),
        },
        rejected,
        config.rejection_threshold,
    )

    transactions = add_business_date(transactions, config)  # step 4
    transactions = convert_to_kes(transactions, fx_rows, config)  # step 5 (may stop the run)
    customers = mask_customers(validated.customers, config)  # step 6
    rejected = mask_rejections(rejected, config)  # step 6, for the raw rows in rejected_records
    balances = calculate_daily_balances(validated.accounts, transactions, fx_rows, config)  # step 7

    # Shape the rows into table rows first (this is where F9 can remove customer versions), so
    # that step 8 reconciles against the rows that will really be loaded.
    tables = build_tables(customers, validated.accounts, transactions, balances, rejected, config)

    # Step 8. Source = the rows as read; loaded = the table rows going to the warehouse;
    # rejected = the quarantine records. Three separate lists, so the check can really fail.
    tables["recon_report"] = reconcile(
        source_customers=source_customers,
        source_accounts=source_accounts,
        source_transactions=source_transactions,
        loaded_customers=tables["dim_customer"],
        loaded_accounts=tables["dim_account"],
        loaded_transactions=tables["fact_transaction"],
        rejected=rejected,
    )
    return tables, rejected


def run(
    scenario: str,
    output: Path | None = None,
    config: Config | None = None,
    data_dir: Path | None = None,
) -> RunResult:
    """Run the pipeline on data/<scenario>/ and write the warehouse to `output`.

    `output` defaults to data/<scenario>/warehouse.duckdb. `config` defaults to the settings
    files (all faults off); a test passes its own to switch a fault on. `data_dir` is the
    folder that holds the scenario folders (default data/); a test points it at a temporary folder.
    Running again on the same `output` replaces the tables (see load.py).
    """
    config = config or load_config()
    input_dir = Path(data_dir or DATA_DIR) / scenario  # DATA_DIR is looked up at call time
    output = Path(output) if output else input_dir / "warehouse.duckdb"

    try:
        tables, rejected = _transform(input_dir, config)
        status, error = "completed", None
    except RunError as stop:
        # A stopped run: no rows anywhere, but all six tables are still created (empty).
        tables, rejected = empty_tables(), []
        status, error = "stopped", stop

    row_counts = load_warehouse(output, tables, config)
    return RunResult(
        status=status,
        error=error,
        rows_loaded=row_counts,
        rejected_by_reason=dict(Counter(record["reason"] for record in rejected)),
    )


def main(argv: list[str] | None = None) -> int:
    """The command line. Returns the exit code: 0 when the run completes, 1 when it stops."""
    parser = argparse.ArgumentParser(description="Run the Kestrel Bank nightly ETL pipeline.")
    parser.add_argument("--scenario", required=True, help="folder name under data/, e.g. main")
    parser.add_argument(
        "--output", type=Path, help="warehouse file (default: data/<scenario>/warehouse.duckdb)"
    )
    args = parser.parse_args(argv)

    result = run(args.scenario, args.output)
    if result.stopped:
        print(result.error)  # for example: missing_fx_rate: fx_rates.csv: no USD rate for ...
        return 1
    for table, count in result.rows_loaded.items():
        print(f"{table}: {count} rows")
    return 0


if __name__ == "__main__":
    sys.exit(main())
