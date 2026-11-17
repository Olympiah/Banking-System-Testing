"""Generate one scenario's source files into data/<scenario>/.

Usage: python -m generator.main --scenario main

This is the entry point. It runs the whole chain in order: build clean data, plant defects
(if the scenario allows it), then write the four files and the defect manifest.
"""

import argparse

from generator import clean_data, config, defects, edge_cases, writers


def run(scenario_name: str) -> list[dict]:
    """Write the scenario's four source files and its defect manifest. Returns what was planted."""
    scenario = config.SCENARIOS[scenario_name]

    # 1. Clean data first. Order matters: accounts need customers, transactions need accounts.
    customers = clean_data.generate_customers(scenario.customers)
    accounts = clean_data.generate_accounts(customers)
    transactions = clean_data.generate_transactions(
        accounts,
        scenario.transactions,
        exact=scenario.exact_transactions,
        edge_cases=scenario.edge_cases,  # E1 and E2 are built into the transactions
    )
    fx_rates = clean_data.generate_fx_rates()

    # 2. Edge cases and defects, only where the scenario allows it (main).
    #    The small scenarios stay clean so each run-stopping defect can be tested on its own.
    #    Order matters: E5 (phones), then D10 (date formats), then E3 (moves), so a moved
    #    customer keeps the same phone form and date-of-birth format.
    planted = []
    if scenario.edge_cases:
        customers, e5 = edge_cases.apply_e5(customers)
        planted += e5
    if scenario.plant_defects and config.DEFECT_SWITCHES["D10"]:
        customers, transactions, d10 = defects.apply_d10(customers, transactions)
        planted += d10
    if scenario.edge_cases:
        customers, e3 = edge_cases.apply_e3(customers)
        planted += e3 + edge_cases.e1_entries(transactions) + edge_cases.e2_entries(transactions)
        planted += edge_cases.e4_entries(fx_rates)
    # D1-D8 and D12 add new rows after the edge-case entries are written, so a planted row can
    # never be listed as an edge case.
    if scenario.plant_defects:
        accounts, transactions, d_main = defects.apply_main_defects(
            customers, accounts, transactions, config.DEFECT_SWITCHES
        )
        planted += d_main

    # 3. The run-stopping defect of the small scenarios (D13, D11 or D9), if its switch is on.
    #    Each of these scenarios is otherwise clean.
    transaction_columns = None  # only D11 changes the column names
    stop = scenario.run_stop_defect
    if stop and config.DEFECT_SWITCHES[stop]:
        if stop == "D13":
            transactions, stop_entries = defects.apply_d13(transactions)
        elif stop == "D11":
            transactions, transaction_columns, stop_entries = defects.apply_d11(transactions)
        else:  # D9
            fx_rates, stop_entries = defects.apply_d9(accounts, fx_rates)
        planted += stop_entries

    # 4. Write the four source files, then the defect manifest listing everything planted.
    out_dir = config.DATA_DIR / scenario.name
    writers.write_source_files(
        out_dir, customers, accounts, transactions, fx_rates, transaction_columns
    )
    writers.write_manifest(out_dir, scenario.name, planted)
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
