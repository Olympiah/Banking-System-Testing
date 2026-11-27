# Kestrel Bank ETL: Data Dictionary

Every column in the four source files and the six warehouse tables: its type, whether it is required, its allowed values and the rules it must follow. Test cases cite the business rules in section 3 by their ID (BR-01 and on). Banking background is in `00-domain-primer.md`.

**Conventions**
- Money is stored as an exact decimal with 2 decimal places, never as a floating-point number. Exchange rates have 4 decimal places.
- All IDs are text, with a fixed prefix and zero padding: `C00001` (customer), `A00001` (account), `T0000001` (transaction).
- "Required" means the value must be present and not empty.
- Source files are produced by the data generator. Their messy formats (mixed date formats, amounts as text) are deliberate.
- The 90-day period runs from 1 January 2026 to 31 March 2026 (90 days), both days included.

## 1. Source files

### customers.csv
One row is one version of a customer, exported from the CRM. An address change arrives as a new row for the same `customer_id` with a later `updated_at`.

| Column | Type | Required | Allowed values / format | Notes |
|--------|------|:--------:|-------------------------|-------|
| customer_id | Text | Yes | `C` + 5 digits | Not unique in this file: one row per version. When the generator creates an address change (E3), the new version moves the customer to a different city, because street addresses are not loaded into the warehouse |
| first_name | Text | Yes | Any | |
| last_name | Text | Yes | Any | |
| date_of_birth | Date | Yes | Mixed formats: `YYYY-MM-DD` or `DD/MM/YYYY` (D10) | Personal data. Not loaded into the warehouse |
| national_id | Text | Yes | 8 digits | Personal data. Masked in the warehouse |
| phone | Text | Yes | Kenyan mobile number, as `07XXXXXXXX` or `+2547XXXXXXXX` | Personal data. Masked in the warehouse |
| email | Text | Yes | A valid email address | Personal data. Masked in the warehouse |
| address | Text | Yes | Street address | Personal data. Not loaded into the warehouse |
| city | Text | Yes | Kenyan town or city name | |
| kyc_status | Text | Yes | `verified`, `pending`, `rejected` | |
| updated_at | Timestamp | Yes | `YYYY-MM-DDTHH:MM:SS`, UTC, no time zone marker | When this version was created |

### accounts.csv
One row is one account, exported from the core banking system.

| Column | Type | Required | Allowed values / format | Notes |
|--------|------|:--------:|-------------------------|-------|
| account_id | Text | Yes | `A` + 5 digits, unique in the file | |
| customer_id | Text | Yes | Must exist in `customers.csv` (BR-07) | |
| account_type | Text | Yes | `current`, `savings` | |
| currency | Text | Yes | `KES`, `USD`, `EUR`, `GBP` | One currency per account |
| opened_date | Date | Yes | `YYYY-MM-DD` | |
| closed_date | Date | No | `YYYY-MM-DD`, or empty if the account is open | Must be on or after `opened_date` |
| status | Text | Yes | `active`, `dormant`, `closed` | `closed` if and only if `closed_date` is present (BR-09) |
| opening_balance | Decimal (2 dp) | Yes | Any value with 2 decimal places, in the account's currency | The balance at the start of the 90-day period. `0.00` for accounts opened during the period |

### transactions.json
One record is one transaction, exported from the core banking feed as a JSON array.

| Column | Type | Required | Allowed values / format | Notes |
|--------|------|:--------:|-------------------------|-------|
| transaction_id | Text | Yes | `T` + 7 digits, unique (BR-03) | A repeated ID is a duplicate (D1) |
| account_id | Text | Yes | Must exist in `accounts.csv` (BR-06) | |
| txn_type | Text | Yes | `deposit`, `withdrawal`, `transfer`, `fee`, `interest`, `correction` | |
| direction | Text | Yes | `credit`, `debit` | Must match the transaction type (BR-05) |
| amount | Decimal (2 dp) | Yes | Greater than 0, in the transaction's currency | Some amounts arrive as text with thousands separators, e.g. `"1,250.00"` (D10) |
| currency | Text | Yes | `KES`, `USD`, `EUR`, `GBP` | Must equal the account's currency (BR-04) |
| posted_at | Timestamp | Yes | `YYYY-MM-DDTHH:MM:SS`, UTC, no time zone marker | |
| status | Text | Yes | `posted`, `reversed` | |
| reverses_transaction_id | Text | No | ID of the reversed transaction this one replaces | Present only on `correction` transactions, and must point at a transaction with status `reversed` (BR-15) |
| counterparty_account_id | Text | No | The other Kestrel account in a transfer | Present only on `transfer` transactions (BR-16) |
| reference | Text | No | Free text | |

### fx_rates.csv
One row is one currency's exchange rate on one day, published by the treasury team.

| Column | Type | Required | Allowed values / format | Notes |
|--------|------|:--------:|-------------------------|-------|
| rate_date | Date | Yes | `YYYY-MM-DD`, Monday to Friday only | No rates on weekends (E4) |
| currency | Text | Yes | `USD`, `EUR`, `GBP` | KES has no row: its rate is always 1.0000 |
| rate_to_kes | Decimal (4 dp) | Yes | Greater than 0 | How many KES one unit of the currency buys, e.g. `129.5000` for USD |

## 2. Warehouse tables

### dim_customer
One row is one version of a customer, with personal data masked. Street address and date of birth are not loaded: the warehouse only holds what analysts need.

| Column | Type | Required | Rule |
|--------|------|:--------:|------|
| customer_key | Integer | Yes | Unique per row (one per version) |
| customer_id | Text | Yes | From the source |
| full_name | Text | Yes | `first_name` + space + `last_name` |
| national_id_masked | Text | Yes | All digits except the last 3 replaced by `*`, e.g. `*****123` (BR-17) |
| phone_masked | Text | Yes | Number put into the `07XXXXXXXX` format first, then all digits except the last 3 replaced by `*`, e.g. `*******123` (BR-17) |
| email_masked | Text | Yes | The part before `@` replaced by `*****` (always 5), e.g. `*****@example.com` (BR-17) |
| city | Text | Yes | From the source |
| kyc_status | Text | Yes | From the source |
| valid_from | Date | Yes | The EAT date of the version's `updated_at` (BR-18) |
| valid_to | Date | Yes | The day before the next version's `valid_from`, or `9999-12-31` for the current version (BR-18) |
| is_current | Boolean | Yes | True for exactly one row per customer (BR-18) |

### dim_account
One row is one account.

| Column | Type | Required | Rule |
|--------|------|:--------:|------|
| account_id | Text | Yes | Unique |
| customer_id | Text | Yes | Exists in `dim_customer` (BR-07) |
| account_type | Text | Yes | From the source |
| currency | Text | Yes | From the source |
| opened_date | Date | Yes | From the source |
| closed_date | Date | No | From the source |
| status | Text | Yes | From the source |

### fact_transaction
One row is one loaded transaction.

| Column | Type | Required | Rule |
|--------|------|:--------:|------|
| transaction_id | Text | Yes | Unique (BR-03) |
| account_id | Text | Yes | Exists in `dim_account` (BR-06) |
| posted_at_utc | Timestamp | Yes | From the source, read as UTC |
| business_date | Date | Yes | The date of `posted_at_utc` in EAT, UTC+3 (BR-10) |
| txn_type | Text | Yes | From the source |
| direction | Text | Yes | From the source |
| amount | Decimal (18, 2) | Yes | From the source, cleaned of thousands separators |
| currency | Text | Yes | From the source |
| fx_rate | Decimal (12, 4) | Yes | The rate used for the conversion; 1.0000 for KES (BR-11, BR-12) |
| fx_rate_date | Date | Yes | The date of the rate used: the business date, or the most recent earlier weekday for weekends. KES rows follow the same rule, even though their rate is always 1.0000 (BR-12) |
| amount_kes | Decimal (18, 2) | Yes | `amount` × `fx_rate`, rounded to 2 decimal places (BR-11, BR-14) |
| status | Text | Yes | From the source |
| reverses_transaction_id | Text | No | From the source |
| counterparty_account_id | Text | No | From the source |

### daily_balance
One row is one account on one day. Every account has a row for every day it is open within the 90-day period, including days with no transactions.

| Column | Type | Required | Rule |
|--------|------|:--------:|------|
| account_id | Text | Yes | Exists in `dim_account` |
| balance_date | Date | Yes | Unique together with `account_id` |
| opening_balance | Decimal (18, 2) | Yes | The previous day's `closing_balance`; on the first day, the account's `opening_balance` from the source (BR-13) |
| total_credits | Decimal (18, 2) | Yes | Sum of credits on that business date, excluding reversed transactions (BR-15) |
| total_debits | Decimal (18, 2) | Yes | Sum of debits on that business date, excluding reversed transactions (BR-15) |
| closing_balance | Decimal (18, 2) | Yes | `opening_balance` + `total_credits` − `total_debits` (BR-13) |
| currency | Text | Yes | The account's currency |
| fx_rate | Decimal (12, 4) | Yes | The rate for `balance_date`, with the same weekend rule as transactions (BR-12) |
| closing_balance_kes | Decimal (18, 2) | Yes | `closing_balance` × `fx_rate`, rounded to 2 decimal places (BR-14) |

### rejected_records
One row is one source row that failed validation.

| Column | Type | Required | Rule |
|--------|------|:--------:|------|
| source_file | Text | Yes | `customers.csv`, `accounts.csv` or `transactions.json` |
| record_id | Text | Yes | The row's ID (`customer_id`, `account_id` or `transaction_id`) |
| reason | Text | Yes | One of the reason codes in section 4 |
| raw_record | Text | Yes | The original row as JSON, with personal data masked using the same rules as `dim_customer` (BR-17) |

### recon_report
One row is one reconciliation check from one run.

| Column | Type | Required | Rule |
|--------|------|:--------:|------|
| check_name | Text | Yes | For example `transaction_count`, `total_amount_USD`, `transfer_pairs` |
| source_value | Decimal (18, 2) | Yes | The value in the source files |
| warehouse_value | Decimal (18, 2) | Yes | The value loaded into the warehouse |
| rejected_value | Decimal (18, 2) | Yes | The value in `rejected_records` |
| difference | Decimal (18, 2) | Yes | `source_value` − `warehouse_value` − `rejected_value` |
| passed | Boolean | Yes | True when `difference` is 0 (BR-19, BR-20) |

## 3. Business rules

| ID | Rule | If broken | Risk |
|----|------|-----------|------|
| BR-01 | Each source file has exactly the columns listed in section 1, with the same names | Run stops: `schema_mismatch` | R9 |
| BR-02 | Amounts are greater than 0 | Row rejected: `invalid_amount` | R8 |
| BR-03 | A transaction ID is loaded only once. The first occurrence in the feed loads; later ones are rejected | Row rejected: `duplicate_transaction_id` | R2 |
| BR-04 | Currency codes are `KES`, `USD`, `EUR` or `GBP`, and a transaction's currency equals its account's currency | Row rejected: `unknown_currency` or `currency_mismatch` | R8 |
| BR-05 | Transaction types are in the allowed list, and direction matches the type: `deposit` and `interest` are credits; `withdrawal` and `fee` are debits; `transfer` can be either; a `correction` takes the direction of the transaction it replaces (BR-15) | Row rejected: `unknown_transaction_type` or `invalid_direction` | R8 |
| BR-06 | A transaction's account exists in `accounts.csv` | Row rejected: `unknown_account` | R10 |
| BR-07 | An account's customer exists in `customers.csv` | Row rejected: `unknown_customer` | R10 |
| BR-08 | A transaction's business date is on or after its account's `opened_date`, and on or before its `closed_date` if the account is closed | Row rejected: `account_not_open` or `account_closed` | R11 |
| BR-09 | An account's status is `closed` if and only if it has a `closed_date` | Row rejected: `invalid_account_status` | R11 |
| BR-10 | The business date is the date of `posted_at` in EAT (UTC+3). Anything posted from 21:00 to 23:59 UTC belongs to the next calendar day | — | R7 |
| BR-11 | `amount_kes` = `amount` × the rate for the business date. KES transactions use 1.0000 | — | R4 |
| BR-12 | On a Saturday or Sunday, the rate is the most recent earlier weekday's rate. A missing rate on a weekday stops the run | Run stops: `missing_fx_rate` | R4 |
| BR-13 | Closing balance = opening balance + credits − debits. Each day's opening balance equals the previous day's closing balance | — | R3 |
| BR-14 | Money is stored as an exact decimal. KES amounts are rounded to 2 decimal places, with halves rounded away from zero (0.005 becomes 0.01) | — | R13 |
| BR-15 | A transaction with status `reversed` does not count towards balances. It has at most one `correction`: a replacement posting on the same account, in the same direction and currency, with any positive amount, whose `reverses_transaction_id` points at the reversed transaction. The correction counts on its own business date, so if it posts two days after the original, the balance is lower for those two days and then catches up. A reversed transaction with no correction was posted entirely in error. Corrections are never offsets (a posting in the opposite direction to cancel the original) | Reported in `recon_report` | R5 |
| BR-16 | Every `transfer` debit has a matching `transfer` credit on the counterparty account, with the same amount, currency and business date | Reported in `recon_report` | R14 |
| BR-17 | National IDs, phone numbers and emails never appear unmasked in any warehouse table, including `rejected_records` | — | R6 |
| BR-18 | Each customer has exactly one current row in `dim_customer`, and its versions' valid-from and valid-to dates do not overlap or leave gaps | — | R12 |
| BR-19 | For each source file: rows in the file = rows loaded + rows rejected | Reported in `recon_report` | R1 |
| BR-20 | For each currency: sum of amounts in the source = sum loaded + sum rejected, to the cent | Reported in `recon_report` | R1, R2 |
| BR-21 | If more than 5% of the rows in any one source file are rejected, the run stops before anything is loaded. Exactly 5% still loads | Run stops: `rejection_threshold_exceeded` | R1, R9 |

**Rules tested by unit tests only:** `currency_mismatch` (BR-04), `invalid_direction` (BR-05) and `invalid_account_status` (BR-09) have no planted defect in the generated data. Unit tests check them on a few handcrafted rows.

**Balances and the core banking system:** the source files do not include the core system's own balances, so balances are checked with BR-13 and against the hand-calculated values in `04-expected-results.md`, not against the core system.

## 4. Rejection reason codes

| Code | Meaning | Rule |
|------|---------|------|
| `duplicate_transaction_id` | The transaction ID was already loaded earlier in the same feed | BR-03 |
| `invalid_amount` | The amount is zero, negative or cannot be read as a number | BR-02 |
| `unknown_currency` | The currency code is not in the allowed list | BR-04 |
| `currency_mismatch` | The transaction's currency differs from its account's currency | BR-04 |
| `unknown_transaction_type` | The transaction type is not in the allowed list | BR-05 |
| `invalid_direction` | The direction does not match the transaction type | BR-05 |
| `unknown_account` | The account does not exist | BR-06 |
| `unknown_customer` | The customer does not exist | BR-07 |
| `account_not_open` | The transaction is dated before the account opened | BR-08 |
| `account_closed` | The transaction is dated after the account closed | BR-08 |
| `invalid_account_status` | The account's status and closing date disagree | BR-09 |
| `invalid_date` | A date cannot be read in any of the expected formats | BR-01 |

## 5. Run errors

These stop the whole run before anything is loaded. The error message names the file and the cause.

| Code | Cause | Example message | Rule |
|------|-------|-----------------|------|
| `schema_mismatch` | A source file is missing an expected column or has an unexpected one | `transactions.json: column "amount" missing; found unexpected column "txn_amount"` | BR-01 |
| `missing_fx_rate` | No exchange rate for a currency on a weekday | `fx_rates.csv: no USD rate for 2026-03-17 (a Tuesday)` | BR-12 |
| `rejection_threshold_exceeded` | More than 5% of a file's rows were rejected | `transactions.json: 8.0% of rows rejected (36 of 450), threshold is 5%` | BR-21 |
