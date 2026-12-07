# Test Summary Report: Kestrel Bank ETL (banking data pipeline)

Companion to `02-test-plan.md`. This report closes the test cycle: what I ran, what passed, what I found, and what I did not cover. Terms such as D, E and F IDs and risk items R1 to R14 are explained in `05-defect-catalogue.md` and `01-risk-map.md`.

## 1. Summary
- I ran all 89 test cases in the workbook, and all 89 passed: 85 automated and 4 manual.
- The automated suite has 525 tests. 516 run on every push in GitHub Actions and the run is green; the 9 fault-switch tests run on demand.
- The suite caught 22 of the 22 problems I planted on purpose: 13 bad-data defects and 9 pipeline faults.
- I found 2 real bugs in my own pipeline by deliberately breaking its input. Both are logged and neither is fixed (section 6).
- I list what the tests do not cover in sections 7 and 8, so the 22 of 22 is not read as "no bugs".

## 2. What was tested
- The system under test is a nightly ETL pipeline for the fictional Kestrel Bank. It reads four source files (`customers.csv`, `accounts.csv`, `transactions.json`, `fx_rates.csv`), validates and converts them to Kenyan shillings (KES), masks personal data, calculates daily balances and loads six tables into a DuckDB warehouse.
- All data is synthetic, generated with a fixed seed (42), so every run produces identical files.
- Datasets: the golden dataset (small, expected results calculated by hand), the main dataset, and three scenario datasets for the cases where the run must stop (a missing exchange rate, a renamed column, more than 5% bad rows).
- Main dataset in numbers: 500 customers (531 customer rows, because customers who moved have one extra row for each address), 753 accounts (750 loaded, 3 rejected) and 40,427 transaction rows (40,316 loaded, 111 rejected). The 114 rejected rows split by reason: `unknown_account` 22, `invalid_amount` 20, `unknown_currency` 20, `duplicate_transaction_id` 15, `account_closed` 12, `account_not_open` 12, `unknown_transaction_type` 10, `unknown_customer` 3.
- Environment: Windows and GitHub Actions (Linux), Python 3.12, Polars, DuckDB, pytest.

## 3. Results

### Test cases
All 89 cases are executed and all are Pass.

| By level | Cases |
|---|---|
| Data quality | 35 |
| Integration | 28 |
| Scenario (the run must stop) | 15 |
| Unit | 7 |
| Manual | 4 |

| By priority | Cases |
|---|---|
| P1 | 57 |
| P2 | 27 |
| P3 | 5 |

| By section | Cases |
|---|---|
| Validation and quarantine | 19 |
| Fault switches | 9 |
| Currency conversion | 8 |
| Daily balances | 7 |
| Business date | 6 |
| Personal data masking | 6 |
| Rejection threshold | 6 |
| Reversals and corrections | 5 |
| Customer history | 4 |
| Reconciliation | 4 |
| Manual checks | 4 |
| Schema checks | 3 |
| Deduplication | 3 |
| Rounding and storage | 3 |
| Transfers | 2 |

| By risk | Cases |
|---|---|
| R1 Lost transactions | 14 |
| R4 Currency conversion | 10 |
| R8 Invalid values accepted | 8 |
| R6 Personal data exposure | 7 |
| R7 Business date | 7 |
| R3 Balance errors | 6 |
| R5 Reversals | 6 |
| R9 Source format drift | 6 |
| R11 Account lifecycle | 6 |
| R12 Customer history | 5 |
| R2 Duplicate transactions | 4 |
| R10 Orphan records | 4 |
| R13 Rounding errors | 4 |
| R14 Unmatched transfers | 2 |

Every risk item has at least two cases. Every case in every table above passed.

### Automated tests
The 525 tests are 447 unit tests, 28 golden dataset tests, 35 data quality tests on the main dataset, 6 run-stop tests and 9 fault-switch tests. The unit tests include setup tests (for example, the checks on the tools I wrote), which are not tied to a workbook case. A workbook case is tied to exactly one test, so that one passing test cannot be mistaken for another case passing.

### Manual cases
- BK-086 (the source files look like real bank exports): Pass, with two realism notes (section 7).
- BK-087 (the manifest lists D1 to D12 and E1 to E5, and each listed row exists in the source): Pass. I checked all 3,122 manifest entries for the main dataset with a temporary script that reads the source files directly, found no row with one of these problems that the manifest misses.
- BK-088 (two runs with the same seed give identical files): Pass.
- BK-089 (10 random warehouse rows compared with their source rows by eye): Pass. I used a repeatable sample (seed 42). The only differences were the documented transformations, and two source amounts that were text with a comma (planted defect D10) loaded as the same number. All 10 rows were posted before 21:00 UTC, so the business-date shift was not exercised by this sample; unit tests and E1 cover it.

### Reconciliation on the main dataset
`recon_report` has 8 checks. The `transfer_pairs` check fails on purpose: 5,309 transfer debits against 5,299 credits, a difference of 10, caused by planted defect D12 (BK-066). The CI job summary labels it "expected" only when the difference is exactly 10, so a different number would show as a real failure.

## 4. Detection rate: 22 of 22

### What I measured
I planted 22 problems and checked whether the tests notice them.
- **13 bad-data defects (D1 to D13)** measure **coverage**: for each one, a test aimed at it must pass on the pipeline, which shows the pipeline handles that kind of bad data.
- **9 pipeline faults (F1 to F9)** measure **sensitivity**: I switch a fault on in the pipeline (with the `KESTREL_FAULT` setting), and at least one test must fail. This is like a mutation score: if a deliberately broken pipeline still passes every test, the tests are blind to that kind of break. For each fault there is also a checker test that runs the suite with that fault on and passes only if the expected tests fail.

The rate is worked out from the test results, not from the defect manifest. The script `scripts/detection_rate.py` can read an existing results folder, so CI does not run the suite twice.

### Fault results
| Fault | What it breaks | Risk | Tests that fail with the fault on |
|---|---|---|---|
| F1 | Skips the deduplication step | R2 | 2 |
| F2 | Uses the previous day's exchange rate | R4 | 5 |
| F3 | Divides by the rate instead of multiplying | R4 | 5 |
| F4 | Uses the UTC date, not the Nairobi (EAT) business date | R7 | 8 |
| F5 | Counts reversed transactions in balances | R5 | 5 |
| F6 | Skips masking | R6 | 5 |
| F7 | Stores amounts as floating-point numbers | R13 | 4 |
| F8 | Silently drops bad rows instead of writing them to `rejected_records` | R1 | 15 |
| F9 | Overwrites a customer's address instead of keeping history | R12 | 7 |

### What 22 of 22 means, and what it does not
- It shows the suite is not blind to these 22 risks.
- It does not show the pipeline has no other bugs. I only measured the 22 problems I planted, and I found 2 real bugs outside them (section 6).
- A fault can be caught by tests written for another risk; the checker test for each fault confirms the failure comes from that fault.

## 5. CI and automation
- **ETL tests** (every push to any branch): lint, then unit and golden tests, then data quality, run-stop tests and a build job that runs the generator and pipeline and writes a warehouse summary. If lint, unit or golden tests fail, the later jobs are skipped. The gate is the test results, not the `passed` column of `recon_report`.
- **ETL fault checks** (started on demand): the full suite including the nine fault runs, then the detection rate in the job summary. It ran in about 2 minutes 35 seconds on GitHub and gave 22 of 22. A nightly schedule is written but commented out.
- **Proof that the gate works:** on a branch that I did not merge, I switched fault F2 on in the pipeline settings. The push run turned red at the golden job and the later jobs were skipped. I kept the run link and a screenshot for the case study.
- Each test job uploads a self-contained HTML report as an artifact (kept 14 days), also when tests fail.

## 6. Bugs found
Both were found by deliberately breaking the pipeline's input on a throwaway copy of the source files. Neither is a planted defect, neither is in the defect manifest, and no test covered them. I reproduced both by hand.

| ID | Summary | Severity | Status |
|---|---|---|---|
| BUG-001 | An unreadable `opening_balance` crashes the whole run, and the previous night's data stays in the warehouse | High | Open, documented, not fixed |
| BUG-002 | A transaction with a null ID crashes the load; one with an empty ID is loaded with a blank ID and no warning | High | Open, documented, not fixed |

Why not fixed: no dataset in the project contains either case, so no test or recorded result is affected. A fix needs a decision first, because the data dictionary has no rule for these cases: a new run error for BUG-001, and a new reason code for BUG-002. Each fix would also change the spec, the test counts and the workbook. The reports in `bug-reports/` describe the options.

## 7. Known limitations of the test data
These are properties of the data I generated, not of the pipeline. I left them as they are on purpose, because changing the generator changes the seeded data and the recorded counts.
- **Accounts opened by minors.** 22 accounts (17 customers) were opened before the customer turned 18, the youngest at 14. The generator builds customers and accounts independently, and the pipeline has no age rule, so no test is affected. At a real bank I would raise this with the business, because it could be a compliance issue (BK-086).
- **Rejected customers with active accounts.** 22 of the 25 customers whose KYC status is rejected hold 30 active accounts. The same reasoning applies: there is no pipeline rule for it (BK-086).
- **Repeated transaction amounts.** The generator draws each amount from 1,001 possible values per transaction type and currency, so amounts repeat more than in real bank data. For example, 37,160.67 KES appears on nine separate transfers. None of these is a planted defect.
- **Amounts that do not fit their reference.** The generator picks amounts by type and currency, not by reference, so a "Rent" payment can be 3.68 EUR.

## 8. Known test gaps
These are places where a problem would not be noticed by the tests. Nothing is shown to be broken.
- **BK-042 does not cover the money columns of `recon_report`.** It finds the columns to check by name (`amount`, `balance`, `credits`, `debits`, `fx_rate`), and the `recon_report` value columns do not match. If those were floats, BK-042 would still pass. Other tests catch fault F7. With more time I would extend the check to every decimal column.
- **No dedicated NULL-propagation test.** In SQL, a missing value spreads through a calculation without an error, so a total can be wrong with no failed test. A missing exchange rate stops the run (D9), and keys that point at nothing are rejected (D2, D3), but no test feeds an empty `amount` or currency through every step. BUG-001 and BUG-002 are examples of what this kind of test can find. With more time I would add it.
- **Out of scope on purpose:** connecting to a real banking system, performance at production volume, and warehouse access control. These are different kinds of testing that need infrastructure the project does not have.

## 9. Lessons learned
- Design the test data and the test cases together. My test for rejected customer rows had no rows to check, because none of my planted defects created one, and I only found out when I tried to automate it.
- Run the fault switches as soon as the first few tests exist, so wrong links between tests and faults show up early.
- Cross-check defect IDs in the test cases against the catalogue.
- The two real bugs came from breaking the input in ways my own plan did not list, so I would add this kind of exploratory step earlier.
- When something looked planted (a repeated amount), I checked the data before calling it a defect. It turned out to be a property of the generator.

## 10. Exit criteria
| Criterion (from the test plan) | Result |
|---|---|
| All planned test cases are executed | Met: 89 of 89 executed, 89 Pass |
| Every real bug is logged with evidence, and each is fixed or explained | Met: BUG-001 and BUG-002 logged with error text, both documented and explained |
| The CI quality gate passes, or the remaining gap is documented | Met: the push run is green; the gaps are in section 8 |
| The test summary report is written with real numbers | Met: this report |

Sign-off: self-review against the criteria above (independent project, no separate QA lead).
