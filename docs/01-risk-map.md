# Kestrel Bank ETL: Risk Map

**System under test:** the nightly ETL pipeline of Kestrel Bank, a fictional retail bank. The pipeline reads four source files (customers, accounts, transactions and exchange rates), validates and transforms them, and loads them into a DuckDB warehouse. All data is synthetic, produced by a seeded Python generator (Faker, fixed random seed).
**Scope:** the data the pipeline produces. I test it through the warehouse tables (`dim_customer`, `dim_account`, `fact_transaction`, `daily_balance`, `rejected_records`, `recon_report`), through the pipeline's run result (completed or stopped, with its error message), and through unit tests on each transformation rule.

## 1. What I checked before writing this

Findings from the pipeline design, the data model and the banking rules in `00-domain-primer.md` (not assumptions):

- The bank reports in Kenyan shillings (KES). Accounts can also be held in US dollars (USD), euros (EUR) and British pounds (GBP), so every non-KES transaction goes through an exchange-rate lookup.
- The core banking system records posting times in UTC, but the bank's business day runs on East Africa Time (EAT, UTC+3). Any transaction posted between 21:00 and 23:59 UTC belongs to the next business day.
- Treasury publishes no exchange rates on weekends. Weekend transactions use the most recent earlier rate (Friday's). A missing weekday rate is treated as a treasury failure and stops the run.
- Invalid rows are quarantined in `rejected_records` with a reason, and the rest of the file loads. The whole run stops on a renamed column in a source file, on a missing weekday exchange rate, or when more than 5% of the rows in any one source file are rejected.
- A reversed transaction stays in the data with status `reversed` and does not count towards balances. It has at most one correction: a replacement posting with the right amount, on the same account, in the same direction and currency. The correction counts on its own business date, so the money is adjusted exactly once. A reversed transaction with no correction was posted entirely in error.
- An address change arrives as a new customer row with a later `updated_at`. The warehouse keeps every version, with valid-from and valid-to dates. Street addresses are not loaded into the warehouse, so a move shows up as a change of city.
- `rejected_records` stores a copy of each rejected source row. A rejected customer row would carry a raw national ID, phone number and email, so those must be masked there too.
- The source files do not include the core banking system's own balances, so balances are checked with the balance equation and against hand-calculated values, not against the core system.
- The transaction feed is JSON. JSON has no decimal type, so amounts arrive as numbers that a reader can turn into floating-point values. (verify)
- The customer file mixes date formats, and some amounts arrive as text with thousands separators (`"1,250.00"`). A plain type cast may turn these into empty values instead of raising an error, so bad values could slip through silently. (verify)
- Posting times arrive as text with no time zone attached. If they are read as local time rather than UTC, every business date shifts. (verify)

Anything below marked **(verify)** is a hypothesis to confirm when I run the tests.

## 2. How risk is scored

Risk = **Impact** (what the bank loses if this goes wrong) × **Likelihood** (how fragile or complex the area is). Each is scored 1 to 3, so scores run from 1 to 9.

- **Impact 3:** money is wrong, lost or double-counted; a customer's balance is wrong; or personal data is exposed.
- **Impact 2:** a report or record is wrong but no money is affected, or a problem stops the run so the data arrives late.
- **Impact 1:** a cosmetic or naming problem.
- **Likelihood 3:** messy source data or a fragile rule makes it likely in ordinary nightly runs.
- **Likelihood 2:** it happens in specific cases (a time of day, a currency, an account state).
- **Likelihood 1:** it needs unusual conditions.

## 3. Risk map

| # | Area | What could go wrong | Impact | Likelihood | Score | Approach |
|---|------|---------------------|:------:|:----------:|:-----:|----------|
| R1 | **Lost transactions** | Transactions disappear between source and warehouse: neither loaded nor written to `rejected_records` | 3 | 2 | **6** | Automate: count reconciliation (source = loaded + rejected). Planted: D13, F8 |
| R2 | **Duplicate transactions** | The same transaction ID is loaded twice, so money is counted twice | 3 | 2 | **6** | Automate: uniqueness check on transaction ID; totals reconciliation. Planted: D1, F1 |
| R3 | **Balance errors** | A closing balance does not equal opening balance + credits − debits, or one day's closing balance does not equal the next day's opening balance | 3 | 2 | **6** | Automate: balance equation on every account and day, against hand-calculated values in `04-expected-results.md` |
| R4 | **Currency conversion** | The wrong day's rate is used, the rate is applied upside down (divided instead of multiplied), or a missing rate goes unnoticed | 3 | 2 | **6** | Automate: recalculate KES amounts from the rate table; check every transaction found a rate. Planted: D9, E4, F2, F3 |
| R5 | **Reversals** | Reversed transactions still count towards balances, a reversed transaction has more than one correction, or a correction points at a transaction that is not reversed | 3 | 2 | **6** | Automate: balance check excluding reversed transactions; correction checks (at most one per reversed transaction, each pointing at a reversed one). Planted: E2, F5 |
| R6 | **Personal data exposure** | National IDs, phone numbers or emails reach the warehouse unmasked, including the copies of rejected rows in `rejected_records` | 3 | 2 | **6** | Automate: pattern checks that no raw national ID, phone or email format appears in any warehouse table, including `rejected_records`. Planted: E5, F6 |
| R7 | **Business date** | A transaction is booked on the wrong business date because UTC is used instead of EAT around midnight | 2 | 3 | **6** | Automate: edge-case tests on transactions posted 21:00–23:59 UTC (verify). Planted: E1, F4 |
| R8 | **Invalid values accepted** | Negative or zero amounts, unknown currency codes or unknown transaction types are loaded instead of rejected | 2 | 3 | **6** | Automate: validity checks against allowed values; `rejected_records` has the right reason. Planted: D6, D7, D8 |
| R9 | **Source format drift** | A renamed column, amounts as text, or mixed date formats break parsing or load wrong values | 2 | 3 | **6** | Automate: schema checks before processing; parsing tests (verify). Planted: D10, D11, D13 |
| R10 | **Orphan records** | A transaction references an account that does not exist, or an account references a customer that does not exist | 2 | 2 | **4** | Automate: referential integrity checks between tables. Planted: D2, D3 |
| R11 | **Account lifecycle** | A transaction is accepted on a closed account, or dated before the account opened | 2 | 2 | **4** | Automate: date checks against account open and close dates. Planted: D4, D5 |
| R12 | **Customer history** | An address change overwrites the old value, or a customer has two "current" rows or overlapping valid dates | 2 | 2 | **4** | Automate: exactly one current row per customer; valid-from and valid-to dates do not overlap. Planted: E3, F9 |
| R13 | **Rounding errors** | Money is stored as floating-point numbers, so totals drift by fractions of a cent (verify) | 2 | 2 | **4** | Automate: column type check (decimal); totals match to the cent. Planted: F7 |
| R14 | **Unmatched transfers** | One side of an internal transfer is missing: a debit on the sender's account with no matching credit on the receiver's | 2 | 1 | **2** | Automate: transfer pairing check; break shown in `recon_report`. Planted: D12 |

"Planted" lists the defects (D), edge cases (E) and pipeline faults (F) listed in `05-defect-catalogue.md` that exercise each risk.

## 4. Top risks that drive the plan

1. **Money correctness: lost or duplicate transactions, balance errors, currency conversion and reversals (R1–R5, score 6, impact 3).** These are the errors finance would find during reconciliation, or worse, that customers would see in their balances. Most of the hand-calculated expected results go here.
2. **Personal data exposure (R6, score 6, impact 3).** One unmasked national ID in the warehouse is a data protection breach, whatever the rest of the data looks like.
3. **Input handling: business date, invalid values and source format drift (R7–R9, score 6, likelihood 3).** These are the most likely failures, because the source data is deliberately messy. They decide whether the pipeline holds up on real-shaped input.

## 5. Out of scope

- Connecting to a real core banking system, CRM or treasury feed. The pipeline reads files produced by the generator.
- Whether the exchange rates are realistic. Rates are synthetic; I test that the pipeline applies them correctly.
- Calculating interest and fees. They arrive as ready-made transactions in the feed; I test that they are loaded and counted correctly.
- Performance and load testing at scale. I record how long each run takes, but do not test at production volumes.
- Access control and security of the warehouse file.
- Dashboards and reports built on top of the warehouse.
- Scheduling and orchestration (when and how the nightly run is triggered).
- Whether the bank's rules match any real regulator's requirements.

I separate real defects from design choices. For example, the pipeline loads one night's files in a single batch and does not process transactions in real time. That is a choice of the design, so I note it in the write-up rather than log it as a bug.
