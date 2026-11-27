# Kestrel Bank ETL: Expected Results (Golden Dataset)

A small dataset I wrote by hand, and the output the pipeline must produce from it, worked out by hand from the business rules in `03-data-dictionary.md`. The integration tests run the pipeline on exactly these rows and compare its output with the values below.

## 1. How this was made

- **The input rows are written by hand, not generated.** The generator produces the main dataset (about 40,000 transactions); this golden dataset is small enough to type out and check line by line. The same rows go into `tests/fixtures/golden/` as the four source files.
- **Every expected value is worked out by hand from the rules**, with the arithmetic shown. None of them comes from the pipeline or the generator, so a mistake in the code cannot also end up in the expected answer.
- **Every rule that changes a value appears at least once:** business date (BR-10), conversion and weekend rates (BR-11, BR-12), balances (BR-13), rounding (BR-14), reversals and corrections (BR-15), transfers (BR-16), masking (BR-17), customer history (BR-18), reconciliation (BR-19, BR-20) and amounts arriving as text (D10).
- **No row is rejected.** The dataset has 12 transactions, so a single rejected row would be 8.3% of the file and stop the run (BR-21). Rejections are tested on the main dataset, the threshold scenario and unit tests instead. A rejected customer row is tested with the extra rows in section 5.
- **Each expected value has an ID (EX-01 and on)**, which the test case workbook's Expected Value column points to.

The dates below are sample data inside the dataset, not when anything was run.

## 2. Golden dataset (input)

**Period:** five days, Thursday 12 March 2026 to Monday 16 March 2026. Saturday 14 and Sunday 15 March have no exchange rates.

### fx_rates.csv

| rate_date | currency | rate_to_kes |
|-----------|----------|-------------|
| 2026-03-12 | USD | 129.4000 |
| 2026-03-12 | EUR | 140.2500 |
| 2026-03-12 | GBP | 163.7500 |
| 2026-03-13 | USD | 129.5000 |
| 2026-03-13 | EUR | 140.5000 |
| 2026-03-13 | GBP | 164.0000 |
| 2026-03-16 | USD | 129.8000 |
| 2026-03-16 | EUR | 140.1000 |
| 2026-03-16 | GBP | 164.2500 |

### customers.csv

| customer_id | first_name | last_name | date_of_birth | national_id | phone | email | address | city | kyc_status | updated_at |
|---|---|---|---|---|---|---|---|---|---|---|
| C00001 | Amina | Wanjiru | 1988-04-23 | 23456789 | 0712345678 | amina.wanjiru@example.com | 14 Ngong Road | Nairobi | verified | 2026-03-01T08:00:00 |
| C00001 | Amina | Wanjiru | 1988-04-23 | 23456789 | 0712345678 | amina.wanjiru@example.com | 7 Moi Avenue | Mombasa | verified | 2026-03-13T22:15:00 |
| C00002 | Brian | Otieno | 14/07/1990 | 31234567 | +254722334455 | brian.otieno@example.com | 3 Oginga Odinga Street | Kisumu | verified | 2026-02-20T09:00:00 |
| C00003 | Grace | Muthoni | 1995-11-02 | 28765432 | 0733112233 | grace.m@example.com | 22 Kenyatta Avenue | Nakuru | verified | 2026-01-05T09:00:00 |

Brian's date of birth uses the other allowed format (`DD/MM/YYYY`) and his phone the `+254` format, so both conversions are exercised.

### accounts.csv

| account_id | customer_id | account_type | currency | opened_date | closed_date | status | opening_balance |
|---|---|---|---|---|---|---|---|
| A00001 | C00001 | current | KES | 2025-06-01 | | active | 10000.00 |
| A00002 | C00001 | savings | USD | 2025-08-15 | | active | 500.00 |
| A00003 | C00002 | current | EUR | 2026-01-10 | | active | 1200.00 |
| A00004 | C00002 | savings | GBP | 2026-03-13 | | active | 0.00 |
| A00005 | C00003 | current | KES | 2024-02-01 | 2026-03-13 | closed | 3000.00 |

A00004 opens during the period (opening balance 0.00). A00005 closes during the period.

### transactions.json

| transaction_id | account_id | txn_type | direction | amount | currency | posted_at (UTC) | status | reverses_transaction_id | counterparty_account_id | What it exercises |
|---|---|---|---|---|---|---|---|---|---|---|
| T0000001 | A00001 | deposit | credit | 5000.00 | KES | 2026-03-12T07:30:00 | posted | | | A plain KES credit |
| T0000002 | A00001 | withdrawal | debit | 2000.00 | KES | 2026-03-12T21:45:00 | posted | | | Late-night UTC posting moves to the next business date (E1) |
| T0000003 | A00002 | deposit | credit | 250.00 | USD | 2026-03-12T10:00:00 | posted | | | A weekday USD conversion |
| T0000004 | A00002 | fee | debit | 2.50 | USD | 2026-03-14T09:00:00 | posted | | | A Saturday transaction uses Friday's rate (E4) |
| T0000005 | A00003 | deposit | credit | 1000.00 | EUR | 2026-03-12T11:00:00 | reversed | | | Posted in error with the wrong amount (E2) |
| T0000006 | A00003 | correction | credit | 100.00 | EUR | 2026-03-16T08:00:00 | posted | T0000005 | | The replacement posting, four days later (E2) |
| T0000007 | A00003 | withdrawal | debit | 33.33 | EUR | 2026-03-13T12:00:00 | posted | | | A conversion ending in exactly half a cent (BR-14) |
| T0000008 | A00005 | transfer | debit | 3000.00 | KES | 2026-03-13T06:00:00 | posted | | A00001 | The sending side of a transfer (BR-16) |
| T0000009 | A00001 | transfer | credit | 3000.00 | KES | 2026-03-13T06:00:00 | posted | | A00005 | The receiving side of the same transfer (BR-16) |
| T0000010 | A00004 | deposit | credit | "1,250.00" | GBP | 2026-03-15T23:30:00 | posted | | | Amount as text (D10); Sunday night UTC is Monday in EAT, so Monday's rate applies |
| T0000011 | A00001 | interest | credit | 12.35 | KES | 2026-03-15T20:59:59 | posted | | | One second before the 21:00 UTC cut-off: stays on the same day |
| T0000012 | A00002 | withdrawal | debit | 100.00 | USD | 2026-03-13T21:00:00 | posted | | | Exactly 21:00 UTC: moves to Saturday, which then uses Friday's rate |

In `transactions.json`, T0000010's amount is the text `"1,250.00"`; every other amount is a number.

## 3. Expected output

### Run result

| ID | Expected |
|----|----------|
| EX-01 | The run completes. No run error. |
| EX-02 | `rejected_records` is empty. |
| EX-03 | Rows loaded: 4 in `dim_customer`, 5 in `dim_account`, 12 in `fact_transaction`, 21 in `daily_balance` (see section 3.4). |

### fact_transaction

Business date = the date of `posted_at` in EAT (UTC+3). KES amount = amount × rate, rounded to 2 decimal places with halves rounded away from zero. KES transactions use a rate of 1.0000.

| ID | transaction_id | posted_at (UTC) → EAT | business_date | fx_rate_date | fx_rate | Working | amount_kes |
|----|---|---|---|---|---|---|---|
| EX-04 | T0000001 | 12 Mar 07:30 → 12 Mar 10:30 | 2026-03-12 | 2026-03-12 | 1.0000 | 5,000.00 × 1.0000 | 5,000.00 |
| EX-05 | T0000002 | 12 Mar 21:45 → 13 Mar 00:45 | **2026-03-13** | 2026-03-13 | 1.0000 | 2,000.00 × 1.0000 | 2,000.00 |
| EX-06 | T0000003 | 12 Mar 10:00 → 12 Mar 13:00 | 2026-03-12 | 2026-03-12 | 129.4000 | 250.00 × 129.4000 = 32,350.00 | 32,350.00 |
| EX-07 | T0000004 | 14 Mar 09:00 → 14 Mar 12:00 | 2026-03-14 (Saturday) | **2026-03-13** | 129.5000 | 2.50 × 129.5000 = 323.75 | 323.75 |
| EX-08 | T0000005 | 12 Mar 11:00 → 12 Mar 14:00 | 2026-03-12 | 2026-03-12 | 140.2500 | 1,000.00 × 140.2500 = 140,250.00 | 140,250.00 (loaded with status `reversed`) |
| EX-09 | T0000006 | 16 Mar 08:00 → 16 Mar 11:00 | 2026-03-16 | 2026-03-16 | 140.1000 | 100.00 × 140.1000 = 14,010.00 | 14,010.00 |
| EX-10 | T0000007 | 13 Mar 12:00 → 13 Mar 15:00 | 2026-03-13 | 2026-03-13 | 140.5000 | 33.33 × 140.5000 = 4,682.865 → half rounded up | **4,682.87** |
| EX-11 | T0000008 | 13 Mar 06:00 → 13 Mar 09:00 | 2026-03-13 | 2026-03-13 | 1.0000 | 3,000.00 × 1.0000 | 3,000.00 |
| EX-12 | T0000009 | 13 Mar 06:00 → 13 Mar 09:00 | 2026-03-13 | 2026-03-13 | 1.0000 | 3,000.00 × 1.0000 | 3,000.00 |
| EX-13 | T0000010 | 15 Mar 23:30 → 16 Mar 02:30 | **2026-03-16** (Monday) | 2026-03-16 | 164.2500 | "1,250.00" read as 1,250.00; 1,250.00 × 164.2500 = 205,312.50 | 205,312.50 |
| EX-14 | T0000011 | 15 Mar 20:59:59 → 15 Mar 23:59:59 | 2026-03-15 (Sunday) | 2026-03-13 | 1.0000 | 12.35 × 1.0000 | 12.35 |
| EX-15 | T0000012 | 13 Mar 21:00:00 → 14 Mar 00:00:00 | **2026-03-14** (Saturday) | **2026-03-13** | 129.5000 | 100.00 × 129.5000 = 12,950.00 | 12,950.00 |

**Why EX-10 matters (R13):** with floating-point numbers, 33.33 × 140.5 is stored as just under 4,682.865, so it rounds down to 4,682.86. Only exact decimal arithmetic gives the correct 4,682.87. A one-cent difference here is the visible sign that money is being stored as floating-point (fault F7).

### dim_customer

Masking (BR-17): national ID and phone keep their last 3 digits; phones are first put into the `07XXXXXXXX` format; the part of an email before `@` becomes `*****`. `valid_from` is the EAT date of `updated_at` (BR-18).

| ID | customer_id | full_name | national_id_masked | phone_masked | email_masked | city | valid_from | valid_to | is_current |
|----|---|---|---|---|---|---|---|---|---|
| EX-16 | C00001 | Amina Wanjiru | `*****789` | `*******678` | `*****@example.com` | Nairobi | 2026-03-01 | 2026-03-13 | false |
| EX-17 | C00001 | Amina Wanjiru | `*****789` | `*******678` | `*****@example.com` | Mombasa | **2026-03-14** | 9999-12-31 | true |
| EX-18 | C00002 | Brian Otieno | `*****567` | `*******455` | `*****@example.com` | Kisumu | 2026-02-20 | 9999-12-31 | true |
| EX-19 | C00003 | Grace Muthoni | `*****432` | `*******233` | `*****@example.com` | Nakuru | 2026-01-05 | 9999-12-31 | true |

Working:
- **EX-17:** Amina's move was recorded at 22:15 UTC on 13 March, which is 01:15 EAT on 14 March. So the Mombasa version starts on 14 March, and the Nairobi version ends the day before (EX-16).
- **EX-18:** `+254722334455` becomes `0722334455` (the `+254` country code replaced by `0`), then `*******455`.

### daily_balance

Opening balance on the first day = the account's `opening_balance` from the source. Each day: closing = opening + credits − debits (BR-13). Reversed transactions are left out; corrections count on their own business date (BR-15). The weekend rule for rates applies to balances too: Saturday and Sunday use Friday 13 March's rates.

**A00001 (KES, Amina): 5 rows**

| ID | Date | Opening | Credits | Debits | Working | Closing | fx_rate | Closing in KES |
|----|------|---------|---------|--------|---------|---------|---------|----------------|
| EX-20 | 12 Mar | 10,000.00 | 5,000.00 (T0000001) | 0.00 | 10,000.00 + 5,000.00 − 0.00 | 15,000.00 | 1.0000 | 15,000.00 |
| EX-21 | 13 Mar | 15,000.00 | 3,000.00 (T0000009) | 2,000.00 (T0000002) | 15,000.00 + 3,000.00 − 2,000.00 | 16,000.00 | 1.0000 | 16,000.00 |
| EX-22 | 14 Mar | 16,000.00 | 0.00 | 0.00 | No transactions | 16,000.00 | 1.0000 | 16,000.00 |
| EX-23 | 15 Mar | 16,000.00 | 12.35 (T0000011) | 0.00 | 16,000.00 + 12.35 | 16,012.35 | 1.0000 | 16,012.35 |
| EX-24 | 16 Mar | 16,012.35 | 0.00 | 0.00 | No transactions | 16,012.35 | 1.0000 | 16,012.35 |

**A00002 (USD, Amina): 5 rows**

| ID | Date | Opening | Credits | Debits | Working | Closing | fx_rate | Closing in KES |
|----|------|---------|---------|--------|---------|---------|---------|----------------|
| EX-25 | 12 Mar | 500.00 | 250.00 (T0000003) | 0.00 | 500.00 + 250.00 | 750.00 | 129.4000 | 750.00 × 129.4000 = 97,050.00 |
| EX-26 | 13 Mar | 750.00 | 0.00 | 0.00 | No transactions (T0000012 belongs to 14 Mar) | 750.00 | 129.5000 | 750.00 × 129.5000 = 97,125.00 |
| EX-27 | 14 Mar | 750.00 | 0.00 | 102.50 (T0000004 2.50 + T0000012 100.00) | 750.00 − 102.50 | 647.50 | 129.5000 | 647.50 × 129.5000 = 83,851.25 |
| EX-28 | 15 Mar | 647.50 | 0.00 | 0.00 | No transactions | 647.50 | 129.5000 | 83,851.25 |
| EX-29 | 16 Mar | 647.50 | 0.00 | 0.00 | No transactions | 647.50 | 129.8000 | 647.50 × 129.8000 = 84,045.50 |

**A00003 (EUR, Brian): 5 rows**

| ID | Date | Opening | Credits | Debits | Working | Closing | fx_rate | Closing in KES |
|----|------|---------|---------|--------|---------|---------|---------|----------------|
| EX-30 | 12 Mar | 1,200.00 | 0.00 (T0000005 is reversed, so left out) | 0.00 | 1,200.00 | 1,200.00 | 140.2500 | 1,200.00 × 140.2500 = 168,300.00 |
| EX-31 | 13 Mar | 1,200.00 | 0.00 | 33.33 (T0000007) | 1,200.00 − 33.33 | 1,166.67 | 140.5000 | 1,166.67 × 140.5000 = 163,917.135 → **163,917.14** |
| EX-32 | 14 Mar | 1,166.67 | 0.00 | 0.00 | No transactions | 1,166.67 | 140.5000 | 163,917.14 |
| EX-33 | 15 Mar | 1,166.67 | 0.00 | 0.00 | No transactions | 1,166.67 | 140.5000 | 163,917.14 |
| EX-34 | 16 Mar | 1,166.67 | 100.00 (T0000006, the correction) | 0.00 | 1,166.67 + 100.00 | 1,266.67 | 140.1000 | 1,266.67 × 140.1000 = 177,460.467 → 177,460.47 |

This account shows the correction timing: the wrong 1,000.00 deposit never counts, and the right 100.00 counts only from 16 March, so the balance is 100.00 lower from 12 to 15 March and then catches up.

**A00004 (GBP, Brian, opened 13 March): 4 rows**

| ID | Date | Opening | Credits | Debits | Working | Closing | fx_rate | Closing in KES |
|----|------|---------|---------|--------|---------|---------|---------|----------------|
| EX-35 | 13 Mar | 0.00 | 0.00 | 0.00 | First day the account is open | 0.00 | 164.0000 | 0.00 |
| EX-36 | 14 Mar | 0.00 | 0.00 | 0.00 | No transactions | 0.00 | 164.0000 | 0.00 |
| EX-37 | 15 Mar | 0.00 | 0.00 | 0.00 | No transactions (T0000010 belongs to 16 Mar) | 0.00 | 164.0000 | 0.00 |
| EX-38 | 16 Mar | 0.00 | 1,250.00 (T0000010) | 0.00 | 0.00 + 1,250.00 | 1,250.00 | 164.2500 | 1,250.00 × 164.2500 = 205,312.50 |

No row for 12 March: the account was not open yet.

**A00005 (KES, Grace, closed 13 March): 2 rows**

| ID | Date | Opening | Credits | Debits | Working | Closing | fx_rate | Closing in KES |
|----|------|---------|---------|--------|---------|---------|---------|----------------|
| EX-39 | 12 Mar | 3,000.00 | 0.00 | 0.00 | No transactions | 3,000.00 | 1.0000 | 3,000.00 |
| EX-40 | 13 Mar | 3,000.00 | 0.00 | 3,000.00 (T0000008) | 3,000.00 − 3,000.00 | 0.00 | 1.0000 | 0.00 |

No rows after 13 March: the account is closed.

**Row count:** 5 + 5 + 5 + 4 + 2 = 21 rows (EX-03).

### recon_report

Totals include every loaded transaction, whatever its status, because reconciliation compares what arrived with what was loaded. Balances are where reversed transactions are left out.

| ID | check_name | source_value | warehouse_value | rejected_value | difference | passed |
|----|---|---|---|---|---|---|
| EX-41 | customer_count | 4 | 4 | 0 | 0 | true |
| EX-42 | account_count | 5 | 5 | 0 | 0 | true |
| EX-43 | transaction_count | 12 | 12 | 0 | 0 | true |
| EX-44 | total_amount_KES | 13,012.35 | 13,012.35 | 0.00 | 0.00 | true |
| EX-45 | total_amount_USD | 352.50 | 352.50 | 0.00 | 0.00 | true |
| EX-46 | total_amount_EUR | 1,133.33 | 1,133.33 | 0.00 | 0.00 | true |
| EX-47 | total_amount_GBP | 1,250.00 | 1,250.00 | 0.00 | 0.00 | true |
| EX-48 | transfer_pairs | 1 | 1 | 0 | 0 | true |

Working:
- **KES:** 5,000.00 + 2,000.00 + 3,000.00 + 3,000.00 + 12.35 = 13,012.35 (T0000001, T0000002, T0000008, T0000009, T0000011)
- **USD:** 250.00 + 2.50 + 100.00 = 352.50 (T0000003, T0000004, T0000012)
- **EUR:** 1,000.00 + 100.00 + 33.33 = 1,133.33 (T0000005, T0000006, T0000007)
- **GBP:** 1,250.00 (T0000010)
- **Transfer pairs:** T0000008 (debit, A00005 → A00001) matches T0000009 (credit, A00001 from A00005): same amount (3,000.00), currency (KES) and business date (13 March).

## 4. Rule coverage

| Rule | Expected values that check it |
|------|-------------------------------|
| BR-10 Business date | EX-05, EX-13, EX-14, EX-15, EX-17 |
| BR-11 Conversion | EX-06 to EX-15, EX-25 to EX-38 |
| BR-12 Weekend rate | EX-07, EX-14, EX-15, EX-27, EX-28, EX-32, EX-33, EX-36, EX-37 |
| BR-13 Balance equation | EX-20 to EX-40 |
| BR-14 Rounding | EX-10, EX-31, EX-34 |
| BR-15 Reversals and corrections | EX-08, EX-09, EX-30, EX-34 |
| BR-16 Transfers | EX-11, EX-12, EX-21, EX-40, EX-48 |
| BR-17 Masking | EX-16 to EX-19, EX-50 |
| BR-18 Customer history | EX-16, EX-17 |
| BR-19 Counts | EX-41 to EX-43 |
| BR-20 Totals | EX-44 to EX-47 |
| D10 Amount as text, mixed date formats | EX-13, EX-18 |
| Account opened during the period | EX-35 to EX-38 |
| Account closed during the period | EX-39, EX-40 |

Rejections (BR-02 to BR-09), the run errors (BR-01, BR-12 missing rate, BR-21) and the unmatched transfer (D12) are not in the golden dataset (a rejected customer row is in section 5). They are covered by the main dataset, the threshold scenario and unit tests.

## 5. Rejected customer dataset

Used by BK-047 only. It is the golden dataset with 21 more rows added to `customers.csv`: 20 good customers and 1 bad one. The test builds it in a temporary folder; the golden files do not change. The other three files are the golden files. The 21 new customers have no accounts or transactions.

| customer_id | first_name | last_name | date_of_birth | national_id | phone | email | address | city | kyc_status | updated_at |
|---|---|---|---|---|---|---|---|---|---|---|
| C00004 | Peter | Kamau | 1980-01-15 | 20000004 | 0700000004 | peter.kamau@example.com | 4 Test Road | Nairobi | verified | 2026-01-05T09:00:00 |
| C00005 | Mary | Achieng | 1981-02-15 | 20000005 | 0700000005 | mary.achieng@example.com | 5 Test Road | Kisumu | verified | 2026-01-05T09:00:00 |
| C00006 | John | Mwangi | 1982-03-15 | 20000006 | 0700000006 | john.mwangi@example.com | 6 Test Road | Nakuru | verified | 2026-01-05T09:00:00 |
| C00007 | Faith | Njeri | 1983-04-15 | 20000007 | 0700000007 | faith.njeri@example.com | 7 Test Road | Thika | verified | 2026-01-05T09:00:00 |
| C00008 | David | Ouma | 1984-05-15 | 20000008 | 0700000008 | david.ouma@example.com | 8 Test Road | Mombasa | verified | 2026-01-05T09:00:00 |
| C00009 | Esther | Wambui | 1985-06-15 | 20000009 | 0700000009 | esther.wambui@example.com | 9 Test Road | Nairobi | verified | 2026-01-05T09:00:00 |
| C00010 | James | Kiprop | 1986-07-15 | 20000010 | 0700000010 | james.kiprop@example.com | 10 Test Road | Eldoret | verified | 2026-01-05T09:00:00 |
| C00011 | Lucy | Chebet | 1987-08-15 | 20000011 | 0700000011 | lucy.chebet@example.com | 11 Test Road | Eldoret | verified | 2026-01-05T09:00:00 |
| C00012 | Samuel | Mutua | 1988-09-15 | 20000012 | 0700000012 | samuel.mutua@example.com | 12 Test Road | Machakos | verified | 2026-01-05T09:00:00 |
| C00013 | Ann | Nyambura | 1989-10-15 | 20000013 | 0700000013 | ann.nyambura@example.com | 13 Test Road | Nyeri | verified | 2026-01-05T09:00:00 |
| C00014 | Joseph | Barasa | 1990-11-15 | 20000014 | 0700000014 | joseph.barasa@example.com | 14 Test Road | Kakamega | verified | 2026-01-05T09:00:00 |
| C00015 | Mercy | Atieno | 1991-12-15 | 20000015 | 0700000015 | mercy.atieno@example.com | 15 Test Road | Kisumu | verified | 2026-01-05T09:00:00 |
| C00016 | Daniel | Kariuki | 1992-01-15 | 20000016 | 0700000016 | daniel.kariuki@example.com | 16 Test Road | Nairobi | verified | 2026-01-05T09:00:00 |
| C00017 | Ruth | Moraa | 1993-02-15 | 20000017 | 0700000017 | ruth.moraa@example.com | 17 Test Road | Kisii | verified | 2026-01-05T09:00:00 |
| C00018 | Paul | Wekesa | 1994-03-15 | 20000018 | 0700000018 | paul.wekesa@example.com | 18 Test Road | Bungoma | verified | 2026-01-05T09:00:00 |
| C00019 | Joyce | Wairimu | 1995-04-15 | 20000019 | 0700000019 | joyce.wairimu@example.com | 19 Test Road | Thika | verified | 2026-01-05T09:00:00 |
| C00020 | Kevin | Onyango | 1996-05-15 | 20000020 | 0700000020 | kevin.onyango@example.com | 20 Test Road | Mombasa | verified | 2026-01-05T09:00:00 |
| C00021 | Naomi | Jepkosgei | 1997-06-15 | 20000021 | 0700000021 | naomi.jepkosgei@example.com | 21 Test Road | Nakuru | verified | 2026-01-05T09:00:00 |
| C00022 | Hassan | Ali | 1998-07-15 | 20000022 | 0700000022 | hassan.ali@example.com | 22 Test Road | Malindi | verified | 2026-01-05T09:00:00 |
| C00023 | Zainab | Omar | 1999-08-15 | 20000023 | 0700000023 | zainab.omar@example.com | 23 Test Road | Lamu | verified | 2026-01-05T09:00:00 |
| C00024 | Victor | Otieno | 31/02/1988 | 45678912 | +254799887766 | victor.otieno@example.com | 24 Test Road | Nairobi | verified | 2026-01-05T09:00:00 |

C00024 is the bad row: 31 February does not exist.

| ID | Expected |
|----|----------|
| EX-49 | The run completes. `customers.csv` has 25 rows and 1 is rejected (4%): C00024, reason `invalid_date`. |
| EX-50 | In C00024's `raw_record`: national_id `*****912`, phone `*******766`, email `*****@example.com`. |

Working for EX-50: the national ID and phone keep their last 3 digits. `+254799887766` is first put into the `07XXXXXXXX` format, `0799887766`.
