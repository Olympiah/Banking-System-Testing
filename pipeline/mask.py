"""Step 6: mask personal data (BR-17).

National IDs, phone numbers and emails must never appear in the warehouse as they arrived. An
analyst who can read the warehouse should be able to count customers and join tables, but not
learn who anyone is. The rule covers every table, including rejected_records, whose raw_record
column holds the original row as text and would otherwise leak the same data.

Two things happen to a customer row here:
- National ID, phone and email are replaced by masked versions (this is the masking, and what
  fault F6 skips).
- Date of birth and street address are removed. They are never loaded (data dictionary,
  dim_customer), whether or not masking is on, so F6 does not bring them back.

Names are not masked: BR-17 does not cover them, and full_name is built from them at load.

A value that does not fit its expected format is masked completely. The "keep the last 3"
rule is only safe when there is something to hide, so a short or odd value shows nothing at all.
"""

import json
import re

from pipeline.config import Config

MASK = "*"
EMAIL_MASK = "*****"  # the part before @ is always replaced by exactly five stars

NATIONAL_ID_FORMAT = re.compile(r"\d{8}")  # 8 digits
LOCAL_PHONE_FORMAT = re.compile(r"07\d{8}")  # 07XXXXXXXX, the format phones are put into
INTERNATIONAL_PHONE_FORMAT = re.compile(r"\+254(7\d{8})")  # +2547XXXXXXXX

# Columns that are never loaded into the warehouse (data dictionary, dim_customer).
NEVER_LOADED = ("date_of_birth", "address")
# The three personal columns of a customer row, and what each becomes in dim_customer.
MASKED_COLUMNS = {
    "national_id": "national_id_masked",
    "phone": "phone_masked",
    "email": "email_masked",
}


# ----------------------------------------------------------------------------------------
# Masking one value
# ----------------------------------------------------------------------------------------


def _keep_last_3(digits: str) -> str:
    """Every character except the last 3 replaced by a star: '23456789' -> '*****789'."""
    return MASK * (len(digits) - 3) + digits[-3:]


def mask_national_id(value: str | None) -> str:
    """Mask a national ID: all digits except the last 3 become stars (BR-17).

    A national ID is exactly 8 digits. Anything else (too short, too long, letters) is masked
    completely, one star per character, so no part of an odd value can show.
    """
    text = (value or "").strip()
    if NATIONAL_ID_FORMAT.fullmatch(text):
        return _keep_last_3(text)
    return MASK * len(text)


def mask_phone(value: str | None) -> str:
    """Mask a phone number: first put it into 07XXXXXXXX form, then keep only the last 3 digits.

    '+254722334455' becomes '0722334455' (the +254 country code replaced by 0), then
    '*******455'. A value in neither accepted format is masked completely.
    """
    text = (value or "").strip()
    if international := INTERNATIONAL_PHONE_FORMAT.fullmatch(text):
        text = "0" + international.group(1)
    if LOCAL_PHONE_FORMAT.fullmatch(text):
        return _keep_last_3(text)
    return MASK * len((value or "").strip())


def mask_email(value: str | None) -> str:
    """Mask an email: the part before @ becomes '*****', the domain stays.

    'amina.wanjiru@example.com' becomes '*****@example.com'. With no @ there is no domain to
    keep, so the result is just '*****'. If an address has more than one @, everything up to
    the last one is replaced, so the most is hidden.
    """
    text = (value or "").strip()
    if "@" not in text:
        # Checked first on purpose: rpartition on text with no @ puts the WHOLE text in the
        # "domain" slot, which would leave the email readable.
        return EMAIL_MASK
    domain = text.rpartition("@")[2]  # what follows the last @
    return EMAIL_MASK + "@" + domain


# Which function masks which customer column. Both customers and rejected_records use it, so the
# rule for a column is written once.
MASKERS = {"national_id": mask_national_id, "phone": mask_phone, "email": mask_email}


# ----------------------------------------------------------------------------------------
# Customers
# ----------------------------------------------------------------------------------------


def mask_customers(customers: list[dict], config: Config) -> list[dict]:
    """Return the customer rows ready to load: personal data masked, DOB and address removed.

    Each output row has national_id_masked, phone_masked and email_masked instead of the three
    raw columns, and has no date_of_birth or address. Everything else (customer_id, names,
    city, kyc_status, updated_at) is copied unchanged. The input rows are not edited.

    With fault F6 on, the masking is skipped: the three *_masked columns carry the raw values.
    The columns still exist, so the load step does not need to know a fault is on, and the
    only difference is the thing the fault breaks: personal data left readable.
    """
    skip_masking = config.fault_on("F6")  # F6: skip the masking step

    output = []
    for row in customers:
        # Start from the row without the columns that are replaced or never loaded.
        clean = {
            column: value
            for column, value in row.items()
            if column not in MASKED_COLUMNS and column not in NEVER_LOADED
        }
        for raw_column, masked_column in MASKED_COLUMNS.items():
            value = row.get(raw_column)
            clean[masked_column] = value if skip_masking else MASKERS[raw_column](value)
        output.append(clean)
    return output


# ----------------------------------------------------------------------------------------
# rejected_records
# ----------------------------------------------------------------------------------------


def _mask_raw_record(raw_record: str, skip_masking: bool) -> str:
    """Rewrite the JSON of a rejected customer row: mask the three columns, drop DOB and address.

    Keys keep their original order and the rest of the row is untouched, so the record still
    shows what arrived, apart from the personal data. The reason code, record ID and source
    file are separate columns and are not changed, and they are enough to trace the row.
    """
    row = json.loads(raw_record)
    cleaned = {}
    for column, value in row.items():
        if column in NEVER_LOADED:
            continue  # dropped: never loaded, so it must not hide in the raw text either
        if column in MASKERS and not skip_masking:
            value = MASKERS[column](value)
        cleaned[column] = value
    return json.dumps(cleaned, default=str, ensure_ascii=False)


def mask_rejections(rejected: list[dict], config: Config) -> list[dict]:
    """Return the quarantine records with personal data masked in the raw rows (BR-17).

    Only rows from customers.csv carry personal data. Account and transaction rows have none,
    so those records pass through unchanged. The input records are not edited.
    """
    skip_masking = config.fault_on("F6")  # F6: skip the masking step
    return [
        {**record, "raw_record": _mask_raw_record(record["raw_record"], skip_masking)}
        if record["source_file"] == "customers.csv"
        else record
        for record in rejected
    ]
