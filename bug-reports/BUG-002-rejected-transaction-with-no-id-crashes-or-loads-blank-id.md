# [Pipeline] A transaction with a null or empty ID crashes the load or reaches the warehouse with a blank ID

**ID:** BUG-002
**Status:** Open (documented, not fixed)
**Reproducible:** Yes (same seed and scenario, with the one edit described below)

## Severity / Priority

**Assigned:** High. A null ID crashes the load with a raw database error, and an empty ID lets a record with a blank ID into the warehouse with no warning. Risk map items R1 Lost transactions (score 6) for the crash, and R8 Invalid values accepted (score 6) for the blank ID. No test case covers it yet.

| Level | Meaning in this project |
|-------|-------------------------|
| Urgent | Money is wrong, lost or counted twice in the warehouse, or personal data appears unmasked |
| High | A wrong value reaches a report or balance without money being lost, or the run stops when it should complete (or completes when it should stop) |
| Medium | A row is rejected with the wrong reason, an error message is wrong or incomplete, or a check reports the wrong result |
| Low | A naming, formatting or cosmetic problem that changes no value |

## Description
When a transaction has no usable `transaction_id`, the pipeline behaves differently depending on how the ID is missing:

| How the ID is missing | Result | Warehouse |
|---|---|---|
| The `transaction_id` field is missing from the file | Correct: clean stop, exit 1, `schema_mismatch: transactions.json: column "transaction_id" missing` | All six tables emptied |
| The ID is `null` | Crash, exit 1 | The load rolls back; previous data unchanged |
| The ID is an empty string `""` | Run completes, exit 0 | Loaded; `rejected_records` gets a row with a blank `record_id` (reason `invalid_amount` in the test) |

An otherwise good transaction with `""` as its ID is also accepted and loaded into `fact_transaction` with a blank ID, exit 0, no warning.

Why it matters to the bank: a transaction that cannot be identified cannot be traced or reversed, and nothing tells anyone it is in the warehouse. The null case also crashes and, like BUG-001, leaves the previous night's data in place.

Confirmed: all three behaviours above. Not confirmed: whether real exports could contain null or empty IDs; the generator never produces them.

## Steps to Reproduce
1. Generate the data: `python -m generator.main --scenario main`, seed 42, scenario main.
2. Set the fault switches: all off.
3. Copy the four source files of `data/main` to a new scenario folder (for example `data/zz_throwaway`). In the copy of `transactions.json`, make T0000001's amount negative (so it is rejected) and set its `transaction_id` to `null`, then separately to `""`. For the good-row case, leave the amount alone and set the ID to `""`. For the missing-field row of the table, remove the `transaction_id` field from that row.
4. Run the pipeline: `python -m pipeline.main --scenario zz_throwaway`
5. Check the exit code, then run `SELECT COUNT(*) FROM fact_transaction WHERE transaction_id = '';` and `SELECT record_id, reason FROM rejected_records WHERE record_id = '';`

No automated test covers this case yet.

## Actual Result
- ID `null`: exit code 1 with an unhandled database error (excerpt). The rejected row has no ID to store in `rejected_records`:

```
  File "...\pipeline\load.py", line 289, in _insert_rows
    connection.execute(
_duckdb.ConstraintException: Constraint Error: NOT NULL constraint failed: rejected_records.record_id
```

- ID `""` on a rejected row: exit 0, one `rejected_records` row with a blank `record_id`.
- ID `""` on a good row: exit 0, one `fact_transaction` row with a blank `transaction_id`.

## Expected Result
The data dictionary says `transaction_id` and `record_id` are required, but it gives no behaviour and no reason code for a row with no ID, and no expected value ID in `docs/04-expected-results.md` covers it. I propose that such a row is rejected with its own reason code and never reaches `fact_transaction`, and that the run completes, since a bad row is quarantined and only the three run errors stop a run. I have not decided the reason code or what `rejected_records` stores in place of the ID.

## Environment
- Pipeline version: commit `8ac0c58`
- Scenario and seed: copy of main, seed 42, one edited row
- Fault switches on: none
- Python 3.12.10; Polars 2.1.0, DuckDB 2.0.0
- OS: Windows

## Root Cause Analysis
Confirmed: `validate.py` has no check for a null or empty ID, so such a row travels through the pipeline until the database refuses it (null) or does not refuse it at all (empty string). The error text also confirms that `rejected_records.record_id` is declared NOT NULL in the warehouse, and that `load_warehouse` in `pipeline/load.py` (line 310, `_insert_rows` at line 289) writes the rejected row as it is.

## Recommended Fix
Add a validation check for a null or empty `transaction_id` with a new reason code (for example `missing_transaction_id`), and decide what `record_id` stores for such a row (for example a placeholder with the row's position in the file). This adds a reason code to the spec, so the data dictionary, the rejection tests and the test counts would need updating.

Not fixed in this project: no dataset in the project contains this case, so no test or recorded result is affected; I have documented it here.

Regression tests: none yet. The unit tests in `tests/unit/test_load.py` check the rollback and the NOT NULL rule at load level only.

---
This is a real bug, not a planted one: it is not in the manifest and no fault switch produces it.
