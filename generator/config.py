"""Generator settings: seed, period, volumes and mixes. No other file hard-codes these.

Keeping every number here means one place to change the data, and the other files only say
what to do, not with which numbers.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path

# Seed 42: the same seed always produces identical files (reproducible tests, reproducible bugs).
SEED = 42

# The 90-day period (inclusive).- year,month,date
PERIOD_START = date(2026, 1, 1)
PERIOD_END = date(2026, 3, 31)


@dataclass(frozen=True)  # frozen: a scenario's settings cannot be changed by accident
class Scenario:
    name: str
    customers: int
    transactions: int  # target; used when transactions are generated
    exact_transactions: bool = False  # True: exactly this many, not about this many
    plant_defects: bool = False  # True: the switched-on defects are planted in this scenario
    edge_cases: bool = False  # True: edge cases E1-E5 are generated in this scenario
    run_stop_defect: str | None = None  # the one run-stopping defect this scenario carries


# The four datasets. "main" is full size with defects and edge cases. The other three are small
# and clean, because each one carries a single run-stopping defect added in a later step
# (D13, D11, D9).
SCENARIOS = {
    "main": Scenario(
        "main", customers=500, transactions=40_000, plant_defects=True, edge_cases=True
    ),
    "threshold": Scenario(
        "threshold", customers=30, transactions=450, exact_transactions=True, run_stop_defect="D13"
    ),
    "schema": Scenario("schema", customers=30, transactions=450, run_stop_defect="D11"),
    "missing_rate": Scenario("missing_rate", customers=30, transactions=450, run_stop_defect="D9"),
}

DATA_DIR = Path(__file__).resolve().parents[1] / "data"  # each scenario writes to data/<name>/

# Planted defects, each switchable. D1-D8, D10 and D12 are used by scenarios with
# plant_defects=True (main). D9, D11 and D13 stop the run, so each one is used only by the small
# scenario that names it in run_stop_defect.
DEFECT_SWITCHES = {
    "D1": True, "D2": True, "D3": True, "D4": True, "D5": True, "D6": True, "D7": True,
    "D8": True, "D9": True, "D10": True, "D11": True, "D12": True, "D13": True,
}  # fmt: skip
# Run-stopping defects. Each scenario is otherwise clean.
D13_BAD_ROWS = 36  # transactions with a bad currency code: 36 of 450 is 8.0%, over the 5% limit
D13_BAD_CURRENCY = "US$"
D11_RENAMED_COLUMN = ("amount", "txn_amount")  # (expected name, name found in the file)
D9_MISSING_RATE = ("USD", date(2026, 3, 17))  # a Tuesday: no USD rate on this weekday
# Main-dataset defects D1-D8 and D12 are planted by adding new rows (or accounts), never by
# changing clean rows. D1 adds copies. These counts are how many rows each one adds.
D1_COUNT = 15  # transactions sent twice
D1_COPY_DELAY_ROWS = (50, 3000)  # the copy appears this many rows after the original
D2_COUNT = 15  # transactions on an account that does not exist
UNKNOWN_ID_FROM = 90_000  # unknown account and customer IDs are A90000+ and C90000+, never real
D3_ACCOUNTS = 3  # accounts whose customer does not exist
D3_TXNS_PER_ACCOUNT = (2, 3)  # each such account gets 2 or 3 transactions
D4_COUNT = 12  # transactions dated after the account closed
D5_COUNT = 12  # transactions dated before the account opened
D6_NEGATIVE = 10  # negative amounts
D6_ZERO = 10  # zero amounts
D7_KSH = 10  # currency code KSH
D7_USD_SIGN = 10  # currency code US$
D8_COUNT = 10  # transaction type refund
D12_COUNT = 10  # transfer debits with no matching credit
D12_MIN_AMOUNT = Decimal("1.00")  # a D12 debit is never smaller than this
D12_MAX_ATTEMPTS = 1_000  # tries per D12 row to find an account whose balance can take the debit
D10_AMOUNT_MIN = Decimal("1000.00")  # only amounts at or above this can be written as text
D10_AMOUNT_TEXT_PERCENT = 10  # of those amounts: "1,250.00" instead of 1250.00
D10_DOB_DDMMYYYY_PERCENT = 30  # of customers: date of birth as DD/MM/YYYY

# Mixes are whole percentages and must add up to 100. Whole numbers (not 0.7) so the counts
# are exact integer maths, with no floating-point surprises.
ACCOUNTS_PER_CUSTOMER_PERCENT = {1: 58, 2: 34, 3: 8}  # average 1.5
CURRENCY_PERCENT = {"KES": 70, "USD": 18, "EUR": 7, "GBP": 5}
ACCOUNT_TYPE_PERCENT = {"current": 60, "savings": 40}
# "active" and "new" are both status active; "new" opens during the period with balance 0.00.
ACCOUNT_KIND_PERCENT = {"active": 85, "new": 5, "dormant": 6, "closed": 4}
KYC_STATUS_PERCENT = {"verified": 80, "pending": 15, "rejected": 5}

# Account dates. Offsets are days after PERIOD_START.
OLD_ACCOUNT_OPENED_FROM = date(2022, 1, 1)
OLD_ACCOUNT_OPENED_TO = date(2025, 12, 31)
NEW_ACCOUNT_OPEN_DAYS = (1, 75)  # leaves 15+ days after opening for transactions
CLOSED_ACCOUNT_CLOSE_DAYS = (14, 74)  # leaves time for transactions before closing

# Opening balance range in whole currency units (kept above zero so balances stay non-negative).
OPENING_BALANCE_RANGE = {
    "KES": (5_000, 300_000),
    "USD": (200, 5_000),
    "EUR": (200, 4_000),
    "GBP": (200, 4_000),
}

# Customers
CUSTOMER_UPDATED_FROM = date(2025, 1, 1)  # a customer's first version dates from 2025
CUSTOMER_AGE_RANGE = (18, 75)
FAKER_LOCALE = "en_KE"  # Faker generates Kenyan first and last names
EMAIL_DOMAIN = "example.com"  # reserved for examples, so no real person's inbox is ever used
KENYAN_CITIES = [
    "Nairobi", "Mombasa", "Kisumu", "Nakuru", "Eldoret", "Thika", "Malindi", "Kitale",
    "Garissa", "Nyeri", "Machakos", "Meru", "Kakamega", "Lamu", "Naivasha",
]  # fmt: skip
KENYAN_STREETS = [
    "Ngong Road", "Moi Avenue", "Kenyatta Avenue", "Oginga Odinga Street", "Tom Mboya Street",
    "Waiyaki Way", "Thika Road", "Mombasa Road", "Lenana Road", "Kimathi Street",
    "Koinange Street", "Haile Selassie Avenue", "Uhuru Highway", "Argwings Kodhek Road",
    "Mama Ngina Street", "Biashara Street", "Muthaiga Road", "Limuru Road", "Jogoo Road",
    "Langata Road", "Kiambu Road", "Nyerere Road", "Digo Road", "Nkrumah Road",
]  # fmt: skip
HOUSE_NUMBER_RANGE = (1, 120)

# Transactions
TXN_TYPE_PERCENT = {"deposit": 35, "withdrawal": 35, "transfer": 15, "fee": 7, "interest": 8}
WEEKEND_TRAFFIC_PERCENT = 50  # a weekend day gets this share of a weekday's transactions
# Posting times (UTC), in seconds after midnight: 03:00:00 to 20:59:59 (E1 adds 21:00 onwards).
# Staying below 21:00 UTC means the EAT business date equals the UTC date for now (BR-10).
POSTING_SECONDS_FROM = 3 * 3600
POSTING_SECONDS_TO = 20 * 3600 + 59 * 60 + 59
# Edge cases (main scenario only).
EAT_OFFSET_HOURS = 3  # East Africa Time is UTC+3 (BR-10)
LATE_NIGHT_SECONDS_FROM = 21 * 3600  # 21:00:00 UTC is already the next day in EAT
LATE_NIGHT_SECONDS_TO = 23 * 3600 + 59 * 60 + 59
E1_EXACT_2100 = 10  # E1: posted at exactly 21:00:00 UTC
E1_LATE_RANDOM = 140  # E1: posted at a random time from 21:00:01 to 23:59:59 UTC
E1_BOUNDARY_2059 = 10  # E1: posted at exactly 20:59:59 UTC, which must stay on the same day
E2_REVERSED = 40  # E2: reversed transactions (deposit, withdrawal or fee only)
E2_WITH_CORRECTION = 25  # E2: how many of them get one replacement correction (the rest get none)
E2_CORRECTION_DAYS = (1, 5)  # E2: a correction posts this many days after the reversed one
E3_MOVE_ONCE = 25  # E3: customers who move once
E3_MOVE_TWICE = 3  # E3: customers who move twice
E3_LATE_NIGHT_MOVES = 5  # E3: moves whose updated_at is from 21:00 to 23:59 UTC (EAT next day)
E5_PLUS254_PERCENT = 30  # E5: of customers: phone as +2547XXXXXXXX instead of 07XXXXXXXX

# Amount range per type in whole KES. Other currencies divide by the divisor (about the rate).
KES_AMOUNT_RANGE = {
    "deposit": (500, 150_000),
    "withdrawal": (200, 80_000),
    "transfer": (500, 100_000),
    "fee": (20, 500),
    "interest": (10, 2_000),
}
AMOUNT_DIVISOR = {"KES": 1, "USD": 130, "EUR": 140, "GBP": 165}
# Generic text only: the reference column is not masked, so it never holds personal data.
REFERENCES = {
    "deposit": ["Salary", "Cash deposit", "M-Pesa deposit", "Cheque deposit"],
    "withdrawal": ["ATM withdrawal", "Cash withdrawal", "Bill payment", "Rent"],
    "fee": ["Monthly account fee", "SMS alert fee", "ATM fee"],
    "interest": ["Interest credit"],
}

# Exchange rates: starting rate per currency, and the largest daily move in ten-thousandths.
FX_START_RATE = {"USD": Decimal("129.5000"), "EUR": Decimal("140.5000"), "GBP": Decimal("164.0000")}
FX_MAX_DAILY_MOVE_UNITS = 3_000  # 0.3000 KES
