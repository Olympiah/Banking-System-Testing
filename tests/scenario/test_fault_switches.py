"""Fault switch runs: with each pipeline fault on, at least one test must fail (BK-077 to BK-085).

These tests test the test suite. A fault is a deliberate bug in the pipeline, switched on for one
run. Each test here starts the whole suite again in a second Python process (a "subprocess") with
one fault on, then reads the results of that run. If the other tests fail, they noticed the bug,
and the test here passes. A failure inside the subprocess is therefore the good outcome.

The nine tests skip themselves inside the subprocess. Otherwise the second run would start a third
one, and so on without end.

Each fault test takes as long as one run of the suite. For a quick run without them:
pytest --ignore=tests/scenario/test_fault_switches.py

The other half of each workbook case, "with the fault off the suite passes", is shown by the normal
pytest run passing.
"""

import ast  # reads Python source code as a tree, without running it
import os
import re
import shutil  # copies a file
import subprocess  # starts another program and waits for it
import sys
from pathlib import Path
from xml.etree import ElementTree  # reads the XML results file

import pytest

# The name of the environment variable, "KESTREL_FAULT". It is defined in tests/conftest.py, which
# pytest has already loaded as the module "conftest".
from conftest import FAULT_VARIABLE

# Every test in this file carries the "scenario" marker.
pytestmark = pytest.mark.scenario

# This file is <repo>/tests/scenario/test_fault_switches.py, so parents[2] is the repo folder.
REPO_ROOT = Path(__file__).resolve().parents[2]

# The longest one run of the suite may take, in seconds, before it is treated as stuck.
TIMEOUT_SECONDS = 600

# The folder where the detection-rate script wants a copy of each fault run's results file
# (scripts/detection_rate.py sets this variable). When it is not set, nothing is copied.
RESULTS_FOLDER_VARIABLE = "KESTREL_FAULT_RESULTS"


def map_case_ids_to_tests() -> dict[str, list[str]]:
    """Map each test case ID to the tests whose docstring names it.

    The name must not start with "test", or pytest would run this helper as a test.

    For example, {"BK-023": ["tests.dq.test_main_duplicates_and_reversals::test_verify_a_
    transaction_id_sent_twice_is_loaded_only_once"], ...}. The "module::function" text is the
    same form that failed_tests() builds from the results file, so the two can be compared.
    """
    found: dict[str, list[str]] = {}
    # rglob looks in tests/ and every folder below it for files named test_*.py.
    for path in (REPO_ROOT / "tests").rglob("test_*.py"):
        # tests/dq/test_x.py -> ("tests", "dq", "test_x") -> "tests.dq.test_x", which is how the
        # results file names a module.
        module = ".".join(path.relative_to(REPO_ROOT).with_suffix("").parts)
        # ast.parse turns the file's text into a tree; .body lists its top-level statements.
        for node in ast.parse(path.read_text(encoding="utf-8")).body:
            # Keep only the test functions.
            if isinstance(node, ast.FunctionDef) and node.name.startswith("test_"):
                docstring = ast.get_docstring(node) or ""  # "" when there is no docstring
                # \bBK-\d{3}\b matches "BK-" and exactly three digits. set() counts an ID once
                # even if one docstring writes it twice.
                for case_id in set(re.findall(r"\bBK-\d{3}\b", docstring)):
                    # setdefault creates the empty list the first time an ID is seen.
                    found.setdefault(case_id, []).append(f"{module}::{node.name}")
    return found


def failed_tests(testcases: list[ElementTree.Element]) -> set[str]:
    """The "module::function" of every test in the results that has a <failure>.

    A parametrized test appears once per set of values, as name[values]. split("[")[0] drops the
    bracket part, so the function counts as failed if any of its variants failed.
    """
    return {
        # get() reads an attribute of the <testcase> element.
        f"{case.get('classname')}::{case.get('name').split('[')[0]}"
        for case in testcases
        # find() returns None when the test case has no <failure> inside it, so it passed.
        if case.find("failure") is not None
    }


def check_fault_is_caught(
    active_fault: str | None, fault: str, named_cases: list[str], tmp_path: Path
) -> None:
    """Run the whole suite with one fault on and insist that the tests notice it.

    For example, (None, "F1", ["BK-023"], <temp folder>) runs the suite with F1 on and requires
    at least one failing test, with the test for BK-023 among the failures.
    """
    # active_fault is not None when this process is itself a fault run. Skip: starting another
    # run from here would repeat forever.
    if active_fault is not None:
        pytest.skip(f"already inside a fault run ({active_fault})")

    # Find the named tests before the slow run, so a missing tag is reported at once.
    tagged = map_case_ids_to_tests()
    # Each named ID must be on exactly one test; this collects the ones that are not.
    wrong = {c: tagged.get(c, []) for c in named_cases if len(tagged.get(c, [])) != 1}
    assert not wrong, f"each case ID must be on exactly one test, found: {wrong}"

    results_file = tmp_path / "results.xml"  # the subprocess writes its results here
    environment = os.environ.copy()  # a copy, so this process's own variables stay as they are
    environment[FAULT_VARIABLE] = fault  # conftest.py in the subprocess switches this fault on
    # PYTEST_ADDOPTS adds options to every pytest run. A -k filter there would quietly run only
    # part of the suite, so it is removed. The second argument avoids an error when it is not set.
    environment.pop("PYTEST_ADDOPTS", None)
    environment["PYTHONDONTWRITEBYTECODE"] = "1"  # do not write __pycache__ files
    command = [
        sys.executable,  # the Python running this test, so the same virtual environment
        "-m",
        "pytest",  # no test path given: the whole suite, as set in pyproject.toml
        "-q",  # short output
        "-p",
        "no:cacheprovider",  # do not write .pytest_cache
        f"--basetemp={tmp_path / 'run'}",  # the subprocess's temporary data and warehouses
        f"--junitxml={results_file}",  # write the result of every test as XML
    ]
    run = subprocess.run(
        command,
        check=False,  # do not raise on a failing run: the exit code is checked below
        cwd=REPO_ROOT,  # start in the repo folder, where pyproject.toml is
        env=environment,
        capture_output=True,  # keep what it prints instead of showing it
        text=True,  # give the output as text, not bytes
        errors="replace",  # an unreadable character becomes "?" instead of crashing this test
        timeout=TIMEOUT_SECONDS,  # raises an error, failing this test, if the run hangs
    )
    # The last 3,000 characters of what the run printed, shown when something is wrong.
    output_end = (run.stdout + run.stderr)[-3000:]

    # Save the results file as F1.xml, F2.xml and so on, before any check below can fail, so the
    # detection-rate script can still read it. exists() is False if the run never wrote one.
    results_folder = os.environ.get(RESULTS_FOLDER_VARIABLE)
    if results_folder and results_file.exists():
        shutil.copy(results_file, Path(results_folder) / f"{fault}.xml")

    # pytest's exit code: 0 all passed, 1 some tests failed, anything else means the run itself
    # went wrong (interrupted, internal error, wrong usage, no tests found). Only 1 is a catch.
    assert run.returncode == 1, (
        f"{fault}: expected exit code 1 (tests failed), got {run.returncode}\n{output_end}"
    )
    # iter("testcase") finds every <testcase> element, one per test in the run.
    testcases = list(ElementTree.parse(results_file).iter("testcase"))
    # Tests that really ran: all those without a <skipped> element inside.
    ran = [case for case in testcases if case.find("skipped") is None]
    assert ran, f"{fault}: no test ran\n{output_end}"
    # <error> means a test could not run properly, for example because the setup crashed. That
    # is a broken run, not a test noticing the fault.
    errors = [
        f"{case.get('classname')}::{case.get('name')}"
        for case in testcases
        if case.find("error") is not None
    ]
    assert not errors, f"{fault}: tests with errors: {errors}\n{output_end}"

    failures = failed_tests(testcases)
    assert failures, f"{fault}: no test failed, so the fault was not caught\n{output_end}"
    # tagged[c][0] is the one test carrying case ID c. Keep the named cases that did not fail.
    not_failed = {c: tagged[c][0] for c in named_cases if tagged[c][0] not in failures}
    assert not not_failed, (
        f"{fault}: these named tests did not fail: {not_failed}\nfailed: {sorted(failures)}"
    )

    # Shown with "pytest -rP": how many test results failed, the named cases and every function.
    failed_count = sum(1 for case in testcases if case.find("failure") is not None)
    print(f"{fault}: {failed_count} of {len(ran)} tests failed, including {named_cases}")
    for name in sorted(failures):
        print(f"  {name}")


# One test per fault. active_fault comes from conftest.py and tmp_path is built into pytest (a new
# empty folder for each test). The IDs in the list are the tests the workbook case names.


def test_verify_the_test_suite_catches_fault_f1(active_fault, tmp_path):
    """Verify the test suite catches fault F1 (skip the deduplication step).
    BK-077 | R2 | F1"""
    # BK-023: a transaction ID sent twice is loaded only once.
    check_fault_is_caught(active_fault, "F1", ["BK-023"], tmp_path)


def test_verify_the_test_suite_catches_fault_f2(active_fault, tmp_path):
    """Verify the test suite catches fault F2 (use the previous day's exchange rate).
    BK-078 | R4 | F2"""
    # BK-038: each transaction's rate equals the treasury rate for its rate date.
    check_fault_is_caught(active_fault, "F2", ["BK-038"], tmp_path)


def test_verify_the_test_suite_catches_fault_f3(active_fault, tmp_path):
    """Verify the test suite catches fault F3 (divide by the exchange rate instead of
    multiplying). BK-079 | R4 | F3"""
    # The golden conversion tests: BK-032 (weekday), BK-033 (Saturday), BK-036 (Sunday night).
    check_fault_is_caught(active_fault, "F3", ["BK-032", "BK-033", "BK-036"], tmp_path)


def test_verify_the_test_suite_catches_fault_f4(active_fault, tmp_path):
    """Verify the test suite catches fault F4 (use the utc date instead of the eat business
    date). BK-080 | R7 | F4"""
    # BK-030: every transaction posted from 21:00 to 23:59 UTC is on the next business date.
    check_fault_is_caught(active_fault, "F4", ["BK-030"], tmp_path)


def test_verify_the_test_suite_catches_fault_f5(active_fault, tmp_path):
    """Verify the test suite catches fault F5 (count reversed transactions in balances).
    BK-081 | R5 | F5"""
    # BK-053: a reversed transaction does not count towards the balance.
    check_fault_is_caught(active_fault, "F5", ["BK-053"], tmp_path)


def test_verify_the_test_suite_catches_fault_f6(active_fault, tmp_path):
    """Verify the test suite catches fault F6 (skip the masking step).
    BK-082 | R6 | F6"""
    # BK-046: no raw national ID, phone number or email in any warehouse table.
    check_fault_is_caught(active_fault, "F6", ["BK-046"], tmp_path)


def test_verify_the_test_suite_catches_fault_f7(active_fault, tmp_path):
    """Verify the test suite catches fault F7 (store amounts as floating-point numbers).
    BK-083 | R13 | F7"""
    # BK-040: half a cent is rounded up. BK-042: money and rate columns are stored as decimals.
    check_fault_is_caught(active_fault, "F7", ["BK-040", "BK-042"], tmp_path)


def test_verify_the_test_suite_catches_fault_f8(active_fault, tmp_path):
    """Verify the test suite catches fault F8 (silently drop bad rows instead of writing them to
    rejected records). BK-084 | R1 | F8"""
    # BK-067: for each source file, rows in the file = rows loaded + rows rejected.
    check_fault_is_caught(active_fault, "F8", ["BK-067"], tmp_path)


def test_verify_the_test_suite_catches_fault_f9(active_fault, tmp_path):
    """Verify the test suite catches fault F9 (overwrite a customer's address instead of keeping
    history). BK-085 | R12 | F9"""
    # BK-049: an address change creates a new customer version and keeps the old one.
    check_fault_is_caught(active_fault, "F9", ["BK-049"], tmp_path)
