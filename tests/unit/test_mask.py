"""Unit tests for step 6, masking (pipeline/mask.py, BR-17, F6).

"Setup" where a test docstring has a test case ID means this test has no BK ID: no case in the
workbook (BK-001 to BK-089) matches it. It is a supporting unit test for the pipeline code.

The customers in the tests are the ones in docs/04-expected-results.md (Amina, Brian, Grace),
so the expected masked values (EX-16 to EX-19) are worked out by hand, not by the code.
"""

import json
from decimal import Decimal

import pytest

from pipeline.config import FAULT_IDS, Config
from pipeline.mask import (
    mask_customers,
    mask_email,
    mask_national_id,
    mask_phone,
    mask_rejections,
)


def config(**faults_on: bool) -> Config:
    """A config with every fault off, except the ones given (for example F6=True).

    config(**faults_on) builds a Config object with every fault id in FAULT_IDS set to False.
    If you pass F6=True, only that one fault is switched on. In most tests nothing is passed,
    so the pipeline runs with no faults on. A test builds its own Config this way instead of
    reading pipeline_config.yaml, so it never depends on what is in that file.
    """
    faults = {fault_id: False for fault_id in FAULT_IDS}
    # {**faults, **faults_on}: start from all-off, then let the given switches override it.
    return Config(rejection_threshold=Decimal("0.05"), faults={**faults, **faults_on})


def customer_row(**changes) -> dict:
    """An accepted customer row as step 2 hands it on: Amina, with every personal column set.

    **changes overrides any column, for example customer_row(phone="+254722334455").
    """
    row = {
        "customer_id": "C00001",
        "first_name": "Amina",
        "last_name": "Wanjiru",
        "date_of_birth": "1988-04-23",
        "national_id": "23456789",
        "phone": "0712345678",
        "email": "amina.wanjiru@example.com",
        "address": "14 Ngong Road",
        "city": "Nairobi",
        "kyc_status": "verified",
        "updated_at": "2026-03-01T08:00:00",
    }
    return {**row, **changes}


def customer_rejection(**changes) -> dict:
    """A quarantine record for a rejected customer row, as step 2 writes it.

    raw_record is the original row as JSON text. **changes overrides columns of that row, so
    customer_rejection(national_id="123") is a rejected customer with a 3-digit national ID.
    """
    row = customer_row(date_of_birth="31/02/1988", **changes)  # an impossible date: invalid_date
    return {
        "source_file": "customers.csv",
        "record_id": row["customer_id"],
        "raw_record": json.dumps(row, ensure_ascii=False),
        "reason": "invalid_date",
    }


def raw_row(record: dict) -> dict:
    """The raw_record JSON of a quarantine record, read back into a dictionary."""
    return json.loads(record["raw_record"])


# ----------------------------------------------------------------------------------------
# National ID
# ----------------------------------------------------------------------------------------


@pytest.mark.unit
def test_verify_a_national_id_keeps_only_its_last_3_digits():
    """Verify an 8-digit national ID keeps its last 3 digits and the rest become stars.
    Setup | R6"""
    actual = mask_national_id("23456789")

    assert actual == "*****789", f"23456789 was masked as {actual}"


@pytest.mark.unit
@pytest.mark.parametrize("short_id", ["123", "12", "1"])
def test_verify_a_national_id_of_3_digits_or_fewer_is_masked_completely(short_id):
    """Verify a national ID of 3 digits or fewer is masked completely, so the last 3 never
    show a whole value. Setup | R6"""
    actual = mask_national_id(short_id)

    assert actual == "*" * len(short_id), f"{short_id} was masked as {actual}"


@pytest.mark.unit
@pytest.mark.parametrize("odd_id", ["234567890", "2345678A", "2345 678"])
def test_verify_a_national_id_that_is_not_8_digits_is_masked_completely(odd_id):
    """Verify a national ID that is not exactly 8 digits is masked completely. Setup | R6"""
    actual = mask_national_id(odd_id)

    assert actual == "*" * len(odd_id), f"{odd_id} was masked as {actual}"


# ----------------------------------------------------------------------------------------
# Phone
# ----------------------------------------------------------------------------------------


@pytest.mark.unit
def test_verify_a_07_phone_keeps_only_its_last_3_digits():
    """Verify a phone in 07XXXXXXXX form keeps its last 3 digits and the rest become stars.
    EX-16 | R6"""
    actual = mask_phone("0712345678")

    assert actual == "*******678", f"0712345678 was masked as {actual}"


@pytest.mark.unit
def test_verify_a_plus_254_phone_is_put_into_07_form_before_masking():
    """Verify +254722334455 becomes 0722334455 and is then masked as *******455.
    EX-18 | R6"""
    actual = mask_phone("+254722334455")

    assert actual == "*******455", f"+254722334455 was masked as {actual}"


@pytest.mark.unit
@pytest.mark.parametrize("odd_phone", ["12345", "+254122334455", "07123456789", "0712 345678"])
def test_verify_a_phone_in_neither_accepted_format_is_masked_completely(odd_phone):
    """Verify a phone that is not 07XXXXXXXX or +2547XXXXXXXX is masked completely.
    Setup | R6"""
    actual = mask_phone(odd_phone)

    assert actual == "*" * len(odd_phone), f"{odd_phone} was masked as {actual}"


# ----------------------------------------------------------------------------------------
# Email
# ----------------------------------------------------------------------------------------


@pytest.mark.unit
def test_verify_an_email_keeps_its_domain_and_masks_the_part_before_the_at_sign():
    """Verify the part of an email before @ becomes 5 stars and the domain stays.
    EX-16 | R6"""
    actual = mask_email("amina.wanjiru@example.com")

    assert actual == "*****@example.com", f"email was masked as {actual}"


@pytest.mark.unit
@pytest.mark.parametrize("local_part", ["a", "grace.m", "a.very.long.name.indeed"])
def test_verify_the_masked_part_of_an_email_is_always_5_stars(local_part):
    """Verify the masked part is 5 stars whatever the length of the original. Setup | R6"""
    actual = mask_email(f"{local_part}@example.com")

    assert actual == "*****@example.com", f"{local_part}@example.com was masked as {actual}"


@pytest.mark.unit
def test_verify_an_email_with_no_at_sign_is_masked_completely():
    """Verify an email with no @ becomes just 5 stars, so none of it shows. Setup | R6"""
    actual = mask_email("amina.wanjiru.example.com")

    assert actual == "*****", f"email was masked as {actual}"


@pytest.mark.unit
def test_verify_an_email_with_two_at_signs_hides_everything_before_the_last_one():
    """Verify with two @ signs, everything up to the last one is replaced. Setup | R6"""
    actual = mask_email("a@b@example.com")

    assert actual == "*****@example.com", f"email was masked as {actual}"


# ----------------------------------------------------------------------------------------
# Customers
# ----------------------------------------------------------------------------------------


@pytest.mark.unit
def test_verify_a_customer_row_has_its_national_id_masked():
    """Verify a customer row has national_id_masked set to the masked ID. EX-16 | R6"""
    result = mask_customers([customer_row()], config())

    assert result[0]["national_id_masked"] == "*****789", f"row: {result[0]}"


@pytest.mark.unit
def test_verify_a_customer_row_has_its_phone_masked():
    """Verify a customer row has phone_masked set to the masked phone. EX-16 | R6"""
    result = mask_customers([customer_row()], config())

    assert result[0]["phone_masked"] == "*******678", f"row: {result[0]}"


@pytest.mark.unit
def test_verify_a_customer_row_has_its_email_masked():
    """Verify a customer row has email_masked set to the masked email. EX-16 | R6"""
    result = mask_customers([customer_row()], config())

    assert result[0]["email_masked"] == "*****@example.com", f"row: {result[0]}"


@pytest.mark.unit
@pytest.mark.parametrize("raw_column", ["national_id", "phone", "email"])
def test_verify_a_customer_row_no_longer_has_the_raw_personal_columns(raw_column):
    """Verify the raw national_id, phone and email columns are not in the output row.
    Setup | R6"""
    result = mask_customers([customer_row()], config())

    assert raw_column not in result[0], f"row still has {raw_column}: {result[0]}"


@pytest.mark.unit
@pytest.mark.parametrize("never_loaded", ["date_of_birth", "address"])
def test_verify_a_customer_row_has_no_date_of_birth_or_address(never_loaded):
    """Verify date of birth and street address are not in the output row. Setup | R6"""
    result = mask_customers([customer_row()], config())

    assert never_loaded not in result[0], f"row still has {never_loaded}: {result[0]}"


@pytest.mark.unit
def test_verify_a_customers_name_is_not_masked():
    """Verify first_name and last_name are copied unchanged, as BR-17 does not cover names.
    Setup | R6"""
    result = mask_customers([customer_row()], config())

    assert (result[0]["first_name"], result[0]["last_name"]) == ("Amina", "Wanjiru")


@pytest.mark.unit
def test_verify_the_other_customer_columns_are_unchanged():
    """Verify customer_id, city, kyc_status and updated_at are copied unchanged. Setup | R6"""
    result = mask_customers([customer_row()], config())

    kept = {k: result[0][k] for k in ("customer_id", "city", "kyc_status", "updated_at")}
    assert kept == {
        "customer_id": "C00001",
        "city": "Nairobi",
        "kyc_status": "verified",
        "updated_at": "2026-03-01T08:00:00",
    }


@pytest.mark.unit
def test_verify_masking_customers_keeps_every_row_in_order():
    """Verify the output has the same customers in the same order as the input. Setup | R6"""
    rows = [customer_row(customer_id=f"C0000{n}") for n in (3, 1, 2)]

    result = mask_customers(rows, config())

    assert [row["customer_id"] for row in result] == ["C00003", "C00001", "C00002"]


@pytest.mark.unit
def test_verify_masking_customers_does_not_change_the_rows_it_is_given():
    """Verify the input row still has its raw national ID after the step has run.
    Setup | R6"""
    row = customer_row()

    mask_customers([row], config())

    assert row["national_id"] == "23456789", f"input row was changed: {row}"


@pytest.mark.unit
def test_verify_masking_the_same_customer_twice_gives_the_same_result():
    """Verify the same input gives the same masked output every time. Setup | R6"""
    first = mask_customers([customer_row()], config())

    second = mask_customers([customer_row()], config())

    assert first == second, f"first: {first}, second: {second}"


@pytest.mark.unit
def test_verify_a_customer_with_a_malformed_national_id_has_it_masked_completely():
    """Verify a customer with a 3-digit national ID gets *** in national_id_masked.
    Setup | R6"""
    result = mask_customers([customer_row(national_id="123")], config())

    assert result[0]["national_id_masked"] == "***", f"row: {result[0]}"


# ----------------------------------------------------------------------------------------
# rejected_records
# ----------------------------------------------------------------------------------------


@pytest.mark.unit
def test_verify_a_rejected_customers_raw_record_has_its_national_id_masked():
    """Verify the raw_record of a rejected customer has its national ID masked.
    Setup | R6"""
    result = mask_rejections([customer_rejection()], config())

    assert raw_row(result[0])["national_id"] == "*****789", f"record: {result[0]}"


@pytest.mark.unit
def test_verify_a_rejected_customers_raw_record_has_its_phone_masked():
    """Verify the raw_record of a rejected customer has its phone masked. Setup | R6"""
    result = mask_rejections([customer_rejection(phone="+254722334455")], config())

    assert raw_row(result[0])["phone"] == "*******455", f"record: {result[0]}"


@pytest.mark.unit
def test_verify_a_rejected_customers_raw_record_has_its_email_masked():
    """Verify the raw_record of a rejected customer has its email masked. Setup | R6"""
    result = mask_rejections([customer_rejection()], config())

    assert raw_row(result[0])["email"] == "*****@example.com", f"record: {result[0]}"


@pytest.mark.unit
@pytest.mark.parametrize("never_loaded", ["date_of_birth", "address"])
def test_verify_a_rejected_customers_raw_record_has_no_date_of_birth_or_address(never_loaded):
    """Verify date of birth and street address are removed from the raw_record text.
    Setup | R6"""
    result = mask_rejections([customer_rejection()], config())

    assert never_loaded not in raw_row(result[0]), f"record: {result[0]}"


@pytest.mark.unit
def test_verify_the_bad_date_of_birth_text_is_not_left_anywhere_in_the_raw_record():
    """Verify the rejected date of birth text 31/02/1988 is not in the raw_record at all.
    Setup | R6"""
    result = mask_rejections([customer_rejection()], config())

    assert "31/02/1988" not in result[0]["raw_record"], f"record: {result[0]}"


@pytest.mark.unit
def test_verify_a_rejected_customers_raw_record_keeps_its_name():
    """Verify the raw_record of a rejected customer keeps first_name and last_name.
    Setup | R6"""
    result = mask_rejections([customer_rejection()], config())

    row = raw_row(result[0])
    assert (row["first_name"], row["last_name"]) == ("Amina", "Wanjiru"), f"record: {result[0]}"


@pytest.mark.unit
def test_verify_masking_a_rejection_does_not_change_its_other_columns():
    """Verify source_file, record_id and reason are unchanged by masking. Setup | R6"""
    record = customer_rejection()

    result = mask_rejections([record], config())

    kept = {k: result[0][k] for k in ("source_file", "record_id", "reason")}
    assert kept == {k: record[k] for k in ("source_file", "record_id", "reason")}


@pytest.mark.unit
def test_verify_a_rejected_customer_with_malformed_values_has_them_masked_completely():
    """Verify a rejected customer with a 3-digit ID, a 5-digit phone and an email without @
    has all three masked completely in the raw_record. Setup | R6"""
    record = customer_rejection(national_id="123", phone="12345", email="no-at-sign")

    result = mask_rejections([record], config())

    row = raw_row(result[0])
    assert (row["national_id"], row["phone"], row["email"]) == ("***", "*****", "*****")


@pytest.mark.unit
def test_verify_a_rejected_transaction_record_is_passed_through_unchanged():
    """Verify the quarantine record of a transaction, which has no personal data, is not
    changed. Setup | R6"""
    record = {
        "source_file": "transactions.json",
        "record_id": "T0000001",
        "raw_record": json.dumps({"transaction_id": "T0000001", "amount": "-5"}),
        "reason": "invalid_amount",
    }

    result = mask_rejections([record], config())

    assert result == [record], f"record changed: {result}"


@pytest.mark.unit
def test_verify_masking_does_not_change_the_rejection_records_it_is_given():
    """Verify the input record still has its raw national ID after the step has run.
    Setup | R6"""
    record = customer_rejection()

    mask_rejections([record], config())

    assert raw_row(record)["national_id"] == "23456789", f"input record was changed: {record}"


# ----------------------------------------------------------------------------------------
# Fault F6
# ----------------------------------------------------------------------------------------


@pytest.mark.unit
def test_verify_with_f6_on_the_national_id_is_left_unmasked():
    """Verify with fault F6 on, the national ID is stored as it arrived. Setup | R6 | F6"""
    result = mask_customers([customer_row()], config(F6=True))

    assert result[0]["national_id_masked"] == "23456789", f"row: {result[0]}"


@pytest.mark.unit
def test_verify_with_f6_on_the_phone_is_left_unmasked():
    """Verify with fault F6 on, the phone is stored as it arrived. Setup | R6 | F6"""
    result = mask_customers([customer_row(phone="+254722334455")], config(F6=True))

    assert result[0]["phone_masked"] == "+254722334455", f"row: {result[0]}"


@pytest.mark.unit
def test_verify_with_f6_on_the_email_is_left_unmasked():
    """Verify with fault F6 on, the email is stored as it arrived. Setup | R6 | F6"""
    result = mask_customers([customer_row()], config(F6=True))

    assert result[0]["email_masked"] == "amina.wanjiru@example.com", f"row: {result[0]}"


@pytest.mark.unit
@pytest.mark.parametrize("never_loaded", ["date_of_birth", "address"])
def test_verify_with_f6_on_date_of_birth_and_address_are_still_not_loaded(never_loaded):
    """Verify with fault F6 on, date of birth and address are still removed, as F6 skips only
    the masking. Setup | R6 | F6"""
    result = mask_customers([customer_row()], config(F6=True))

    assert never_loaded not in result[0], f"row: {result[0]}"


@pytest.mark.unit
def test_verify_with_f6_on_a_rejected_customers_raw_record_is_left_unmasked():
    """Verify with fault F6 on, the raw_record keeps the national ID as it arrived.
    Setup | R6 | F6"""
    result = mask_rejections([customer_rejection()], config(F6=True))

    assert raw_row(result[0])["national_id"] == "23456789", f"record: {result[0]}"
