"""Unit tests for step 5, KES conversion (pipeline/fx.py, BR-11, BR-12, BR-14, F2, F3, F7).

"Setup" where a test docstring has a test case ID means this test has no BK ID: no case in the
workbook (BK-001 to BK-089) matches it. It is a supporting unit test for the pipeline code.

Dates used: 2026-03-12 is a Thursday, 13 a Friday, 14 a Saturday, 15 a Sunday, 16 a Monday.
"""

from datetime import date
from decimal import Decimal

import pytest

from pipeline.config import FAULT_IDS, Config
from pipeline.fx import clean_rates, convert_to_kes, to_kes
from pipeline.result import MISSING_FX_RATE, RunError


def config(**faults_on: bool) -> Config:
    """A config with every fault off, except the ones given (for example F2=True).

    config(**faults_on) builds a Config object with every fault id in FAULT_IDS set to False.
    If you pass F2=True, only that one fault is switched on. In most tests nothing is passed,
    so the pipeline runs with no faults on. A test builds its own Config this way instead of
    reading pipeline_config.yaml, so it never depends on what is in that file.
    """
    faults = {fault_id: False for fault_id in FAULT_IDS}
    # {**faults, **faults_on}: start from all-off, then let the given switches override it.
    return Config(rejection_threshold=Decimal("0.05"), faults={**faults, **faults_on})


def rate_rows(days: list[str], **rates: str) -> list[dict]:
    """fx_rates.csv rows as read.py gives them (all text): one row per day and currency.

    rate_rows(days, **rates) builds fake rows for fx_rates.csv. For each day in the list and
    each currency (USD, EUR, GBP), it makes one dictionary with rate_date, currency and
    rate_to_kes. Every value is text, because that is how read.py hands the file to the
    pipeline; clean_rates turns the text into exact decimals.

    Defaults are USD 100.0000, EUR 140.5000, GBP 160.0000. Change one with USD="129.3668".
    Passing USD="129.0000" replaces the default USD rate for every day in the list. To give
    different days different rates, call rate_rows twice and join the lists with +.
    """
    given = {"USD": "100.0000", "EUR": "140.5000", "GBP": "160.0000", **rates}
    return [
        {"rate_date": day, "currency": currency, "rate_to_kes": rate}
        for day in days
        for currency, rate in given.items()
    ]


# Thursday to Monday of one week: Thursday, Friday and Monday have rates, the weekend does not.
# This mirrors the real file (E4): no rows for Saturday or Sunday.
WEEK = ["2026-03-12", "2026-03-13", "2026-03-16"]


def transaction(business_date: date, currency="USD", amount="100.00", **changes) -> dict:
    """A transaction row as step 4 hands it on.

    Only the columns step 5 reads are filled in: the currency, the amount (an exact Decimal,
    never a float) and the business date from step 4. **changes overrides any of them.
    """
    row = {
        "transaction_id": "T0000001",
        "currency": currency,
        "amount": Decimal(amount),
        "business_date": business_date,
    }
    return {**row, **changes}


def convert_one(row: dict, rows: list[dict] | None = None, cfg: Config | None = None) -> dict:
    """Run step 5 on one transaction and return the converted row.

    Most tests need one transaction and one answer, so this wraps the call. If no rate rows
    are given it uses the default WEEK rates, and if no config is given, no fault is on.
    """
    return convert_to_kes([row], rows or rate_rows(WEEK), cfg or config())[0]


# ----------------------------------------------------------------------------------------
# Which rate and which date
# ----------------------------------------------------------------------------------------


@pytest.mark.unit
def test_verify_a_weekday_posting_uses_that_days_rate():
    """Verify a weekday posting uses the rate of its own business date. Setup | R4"""
    rows = rate_rows(["2026-03-12"], USD="129.0000") + rate_rows(WEEK[1:], USD="130.0000")
    row = transaction(date(2026, 3, 12))

    result = convert_one(row, rows)

    assert result["fx_rate"] == Decimal("129.0000"), f"row: {result}"


@pytest.mark.unit
def test_verify_a_weekday_posting_has_its_business_date_as_fx_rate_date():
    """Verify a weekday posting has its own business date as fx_rate_date. Setup | R4"""
    result = convert_one(transaction(date(2026, 3, 12)))

    assert result["fx_rate_date"] == date(2026, 3, 12), f"row: {result}"


@pytest.mark.unit
def test_verify_a_saturday_posting_uses_fridays_rate():
    """Verify a Saturday posting uses Friday's rate. Setup | R4"""
    rows = rate_rows(["2026-03-12", "2026-03-16"], USD="129.0000") + rate_rows(
        ["2026-03-13"], USD="130.0000"
    )

    result = convert_one(transaction(date(2026, 3, 14)), rows)

    assert result["fx_rate"] == Decimal("130.0000"), f"row: {result}"


@pytest.mark.unit
def test_verify_a_sunday_posting_uses_fridays_rate():
    """Verify a Sunday posting uses Friday's rate. Setup | R4"""
    rows = rate_rows(["2026-03-12", "2026-03-16"], USD="129.0000") + rate_rows(
        ["2026-03-13"], USD="130.0000"
    )

    result = convert_one(transaction(date(2026, 3, 15)), rows)

    assert result["fx_rate"] == Decimal("130.0000"), f"row: {result}"


@pytest.mark.unit
def test_verify_a_saturday_posting_has_fridays_date_as_fx_rate_date():
    """Verify a Saturday posting has Friday's date as fx_rate_date. Setup | R4"""
    result = convert_one(transaction(date(2026, 3, 14)))

    assert result["fx_rate_date"] == date(2026, 3, 13), f"row: {result}"


@pytest.mark.unit
def test_verify_a_sunday_posting_has_fridays_date_as_fx_rate_date():
    """Verify a Sunday posting has Friday's date as fx_rate_date. Setup | R4"""
    result = convert_one(transaction(date(2026, 3, 15)))

    assert result["fx_rate_date"] == date(2026, 3, 13), f"row: {result}"


@pytest.mark.unit
def test_verify_a_kes_posting_on_a_weekend_has_fridays_date_as_fx_rate_date():
    """Verify a KES posting on a Saturday has Friday's date as fx_rate_date. Setup | R4"""
    result = convert_one(transaction(date(2026, 3, 14), currency="KES"))

    assert result["fx_rate_date"] == date(2026, 3, 13), f"row: {result}"


@pytest.mark.unit
def test_verify_a_kes_posting_has_rate_1_and_an_unchanged_amount():
    """Verify a KES posting has rate 1.0000 and amount_kes equal to its amount. Setup | R4"""
    result = convert_one(transaction(date(2026, 3, 12), currency="KES", amount="2500.50"))

    assert (result["fx_rate"], result["amount_kes"]) == (Decimal("1.0000"), Decimal("2500.50"))


@pytest.mark.unit
def test_verify_the_step_does_not_change_the_rows_it_is_given():
    """Verify the input rows have no fx columns after the step has run. Setup | R4"""
    row = transaction(date(2026, 3, 12))

    convert_to_kes([row], rate_rows(WEEK), config())

    assert "amount_kes" not in row, f"input row was changed: {row}"


# ----------------------------------------------------------------------------------------
# Rounding
# ----------------------------------------------------------------------------------------


@pytest.mark.unit
def test_verify_33_33_eur_at_140_5_is_4682_87_kes():
    """Verify 33.33 EUR at 140.5 gives 4,682.87 KES, the half cent rounded up. EX-10 | R13"""
    row = transaction(date(2026, 3, 12), currency="EUR", amount="33.33")

    result = convert_one(row, rate_rows(WEEK, EUR="140.5000"))

    assert result["amount_kes"] == Decimal("4682.87"), f"row: {result}"


@pytest.mark.unit
def test_verify_an_exact_half_cent_rounds_up():
    """Verify an amount of exactly 0.005 KES rounds up to 0.01. Setup | R13"""
    actual = to_kes(Decimal("0.01"), Decimal("0.5000"))

    assert actual == Decimal("0.01"), f"0.01 x 0.5000 gave {actual}, expected 0.01"


@pytest.mark.unit
def test_verify_just_under_a_half_cent_rounds_down():
    """Verify an amount of 0.00499 KES rounds down to 0.00. Setup | R13"""
    actual = to_kes(Decimal("0.01"), Decimal("0.4990"))

    assert actual == Decimal("0.00"), f"0.01 x 0.4990 gave {actual}, expected 0.00"


@pytest.mark.unit
def test_verify_amount_kes_has_exactly_two_decimal_places():
    """Verify amount_kes carries 2 decimal places, so a whole number shows as 10000.00.
    Setup | R13"""
    actual = to_kes(Decimal("100.00"), Decimal("100.0000"))

    assert str(actual) == "10000.00", f"100.00 x 100.0000 gave {actual}"


@pytest.mark.unit
def test_verify_rates_are_read_as_exact_decimals_with_four_places():
    """Verify a rate read from text is an exact Decimal with 4 decimal places. Setup | R13"""
    rows = [{"rate_date": "2026-03-12", "currency": "USD", "rate_to_kes": "129.37"}]

    rates = clean_rates(rows)

    assert str(rates[(date(2026, 3, 12), "USD")]) == "129.3700", f"rates: {rates}"


# ----------------------------------------------------------------------------------------
# Missing rates
# ----------------------------------------------------------------------------------------


def stopped_with(rows: list[dict], transactions: list[dict]) -> RunError:
    """Run the step and return the RunError it raises; fail if it does not stop.

    pytest.raises catches the error so the test can check its code and message. If the step
    does not raise, pytest.raises fails the test itself, so a run that should have stopped
    but carried on cannot pass.
    """
    with pytest.raises(RunError) as stopped:
        convert_to_kes(transactions, rows, config())
    return stopped.value


@pytest.mark.unit
def test_verify_a_missing_weekday_rate_stops_the_run_with_the_right_message():
    """Verify a missing USD rate on a Tuesday stops the run, naming the currency, date and
    weekday. Setup | R4 | D9"""
    days = ["2026-03-16", "2026-03-18"]  # Monday and Wednesday: Tuesday 17 is missing
    rows = rate_rows(days)
    rows.append({"rate_date": "2026-03-17", "currency": "EUR", "rate_to_kes": "140.5000"})
    rows.append({"rate_date": "2026-03-17", "currency": "GBP", "rate_to_kes": "160.0000"})

    error = stopped_with(rows, [])

    assert str(error) == "missing_fx_rate: fx_rates.csv: no USD rate for 2026-03-17 (a Tuesday)"


@pytest.mark.unit
def test_verify_a_missing_rate_stops_the_run_with_code_missing_fx_rate():
    """Verify a missing weekday rate stops the run with the code missing_fx_rate. Setup | R4"""
    rows = rate_rows(["2026-03-16", "2026-03-18"])

    error = stopped_with(rows, [])

    assert error.code == MISSING_FX_RATE, f"code: {error.code}"


@pytest.mark.unit
def test_verify_a_gap_in_the_middle_of_the_file_is_found_without_a_transaction_on_that_day():
    """Verify a missing EUR rate on a Wednesday is found even if no transaction falls on that
    day. Setup | R4"""
    rows = rate_rows(["2026-03-16", "2026-03-17", "2026-03-18", "2026-03-19"])
    rows.remove({"rate_date": "2026-03-18", "currency": "EUR", "rate_to_kes": "140.5000"})
    row = transaction(date(2026, 3, 16))

    error = stopped_with(rows, [row])

    assert str(error) == "missing_fx_rate: fx_rates.csv: no EUR rate for 2026-03-18 (a Wednesday)"


@pytest.mark.unit
def test_verify_with_several_gaps_the_earliest_date_is_reported():
    """Verify when two dates have a gap, the earlier date is the one reported. Setup | R4"""
    rows = rate_rows(["2026-03-16", "2026-03-17", "2026-03-18", "2026-03-19", "2026-03-20"])
    rows.remove({"rate_date": "2026-03-19", "currency": "USD", "rate_to_kes": "100.0000"})
    rows.remove({"rate_date": "2026-03-17", "currency": "GBP", "rate_to_kes": "160.0000"})

    error = stopped_with(rows, [])

    assert str(error) == "missing_fx_rate: fx_rates.csv: no GBP rate for 2026-03-17 (a Tuesday)"


@pytest.mark.unit
def test_verify_with_several_gaps_on_one_date_usd_is_reported_before_eur_and_gbp():
    """Verify when one date has gaps for all three currencies, USD is the one reported.
    Setup | R4"""
    rows = rate_rows(["2026-03-16", "2026-03-18"])

    error = stopped_with(rows, [])

    assert str(error) == "missing_fx_rate: fx_rates.csv: no USD rate for 2026-03-17 (a Tuesday)"


@pytest.mark.unit
def test_verify_a_transaction_on_a_date_after_the_last_rate_stops_the_run():
    """Verify a USD transaction dated after the last rate in the file stops the run.
    Setup | R4"""
    row = transaction(date(2026, 3, 17))

    error = stopped_with(rate_rows(WEEK), [row])

    assert str(error) == "missing_fx_rate: fx_rates.csv: no USD rate for 2026-03-17 (a Tuesday)"


@pytest.mark.unit
def test_verify_a_weekend_transaction_whose_friday_has_no_rate_stops_the_run():
    """Verify a Sunday USD transaction stops the run when Friday's rate is missing, and the
    message names the Friday. Setup | R4"""
    rows = rate_rows(["2026-03-12", "2026-03-16"])
    row = transaction(date(2026, 3, 15))

    error = stopped_with(rows, [row])

    assert str(error) == "missing_fx_rate: fx_rates.csv: no USD rate for 2026-03-13 (a Friday)"


@pytest.mark.unit
def test_verify_a_weekend_gap_in_the_file_does_not_stop_the_run():
    """Verify the missing Saturday and Sunday rates do not stop the run. Setup | R4 | E4"""
    result = convert_to_kes([transaction(date(2026, 3, 12))], rate_rows(WEEK), config())

    assert len(result) == 1, f"result: {result}"


@pytest.mark.unit
def test_verify_a_kes_transaction_on_a_date_without_rates_does_not_stop_the_run():
    """Verify a KES transaction needs no rate, so a date outside the file does not stop the
    run. Setup | R4"""
    result = convert_to_kes(
        [transaction(date(2026, 4, 1), currency="KES")], rate_rows(WEEK), config()
    )

    assert result[0]["fx_rate"] == Decimal("1.0000"), f"result: {result}"


# ----------------------------------------------------------------------------------------
# Faults
# ----------------------------------------------------------------------------------------


@pytest.mark.unit
def test_verify_with_f2_on_the_rate_comes_from_the_previous_weekday():
    """Verify with fault F2 on, a Friday posting gets Thursday's rate. Setup | R4 | F2"""
    rows = rate_rows(["2026-03-12"], USD="129.0000") + rate_rows(["2026-03-13", "2026-03-16"])

    result = convert_one(transaction(date(2026, 3, 13)), rows, config(F2=True))

    assert result["fx_rate"] == Decimal("129.0000"), f"row: {result}"


@pytest.mark.unit
def test_verify_with_f2_on_fx_rate_date_still_shows_the_correct_date():
    """Verify with fault F2 on, fx_rate_date is still the correct date, so the wrong rate is
    hidden. Setup | R4 | F2"""
    result = convert_one(transaction(date(2026, 3, 13)), cfg=config(F2=True))

    assert result["fx_rate_date"] == date(2026, 3, 13), f"row: {result}"


@pytest.mark.unit
def test_verify_with_f2_on_a_monday_posting_gets_fridays_rate():
    """Verify with fault F2 on, a Monday posting gets Friday's rate, the previous weekday.
    Setup | R4 | F2"""
    rows = rate_rows(["2026-03-12", "2026-03-16"]) + rate_rows(["2026-03-13"], USD="130.0000")

    result = convert_one(transaction(date(2026, 3, 16)), rows, config(F2=True))

    assert result["fx_rate"] == Decimal("130.0000"), f"row: {result}"


@pytest.mark.unit
def test_verify_with_f2_on_a_posting_on_the_first_date_uses_that_dates_own_rate():
    """Verify with fault F2 on, a posting on the first date in the file uses that date's own
    rate, as there is no earlier row. Setup | R4 | F2"""
    rows = rate_rows(["2026-03-12"], USD="129.0000") + rate_rows(["2026-03-13", "2026-03-16"])

    result = convert_one(transaction(date(2026, 3, 12)), rows, config(F2=True))

    assert result["fx_rate"] == Decimal("129.0000"), f"row: {result}"


@pytest.mark.unit
def test_verify_with_f2_on_a_kes_posting_is_unaffected():
    """Verify with fault F2 on, a KES posting still has rate 1.0000. Setup | R4 | F2"""
    result = convert_one(transaction(date(2026, 3, 13), currency="KES"), cfg=config(F2=True))

    assert result["fx_rate"] == Decimal("1.0000"), f"row: {result}"


@pytest.mark.unit
def test_verify_with_f3_on_the_amount_is_divided_by_the_rate():
    """Verify with fault F3 on, 100.00 USD at 125.0000 gives 0.80 KES instead of 12,500.00.
    Setup | R4 | F3"""
    rows = rate_rows(WEEK, USD="125.0000")

    result = convert_one(transaction(date(2026, 3, 12)), rows, config(F3=True))

    assert result["amount_kes"] == Decimal("0.80"), f"row: {result}"


@pytest.mark.unit
def test_verify_with_f3_on_the_division_is_rounded_half_up_to_two_places():
    """Verify with fault F3 on, the division result is rounded to 2 places like a product.
    100.00 USD at 300.0000 is 0.33333 and gives 0.33. Setup | R4 | F3"""
    rows = rate_rows(WEEK, USD="300.0000")

    result = convert_one(transaction(date(2026, 3, 12)), rows, config(F3=True))

    assert result["amount_kes"] == Decimal("0.33"), f"row: {result}"


@pytest.mark.unit
def test_verify_with_f3_on_the_rate_and_date_are_unchanged():
    """Verify with fault F3 on, fx_rate and fx_rate_date are still correct, only the amount
    is wrong. Setup | R4 | F3"""
    result = convert_one(transaction(date(2026, 3, 12)), cfg=config(F3=True))

    assert (result["fx_rate"], result["fx_rate_date"]) == (Decimal("100.0000"), date(2026, 3, 12))


# ----------------------------------------------------------------------------------------
# F7: the conversion in floating point
# ----------------------------------------------------------------------------------------


def eur_row() -> dict:
    """The EX-10 transaction: 33.33 EUR on Thursday 12 March (rate 140.5000 in the tests)."""
    return transaction(date(2026, 3, 12), currency="EUR", amount="33.33")


@pytest.mark.unit
def test_verify_with_f7_on_33_33_eur_at_140_5_is_4682_86_kes():
    """Verify with fault F7 on, 33.33 EUR at 140.5 gives 4,682.86 KES, one cent less than the
    correct 4,682.87, because the float product sits just under the half. EX-10 | R13 | F7"""
    # float(33.33) * float(140.5) is 4682.865 held a hair below the half, so round() goes down.
    result = convert_one(eur_row(), rate_rows(WEEK, EUR="140.5000"), config(F7=True))

    assert result["amount_kes"] == 4682.86, f"row: {result}"


@pytest.mark.unit
def test_verify_with_f7_on_amount_kes_is_a_float():
    """Verify with fault F7 on, amount_kes is a float, not a Decimal. Setup | R13 | F7"""
    result = convert_one(eur_row(), rate_rows(WEEK, EUR="140.5000"), config(F7=True))

    assert isinstance(result["amount_kes"], float), f"row: {result}"


@pytest.mark.unit
def test_verify_with_f7_on_a_kes_amount_keeps_its_value():
    """Verify with fault F7 on, 12.35 KES at rate 1.0000 is still 12.35. Setup | R13 | F7"""
    row = transaction(date(2026, 3, 12), currency="KES", amount="12.35")

    result = convert_one(row, cfg=config(F7=True))

    assert result["amount_kes"] == 12.35, f"row: {result}"


@pytest.mark.unit
def test_verify_with_f7_on_the_rate_and_date_are_unchanged():
    """Verify with fault F7 on, fx_rate is still the exact Decimal 140.5000 and fx_rate_date is
    still correct. Setup | R13 | F7"""
    result = convert_one(eur_row(), rate_rows(WEEK, EUR="140.5000"), config(F7=True))

    assert (result["fx_rate"], result["fx_rate_date"]) == (Decimal("140.5000"), date(2026, 3, 12))


@pytest.mark.unit
def test_verify_with_f7_on_the_amount_stays_an_exact_decimal():
    """Verify with fault F7 on, the amount itself is untouched in step 5: still Decimal 33.33,
    the float only appears at load. Setup | R13 | F7"""
    result = convert_one(eur_row(), rate_rows(WEEK, EUR="140.5000"), config(F7=True))

    assert result["amount"] == Decimal("33.33") and isinstance(result["amount"], Decimal)


@pytest.mark.unit
def test_verify_with_f7_off_amount_kes_is_a_decimal():
    """Verify with F7 off, amount_kes is an exact Decimal, 4682.87 as before. EX-10 | R13"""
    result = convert_one(eur_row(), rate_rows(WEEK, EUR="140.5000"))

    assert isinstance(result["amount_kes"], Decimal), f"row: {result}"
