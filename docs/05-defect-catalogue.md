# Kestrel Bank ETL: Defect Catalogue

Every problem I plant on purpose to test the pipeline and its tests: what it is, where it lives, what the pipeline should do with it, and which test cases check it. The test cases are in `testcases/Kestrel_Bank_ETL_Test Cases.xlsx` (BK-001 and on); the business rules are in `03-data-dictionary.md` (BR-01 and on).

There are three kinds:

| Kind | IDs | What it is | Counts towards the detection rate? |
|------|-----|------------|:----------------------------------:|
| Data defects | D1–D13 | Bad source data, planted by the generator | Yes |
| Edge cases | E1–E5 | Valid data that is easy to get wrong | No: nothing is wrong with it |
| Pipeline faults | F1–F9 | A pipeline step broken on purpose by a switch in the configuration | Yes |

**Detection rate** = planted defects and faults caught ÷ planted (22 in total: D1–D13 and F1–F9). A data defect counts as caught when its test cases pass; a pipeline fault counts as caught when at least one test fails while the fault is switched on.

**Where each item is planted:** the generator writes a defect manifest alongside the source files, listing exactly which rows hold each data defect and edge case. Tests look up planted rows from the manifest, so the catalogue says *what* is planted and the manifest says *where*.

## 1. Data defects (D1–D13)

Most data defects sit in the main dataset, mixed in with the good rows. The pipeline must quarantine each bad row in `rejected_records` with the right reason and load the rest. Three defects (D9, D11, D13) stop the whole run instead, so each runs as its own scenario: in the main dataset they would stop the run at the start, and no other test would have data to check.

The main dataset keeps each source file at or below 5% rejected, so the planted defects never trip the rejection threshold (BR-21) by accident.

| ID | What gets planted | Scenario | Expected pipeline behaviour | Rule | Risk | Test cases |
|----|-------------------|----------|-----------------------------|------|------|------------|
| D1 | The same transaction ID sent twice in `transactions.json` | Main | The first copy loads; the second is rejected with reason `duplicate_transaction_id` | BR-03 | R2 | BK-023, BK-024, BK-068 |
| D2 | A transaction for an account ID that does not exist | Main | Rejected: `unknown_account` | BR-06 | R10 | BK-009, BK-011 |
| D3 | An account whose customer ID is not in `customers.csv` | Main | The account is rejected: `unknown_customer`. Each of its transactions is rejected: `unknown_account`. Planted on accounts with few transactions, to stay within the 5% limit | BR-07 | R10 | BK-010, BK-012, BK-047 |
| D4 | A transaction dated after its account was closed | Main | Rejected: `account_closed` | BR-08 | R11 | BK-013, BK-015 |
| D5 | A transaction dated before its account was opened | Main | Rejected: `account_not_open` | BR-08 | R11 | BK-014, BK-015 |
| D6 | Negative and zero amounts | Main | Rejected: `invalid_amount` | BR-02 | R8 | BK-004, BK-005 |
| D7 | Invalid currency codes: `KSH` and `US$` instead of `KES` and `USD` | Main | Rejected: `unknown_currency` | BR-04 | R8 | BK-006, BK-007 |
| D8 | An unknown transaction type: `refund` | Main | Rejected: `unknown_transaction_type` | BR-05 | R8 | BK-008 |
| D9 | One currency's exchange rate missing on a weekday | Missing rate | The run stops before anything is loaded: `missing_fx_rate`, naming the currency and date | BR-12 | R4 | BK-039 |
| D10 | Amounts as text with thousands separators (`"1,250.00"`), and dates of birth in mixed formats (`YYYY-MM-DD` and `DD/MM/YYYY`) | Main (also in the golden dataset) | Cleaned and loaded correctly; nothing rejected | BR-01, BR-11 | R9 | BK-020, BK-021 |
| D11 | A renamed column in `transactions.json`: `txn_amount` instead of `amount` | Schema | The run stops before anything is loaded: `schema_mismatch`, naming the file and both columns | BR-01 | R9 | BK-001, BK-002 |
| D12 | A transfer debit with no matching credit on the receiving account | Main | Loaded, and flagged in `recon_report` (`transfer_pairs` fails) | BR-16 | R14 | BK-066 |
| D13 | A transaction file where more than 5% of rows are bad: for example, 36 of 450 transactions (8%) with the currency code `US$` | Threshold | The run stops before anything is loaded: `rejection_threshold_exceeded`, naming the file, the percentage and the threshold | BR-21 | R1, R9 | BK-071 to BK-076 |

Three rules have no planted defect and are tested by unit tests only: `currency_mismatch` (BK-016), `invalid_direction` (BK-017) and `invalid_account_status` (BK-018). See `DECISIONS.md`, DL-020.

## 2. Edge cases (E1–E5)

Valid data that is easy to get wrong. Nothing here should be rejected; the tests check that the pipeline handles each case correctly. Edge cases are in the main dataset, and every one also appears in the hand-written golden dataset (`04-expected-results.md`), where its exact expected values are worked out.

| ID | What gets generated | Expected pipeline behaviour | Rule | Risk | Test cases |
|----|---------------------|-----------------------------|------|------|------------|
| E1 | Transactions posted between 21:00 and 23:59 UTC, including exactly 21:00:00, plus some at 20:59:59 that must stay on the same day | Booked on the next business date in EAT (UTC+3); 20:59:59 stays on the same day | BR-10 | R7 | BK-026 to BK-031 |
| E2 | Reversed transactions. Some have one correction, posted on a later day: a replacement on the same account, in the same direction and currency, with the right amount. Some have no correction (posted entirely in error). Never an offset-style correction | Reversed transactions are loaded with status `reversed` but left out of balances; each correction counts on its own business date; no reversed transaction has more than one correction | BR-15 | R5 | BK-053 to BK-057 |
| E3 | Customers who move during the period, each to a different city (street addresses are not loaded into the warehouse) | The old and new versions are both kept, with valid-from and valid-to dates; exactly one current row per customer | BR-18 | R12 | BK-031, BK-049 to BK-052 |
| E4 | No exchange rates published on Saturdays and Sundays | Weekend transactions and balances use Friday's rate; KES records Friday's date as its rate date too | BR-12 | R4 | BK-033, BK-035, BK-037, BK-038 |
| E5 | Raw national IDs, phone numbers (in both `07XXXXXXXX` and `+2547XXXXXXXX` formats) and emails in every customer row | All masked in every warehouse table, including the raw rows stored in `rejected_records`; date of birth and street address never loaded | BR-17 | R6 | BK-043 to BK-048 |

## 3. Pipeline faults (F1–F9)

Each fault is a switch in the pipeline configuration that breaks one step on purpose. All are off by default and are switched on one at a time, on the main dataset. With a fault on, at least one test must fail. If every test still passes, the suite has a gap, and I record it. This is close to what testers call mutation testing.

| ID | Fault switched on | Risk | Fault test case | Tests expected to fail |
|----|-------------------|------|-----------------|------------------------|
| F1 | Skip the deduplication step | R2 | BK-077 | BK-023 (duplicate loaded once), BK-024 (second copy rejected) |
| F2 | Use the previous day's exchange rate | R4 | BK-078 | BK-038 (rate equals the treasury rate for its rate date) |
| F3 | Divide by the exchange rate instead of multiplying | R4 | BK-079 | BK-032, BK-033, BK-036 (golden conversions), BK-038 |
| F4 | Use the UTC date instead of the EAT business date | R7 | BK-080 | BK-026, BK-027, BK-029, BK-030 (business date) |
| F5 | Count reversed transactions in balances | R5 | BK-081 | BK-053 (reversed transaction left out), BK-058 (golden balances), BK-061 (daily totals), BK-041 (golden closing balance) |
| F6 | Skip the masking step | R6 | BK-082 | BK-043 to BK-047 (masking) |
| F7 | Store amounts as floating-point numbers | R13 | BK-083 | BK-040 (4,682.87, not 4,682.86), BK-042 (decimal storage) |
| F8 | Silently drop bad rows instead of writing them to `rejected_records` | R1 | BK-084 | BK-067 (rows in = loaded + rejected), BK-068 (totals reconcile) |
| F9 | Overwrite a customer's address instead of keeping history | R12 | BK-085 | BK-049 (old version kept), BK-050, BK-051 (history checks) |

The fault test cases (BK-077 to BK-085) pass when at least one of the listed tests fails with the fault switched on, and the whole suite passes again with it switched off.
