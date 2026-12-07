# [Pipeline] An unreadable opening_balance crashes the whole run instead of stopping with a named error

**ID:** BUG-001
**Status:** Open (documented, not fixed)
**Reproducible:** Yes (same seed and scenario, with the one edit described below)

## Severity / Priority

**Assigned:** High. The run stops with a raw crash when it should either complete or stop with a named error, and the crash leaves the previous night's data in the warehouse. Risk map items R9 Source format drift (score 6) and R3 Balance errors (score 6). No test case covers it yet.

| Level | Meaning in this project |
|-------|-------------------------|
| Urgent | Money is wrong, lost or counted twice in the warehouse, or personal data appears unmasked |
| High | A wrong value reaches a report or balance without money being lost, or the run stops when it should complete (or completes when it should stop) |
| Medium | A row is rejected with the wrong reason, an error message is wrong or incomplete, or a check reports the wrong result |
| Low | A naming, formatting or cosmetic problem that changes no value |

## Description
If one account in `accounts.csv` has an `opening_balance` that cannot be read as a number (for example the text `abc`, or an empty value), the pipeline does not reject that account and does not stop with a named error. The whole run crashes with a Python traceback in the daily-balance step.

Why it matters to the bank: one bad value in one account stops the whole night's run with a message that a support person cannot read. The warehouse is not emptied, so the previous night's data stays in place, and nothing in the warehouse shows it is out of date. `pipeline/main.py` empties the tables only for the three named errors, so a crash like this bypasses that protection.

Confirmed: both `abc` and an empty value behave the same way, and nothing is written to the warehouse. Not confirmed: whether real exports could contain such a value; the generator never produces one.

## Steps to Reproduce
1. Generate the data: `python -m generator.main --scenario main`, seed 42, scenario main.
2. Set the fault switches: all off.
3. Copy the four source files of `data/main` to a new scenario folder (for example `data/zz_throwaway`), and in the copy of `accounts.csv` change the `opening_balance` of account A00001 to `abc` (or leave it empty).
4. Run the pipeline: `python -m pipeline.main --scenario zz_throwaway`
5. Check the exit code (1) and that no new warehouse file is written; an existing warehouse keeps the previous run's data.

No automated test covers this case yet.

## Actual Result
- Exit code 1 with an unhandled error (excerpt):

```
  File "...\pipeline\main.py", line 72, in _transform
    balances = calculate_daily_balances(validated.accounts, transactions, fx_rows, config)  # step 7
  File "...\pipeline\balances.py", line 100, in calculate_daily_balances
    opening = Decimal(account["opening_balance"]).quantize(AMOUNT_PLACES)
decimal.InvalidOperation: [<class 'decimal.ConversionSyntax'>]
```

- Account A00001 is not rejected; no row is written to `rejected_records`.
- Nothing is written to the warehouse. An existing warehouse stays unchanged, with the previous run's data.
- The schema, validation and threshold checks passed; the crash is in step 7, before reconciliation and the load.

## Expected Result
The data dictionary says `opening_balance` is required (present and not empty) and a Decimal with 2 decimal places, but it gives no behaviour and no reason code for a value that cannot be read, and no expected value ID in `docs/04-expected-results.md` covers it. No rule covers this. I propose that the run stops with a named error that says which file and account are wrong, and that all six tables are left empty, the same as for `schema_mismatch` (BR-01). Only three named errors stop a run today, so this would be a fourth, which I have not decided.

## Environment
- Pipeline version: commit `8ac0c58`
- Scenario and seed: copy of main, seed 42, one edited value
- Fault switches on: none
- Python 3.12.10; Polars 2.1.0, DuckDB 2.0.0
- OS: Windows

## Root Cause Analysis
Confirmed: `calculate_daily_balances` in `pipeline/balances.py` (line 100) converts `opening_balance` with `Decimal(...)` and nothing checks the value earlier. DL-048 records that the account checks do not cover `opening_balance`, because no reason code covers it.

## Recommended Fix
Options:
1. Stop the run with a new named error (for example `invalid_opening_balance`) raised before the balance step, using the existing stop handling that empties all six tables. A smaller change, but it adds a fourth stop reason to the spec, so the data dictionary, test plan, DECISIONS.md and the test counts need updating.
2. Reject the account with a new reason code. Larger, because the account's transactions would then be rejected as `unknown_account`, and the balance and reconciliation rules would need to follow.

Not fixed in this project: no dataset in the project contains this value, so no test or recorded result is affected; I have documented it here.

Regression tests: none yet. If fixed, one unit test for the named error and one run test checking exit code 1 and six empty tables.

---
This is a real bug, not a planted one: it is not in the manifest and no fault switch produces it.
