"""Generate one scenario's source files into data/<scenario>/.

Usage: python -m generator.main --scenario main

This is the entry point. It runs the whole chain in order: build clean data, plant defects
(if the scenario allows it), then write the four files.
"""

import argparse

from generator import clean_data, config, defects, writers


def run(scenario_name: str) -> list[dict]:
    """Write the scenario's four source files. Returns what was planted (for the manifest)."""
    scenario = config.SCENARIOS[scenario_name]

    # 1. Clean data first. Order matters: accounts need customers, transactions need accounts.
    customers = clean_data.generate_customers(scenario.customers)
    accounts = clean_data.generate_accounts(customers)
    transactions = clean_data.generate_transactions(
        accounts, scenario.transactions, exact=scenario.exact_transactions
    )
    fx_rates = clean_data.generate_fx_rates()

    # 2. Plant defects, only where the scenario allows it (main) and the switch is on.
    #    The small scenarios stay clean so each run-stopping defect can be tested on its own.
    planted = []
    if scenario.plant_defects and config.DEFECT_SWITCHES["D10"]:
        customers, transactions, d10 = defects.apply_d10(customers, transactions)
        planted += d10

    # 3. Write the files. `planted` is returned (not written yet) for the manifest in step 7.
    writers.write_source_files(
        config.DATA_DIR / scenario.name, customers, accounts, transactions, fx_rates
    )
    return planted


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate Kestrel Bank source files.")
    parser.add_argument("--scenario", choices=list(config.SCENARIOS), default="main")
    args = parser.parse_args()
    planted = run(args.scenario)
    print(f"Wrote {config.DATA_DIR / args.scenario}")
    print(f"Planted rows: {len(planted)}")


if __name__ == "__main__":
    main()
