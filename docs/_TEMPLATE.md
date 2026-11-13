# [AREA] One-line summary of what goes wrong and where

**ID:** BUG-XXX
**Status:** Open / Fixed / Verified / Closed
**Reproducible:** Yes / No (same seed and scenario)

## Severity / Priority

**Assigned:** Urgent / High / Medium / Low. One or two sentences on why, naming the risk map item (R1–R14) and its score, and the test cases that show the failure.

| Level | Meaning in this project |
|-------|-------------------------|
| Urgent | Money is wrong, lost or counted twice in the warehouse, or personal data appears unmasked |
| High | A wrong value reaches a report or balance without money being lost, or the run stops when it should complete (or completes when it should stop) |
| Medium | A row is rejected with the wrong reason, an error message is wrong or incomplete, or a check reports the wrong result |
| Low | A naming, formatting or cosmetic problem that changes no value |

## Description
What goes wrong, in plain words, and why it matters to the bank. State what is confirmed and what is still a hypothesis.

## Steps to Reproduce
1. Generate the data: `<command>`, seed `<seed>`, scenario `<golden / main / threshold / schema / missing rate>`.
2. Set the fault switches: all off, or name the one that is on.
3. Run the pipeline: `<command>`.
4. Run the check that fails: the SQL query or test name, in full.

The same check runs automatically as test `<BK-XXX>`.

## Actual Result
- What the pipeline produced: the query result, the run result or the error message, copied exactly.
- The rows involved (IDs and the columns that matter).
- Which checks failed.

## Expected Result
What it should have produced, with its source: the expected value ID in `docs/04-expected-results.md` (EX-XX) or the business rule in `docs/03-data-dictionary.md` (BR-XX). This is the pass criteria of `<BK-XXX>`.

## Environment
- Pipeline version: commit `<hash>`
- Scenario and seed: `<scenario>`, seed `<seed>`
- Fault switches on: none / `<F-number>`
- Python `<version>`; key libraries: Polars `<version>`, DuckDB `<version>`
- OS: Windows / Linux (GitHub Actions)

## Root Cause Analysis
Where in the code or data the problem starts, and how I confirmed it. If the cause is not confirmed yet, say it is a hypothesis.

## Recommended Fix
The fix, or the options still being compared.

Regression tests: `<BK-XXX>` (and any new test added for this bug).

---
Before logging, check that this is a real bug and not a planted one: when a test catches a planted defect (D1–D13) or a pipeline fault (F1–F9), that is the test working, not a bug.
