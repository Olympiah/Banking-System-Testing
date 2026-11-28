"""Detection rate: how many of the 22 planted problems the test suite catches.

Run from the repo folder, in one of two ways:
- python -m scripts.detection_rate
  runs the whole suite once, then judges the results.
- python -m scripts.detection_rate --results <folder>
  read-only mode: runs no tests, and judges the results files that are already in <folder>.

The 22 are the 13 data defects (D1 to D13) and the 9 pipeline faults (F1 to F9).
- A data defect is caught when every test case tagged with it passes in the normal run: the
  pipeline handled the planted bad data correctly.
- A pipeline fault is caught when at least one test fails while that fault is switched on, with
  no test errors. The nine fault runs happen inside the fault switch tests (BK-077 to BK-085);
  this script does not repeat them. It asks those tests to save each run's results file.

Which tests belong to which defect or fault is read from the tag at the end of each test
function's docstring, for example "BK-023 | R2 | D1" (test case ID, risk, defect or fault). Only
tags that start with a BK test case ID count: tests tagged Setup (or EX-) are supporting tests,
not test cases.

The script has two parts, so a CI workflow can run pytest itself and only use the second part
(read-only mode):
1. run_suite runs the whole test suite once and leaves the results files in a folder.
2. judge_run and the functions it calls read those files and decide what is caught.

The result is printed and written to reports/detection-rate.md (the reports folder is ignored by
git). Exit code: 0 when all 22 are caught, 1 when some are missed, 2 when the measurement cannot
be trusted (a tag problem, a missing results file, or a test failing in the normal run).
"""

import argparse  # reads the options typed after the command, such as --results
import ast  # reads Python source code as a tree, without running it
import os
import re
import subprocess  # starts another program and waits for it
import sys
import tempfile
from collections import Counter
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from xml.etree import ElementTree  # reads the XML results files

# This file is <repo>/scripts/detection_rate.py, so parents[1] is the repo folder.
REPO_ROOT = Path(__file__).resolve().parents[1]
REPORT_FILE = REPO_ROOT / "reports" / "detection-rate.md"

# The name of the environment variable that tells the fault switch tests where to save each fault
# run's results file. It must match RESULTS_FOLDER_VARIABLE in
# tests/scenario/test_fault_switches.py (a unit test checks this).
RESULTS_FOLDER_VARIABLE = "KESTREL_FAULT_RESULTS"
# These two are set by the tests in conftest.py and by pytest itself, and must not leak into the
# normal run: KESTREL_FAULT would switch a fault on, and PYTEST_ADDOPTS (for example a -k filter)
# could quietly run only part of the suite.
VARIABLES_TO_REMOVE = ("KESTREL_FAULT", "PYTEST_ADDOPTS")
NORMAL_RESULTS_FILE = "normal.xml"  # the normal run's results; the fault runs are F1.xml and so on
RUN_TIMEOUT_SECONDS = 1800  # the longest the whole suite may take before it is treated as stuck

# ----------------------------------------------------------------------------------------
# The 22 planted problems, typed by hand from docs/05-defect-catalogue.md
# ----------------------------------------------------------------------------------------

# Data defects: ID -> what is planted.
DEFECTS = {
    "D1": "The same transaction ID sent twice",
    "D2": "A transaction for an account that does not exist",
    "D3": "An account whose customer does not exist",
    "D4": "A transaction dated after its account was closed",
    "D5": "A transaction dated before its account was opened",
    "D6": "Negative and zero amounts",
    "D7": "Invalid currency codes (KSH and US$)",
    "D8": "An unknown transaction type (refund)",
    "D9": "One currency's exchange rate missing on a weekday",
    "D10": "Amounts as text and dates of birth in mixed formats",
    "D11": "A renamed column in transactions.json",
    "D12": "A transfer debit with no matching credit",
    "D13": "More than 5% of a file's rows bad",
}

# Pipeline faults: ID -> (what the fault does, the test case that runs the suite with it on).
FAULTS = {
    "F1": ("Skip the deduplication step", "BK-077"),
    "F2": ("Use the previous day's exchange rate", "BK-078"),
    "F3": ("Divide by the exchange rate instead of multiplying", "BK-079"),
    "F4": ("Use the UTC date instead of the EAT business date", "BK-080"),
    "F5": ("Count reversed transactions in balances", "BK-081"),
    "F6": ("Skip the masking step", "BK-082"),
    "F7": ("Store amounts as floating-point numbers", "BK-083"),
    "F8": ("Silently drop bad rows instead of writing rejected_records", "BK-084"),
    "F9": ("Overwrite a customer's address instead of keeping history", "BK-085"),
}

# Edge cases are valid data, not planted problems, so they are never counted. They may still
# appear in a docstring tag, so they are known IDs.
EDGE_CASES = ("E1", "E2", "E3", "E4", "E5")

# Every ID that may appear in the defect or fault part of a tag ("none" means no ID).
KNOWN_IDS = {*DEFECTS, *FAULTS, *EDGE_CASES, "none"}

# The automated test cases are BK-001 to BK-085. BK-086 to BK-089 are manual, so no test has them.
FIRST_CASE = 1
LAST_CASE = 85


# ----------------------------------------------------------------------------------------
# Reading the tags from the test files
# ----------------------------------------------------------------------------------------


@dataclass(frozen=True)  # frozen: a tag cannot be changed after it is read
class Tag:
    """The tag of one test case: which test function, its BK ID and its defect or fault IDs."""

    test: str  # "module::function", the same form read_results uses
    case: str  # for example "BK-023"
    ids: tuple[str, ...]  # for example ("D1",), or ("D4", "D5"), or () when the tag says none


# The tag at the very end of a docstring: a test case ID, a risk, and an optional defect or fault
# part, separated by "|". Examples: "BK-023 | R2 | D1", "Setup | R8 | D6", "Setup | none | none",
# "BK-026 | R7 | E1", "EX-41 to EX-48 | R1". Anchored to the end ($), so text earlier in the
# docstring that mentions a BK ID is not mistaken for the tag. The last part may only be "none" or
# IDs such as "D4" or "D4, D5" (a letter and digits), so trailing text cannot be swallowed by it.
# An ID that is not known, such as D14, still matches here and is reported by check_case_ids.
TAG_AT_END = re.compile(
    r"\b(BK-\d{3}|Setup|EX-[^|]*?)\s*\|\s*(none|R\d+(?:, R\d+)*)"
    r"(?:\s*\|\s*(none|[A-Z]\d+(?:, [A-Z]\d+)*))?\s*$"
)


def parse_tag(docstring: str) -> tuple[str, tuple[str, ...]] | None:
    """Read the tag at the end of a docstring. Returns (first part, IDs), or None if there is none.

    For "... BK-015 | R11 | D4, D5" it returns ("BK-015", ("D4", "D5")). For "... Setup | R2 | F1"
    it returns ("Setup", ("F1",)). The IDs are () when the defect part is "none" or missing.
    """
    # " ".join(text.split()) turns every run of spaces and line breaks into one space, so a tag
    # that wraps onto a second line reads like one line.
    flat = " ".join(docstring.split())
    match = TAG_AT_END.search(flat)
    if match is None:
        return None
    first, _risk, id_part = match.groups()  # _risk is not needed here
    if id_part is None or id_part == "none":
        return first, ()
    # "D4, D5" -> ["D4", "D5"]; strip() removes the space after the comma.
    return first, tuple(part.strip() for part in id_part.split(","))


def read_tags(tests_dir: Path, base_dir: Path) -> list[Tag]:
    """Read the tag of every BK test case in the test files under tests_dir.

    Only test functions are read (functions whose name starts with test_), never module
    docstrings. Tests whose tag starts with Setup or EX- are not test cases and are left out.
    base_dir is the folder the module names are counted from: a file base_dir/tests/dq/test_x.py
    becomes "tests.dq.test_x".
    """
    tags = []
    # rglob looks in tests_dir and every folder below it. sorted() gives the same order each time.
    for path in sorted(tests_dir.rglob("test_*.py")):
        # tests/dq/test_x.py -> ("tests", "dq", "test_x") -> "tests.dq.test_x", which is how the
        # results file names a module.
        module = ".".join(path.relative_to(base_dir).with_suffix("").parts)
        # ast.parse turns the file's text into a tree; .body lists its top-level statements.
        for node in ast.parse(path.read_text(encoding="utf-8")).body:
            if not (isinstance(node, ast.FunctionDef) and node.name.startswith("test_")):
                continue  # not a test function
            parsed = parse_tag(ast.get_docstring(node) or "")  # "" when there is no docstring
            if parsed is not None and parsed[0].startswith("BK-"):
                tags.append(Tag(f"{module}::{node.name}", parsed[0], parsed[1]))
    return tags


def check_case_ids(tags: list[Tag]) -> list[str]:
    """Find problems in the tags. An empty list means the tags can be trusted.

    Checks that BK-001 to BK-085 each appear on exactly one test, that no other BK ID is used,
    that every ID in a tag is known, and that each of the 22 planted problems has a test.
    """
    problems = []
    how_often = Counter(tag.case for tag in tags)  # for example {"BK-023": 1, ...}; missing is 0
    wanted = [f"BK-{number:03d}" for number in range(FIRST_CASE, LAST_CASE + 1)]  # :03d -> 001
    for case in wanted:
        if how_often[case] != 1:
            problems.append(f"{case} is on {how_often[case]} tests, expected exactly 1")
    for case in sorted(set(how_often) - set(wanted)):
        problems.append(f"{case} is on a test, but only BK-001 to BK-085 are automated")
    for tag in tags:
        for planted_id in tag.ids:
            if planted_id not in KNOWN_IDS:
                problems.append(f"{tag.case} has the unknown ID {planted_id} in its tag")
    tagged_ids = {planted_id for tag in tags for planted_id in tag.ids}  # every ID on any test
    for planted_id in (*DEFECTS, *FAULTS):
        if planted_id not in tagged_ids:
            problems.append(f"{planted_id} has no test case")
    return problems


# ----------------------------------------------------------------------------------------
# Reading the results files
# ----------------------------------------------------------------------------------------

# From worst to best. When a test function has several results (a parametrized test has one per
# set of values), the worst one is the result of the function.
STATUS_ORDER = ("error", "failed", "skipped", "passed")


@dataclass(frozen=True)
class RunResults:
    """What one pytest run reported."""

    statuses: dict[str, str]  # "module::function" -> error, failed, skipped or passed
    ran: int  # test results that ran (every one that was not skipped)
    failures: int  # test results with a <failure>: a test noticed something wrong
    errors: int  # test results with an <error>: a test could not run properly


def read_results(path: Path) -> RunResults | None:
    """Read a JUnit XML results file. Returns None when the file is missing or unreadable."""
    try:
        root = ElementTree.parse(path).getroot()
    except (FileNotFoundError, ElementTree.ParseError):
        return None
    statuses: dict[str, str] = {}
    ran = failures = errors = 0
    for case in root.iter("testcase"):  # one <testcase> element per test result
        # classname is the module ("tests.dq.test_x"); name is the function, with [values] after
        # it for a parametrized test. split("[")[0] drops that part.
        function = f"{case.get('classname')}::{case.get('name').split('[')[0]}"
        # find() returns None when the element is not inside the test case.
        if case.find("error") is not None:
            status = "error"
            errors += 1
        elif case.find("failure") is not None:
            status = "failed"
            failures += 1
        elif case.find("skipped") is not None:
            status = "skipped"
        else:
            status = "passed"
        if status != "skipped":
            ran += 1
        # Keep the worst of the results seen so far for this function.
        previous = statuses.get(function, status)
        statuses[function] = min(previous, status, key=STATUS_ORDER.index)
    return RunResults(statuses, ran, failures, errors)


# ----------------------------------------------------------------------------------------
# Deciding what is caught
# ----------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Verdict:
    """The decision for one planted problem."""

    planted_id: str  # for example "D1" or "F3"
    caught: bool
    detail: str  # the evidence, in plain words


def defect_caught(defect: str, tags: list[Tag], normal: RunResults) -> Verdict:
    """A data defect is caught when every test case tagged with it passed in the normal run.

    A test that failed, had an error, was skipped or is not in the results at all counts as not
    passed, so a test that did not run can never make a defect look caught. A tag with several
    IDs, such as "D4, D5", counts for each of them.
    """
    mine = [tag for tag in tags if defect in tag.ids]  # the test cases of this defect
    if not mine:
        return Verdict(defect, False, "no test case is tagged with it")
    # Look up each test's result; None means the test is not in the results file. sorted() puts
    # the cases in ID order, so the evidence reads the same whatever the order of the files.
    results = {
        tag.case: normal.statuses.get(tag.test) for tag in sorted(mine, key=lambda t: t.case)
    }
    passed = [case for case, status in results.items() if status == "passed"]
    not_passed = [
        f"{case} {status or 'not in the results'}"
        for case, status in results.items()
        if status != "passed"
    ]
    # For example "BK-024 failed; BK-023, BK-068 passed", or "BK-023, BK-024 passed".
    detail = "; ".join(
        part
        for part in (", ".join(not_passed), f"{', '.join(passed)} passed" if passed else "")
        if part  # leave out the part that is empty
    )
    return Verdict(defect, not not_passed, detail)


def fault_caught(
    fault: str, tags: list[Tag], normal: RunResults, inner: RunResults | None
) -> Verdict:
    """A fault is caught when the fault run had at least one failure and no errors.

    `inner` is the results of the run with the fault switched on (None if its file is missing).
    The XML does not hold pytest's exit code, so the fault's test case (for example BK-077) must
    also have passed in the normal run: it passes only when that run ended with exit code 1 and
    the named tests failed.
    """
    checker = FAULTS[fault][1]  # for example "BK-077"
    checker_tests = [tag.test for tag in tags if tag.case == checker]
    if len(checker_tests) != 1:
        return Verdict(fault, False, f"{checker} is not on exactly one test")
    checker_status = normal.statuses.get(checker_tests[0])  # None: not in the results
    if checker_status != "passed":
        return Verdict(fault, False, f"{checker} {checker_status or 'not in the results'}")
    if inner is None:
        return Verdict(fault, False, "no results file for the fault run")
    if inner.ran == 0:
        return Verdict(fault, False, "no test ran in the fault run")
    if inner.errors:
        return Verdict(fault, False, f"{inner.errors} tests had errors in the fault run")
    if inner.failures == 0:
        return Verdict(fault, False, "no test failed in the fault run")
    # The BK test cases among the failures, for the evidence. A function that is not a BK test
    # case is counted as "other".
    case_of = {tag.test: tag.case for tag in tags}
    failed = [function for function, status in inner.statuses.items() if status == "failed"]
    cases = sorted(case_of[function] for function in failed if function in case_of)
    other = len(failed) - len(cases)
    detail = f"{inner.failures} tests failed, none with errors; failing: {', '.join(cases)}"
    if other:
        detail += f" and {other} other tests"
    return Verdict(fault, True, f"{detail}; {checker} passed")


def baseline_problems(normal: RunResults) -> list[str]:
    """List every test that failed or had an error in the normal run (no fault switched on).

    A broken normal run means the rate cannot be trusted, so each of these is a problem.
    """
    return [
        f"{function} {status} in the normal run"
        for function, status in sorted(normal.statuses.items())
        if status in ("failed", "error")
    ]


def judge_run(
    results_folder: Path, tags: list[Tag]
) -> tuple[list[Verdict], list[Verdict], list[str]]:
    """Read the results files in results_folder and decide all 22.

    The folder holds normal.xml and F1.xml to F9.xml. Returns (data defect verdicts, fault
    verdicts, problems). This is the part a CI workflow can use after running pytest itself.
    """
    problems = []
    normal = read_results(results_folder / NORMAL_RESULTS_FILE)
    if normal is None:
        problems.append(f"{NORMAL_RESULTS_FILE} is missing or unreadable")
        normal = RunResults({}, 0, 0, 0)  # empty, so nothing counts as passed
    problems += baseline_problems(normal)
    defects = [defect_caught(defect, tags, normal) for defect in DEFECTS]
    faults = [
        fault_caught(fault, tags, normal, read_results(results_folder / f"{fault}.xml"))
        for fault in FAULTS
    ]
    return defects, faults, problems


# ----------------------------------------------------------------------------------------
# Running the suite
# ----------------------------------------------------------------------------------------


def run_suite(results_folder: Path) -> str:
    """Run the whole test suite once, with no fault on, and leave the results files in the folder.

    The normal run's results go to normal.xml. The fault switch tests inside the run save each
    fault run's results as F1.xml to F9.xml in the same folder. Returns the end of what pytest
    printed, to show when something went wrong.
    """
    environment = os.environ.copy()  # a copy, so this process's own variables stay as they are
    for name in VARIABLES_TO_REMOVE:
        environment.pop(name, None)  # None: no error if the variable is not set
    environment[RESULTS_FOLDER_VARIABLE] = str(results_folder)  # where the fault runs save files
    environment["PYTHONDONTWRITEBYTECODE"] = "1"  # do not write __pycache__ files
    command = [
        sys.executable,  # the Python running this script, so the same virtual environment
        "-m",
        "pytest",  # no test path given: the whole suite, as set in pyproject.toml
        "-q",
        "-p",
        "no:cacheprovider",  # do not write .pytest_cache
        f"--basetemp={results_folder / 'run'}",  # the run's temporary data, inside the folder
        f"--junitxml={results_folder / NORMAL_RESULTS_FILE}",
    ]
    run = subprocess.run(
        command,
        check=False,  # a failing test is not an error here; the results file is what counts
        cwd=REPO_ROOT,
        env=environment,
        capture_output=True,
        text=True,
        errors="replace",  # an unreadable character becomes "?" instead of crashing
        timeout=RUN_TIMEOUT_SECONDS,
    )
    return (run.stdout + run.stderr)[-3000:]  # the last 3,000 characters


# ----------------------------------------------------------------------------------------
# The report
# ----------------------------------------------------------------------------------------


def rate_text(caught: int, total: int) -> str:
    """The rate as a percentage with one decimal, rounded half up. For example 20 of 22 -> 90.9%."""
    # Decimal, not float, so the rounding is exact.
    rate = (Decimal(caught) * 100 / Decimal(total)).quantize(Decimal("0.1"), ROUND_HALF_UP)
    return f"{rate}%"


def build_report(defects: list[Verdict], faults: list[Verdict], problems: list[str]) -> str:
    """The report as Markdown text. It is printed and written to reports/detection-rate.md."""
    verdicts = defects + faults
    caught = sum(1 for verdict in verdicts if verdict.caught)  # True counts as 1
    lines = [
        "# Detection rate",
        "",
        f"Caught {caught} of {len(verdicts)} planted problems: {rate_text(caught, len(verdicts))}.",
    ]
    if problems:
        lines += ["", "**The measurement cannot be trusted: see the problems below.**"]
    for title, group, names in (
        ("Data defects (D1 to D13)", defects, DEFECTS),
        ("Pipeline faults (F1 to F9)", faults, {key: value[0] for key, value in FAULTS.items()}),
    ):
        lines += [
            "",
            f"## {title}",
            "",
            "| ID | Problem | Result | Evidence |",
            "|---|---|---|---|",
        ]
        for verdict in group:
            result = "caught" if verdict.caught else "MISSED"
            lines.append(
                f"| {verdict.planted_id} | {names[verdict.planted_id]} | {result} | {verdict.detail} |"
            )
    lines += ["", "## Problems", ""]
    lines += [f"- {problem}" for problem in problems] if problems else ["None."]
    return "\n".join(lines) + "\n"


def exit_code(verdicts: list[Verdict], problems: list[str]) -> int:
    """2 if the measurement cannot be trusted, else 1 if something was missed, else 0."""
    if problems:
        return 2
    if any(not verdict.caught for verdict in verdicts):
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    """Read the tags, get the results, decide the 22, and write and print the report.

    argv holds the options typed after the command. For example, ["--results", "results"] judges
    the files already in the folder "results" without running any test, and [] runs the suite
    first. None (the normal command line) makes argparse read the real options itself.
    """
    parser = argparse.ArgumentParser(description="Work out the detection rate.")
    parser.add_argument(
        "--results",
        type=Path,  # the text typed after --results is turned into a Path
        help="read-only mode: judge the results files in this folder and run no tests",
    )
    args = parser.parse_args(argv)  # args.results is None when --results was not typed

    tags = read_tags(REPO_ROOT / "tests", REPO_ROOT)
    problems = check_case_ids(tags)
    if problems:
        # Bad tags make the result meaningless, so stop before anything is run or read.
        print("The test tags have problems, so nothing was judged:")
        print("\n".join(f"- {problem}" for problem in problems))
        return 2

    if args.results is not None:
        # Read-only mode: someone else (the CI workflow) has run pytest. The folder is only read,
        # never created or deleted. A missing folder or normal.xml ends in exit code 2.
        print(f"Reading the results files in {args.results}. No tests are run.")
        defects, faults, problems = judge_run(args.results, tags)
    else:
        print("Running the whole suite once, fault runs included. This takes about 4 minutes.")
        # The folder is deleted when the with block ends. It is in the system temp folder, not in
        # the repo, so nothing is left behind.
        with tempfile.TemporaryDirectory(prefix="kestrel-detection-") as folder_name:
            folder = Path(folder_name)
            try:
                output_end = run_suite(folder)
            except subprocess.TimeoutExpired:
                print(f"The suite did not finish within {RUN_TIMEOUT_SECONDS} seconds.")
                return 2
            if not (folder / NORMAL_RESULTS_FILE).exists():
                print(output_end)  # pytest did not finish: show what it printed
            defects, faults, problems = judge_run(folder, tags)

    # From here on both ways are the same.
    report = build_report(defects, faults, problems)
    REPORT_FILE.parent.mkdir(exist_ok=True)  # a fresh clone has no reports folder
    REPORT_FILE.write_text(report, encoding="utf-8", newline="\n")
    print(report)
    return exit_code(defects + faults, problems)


if __name__ == "__main__":
    sys.exit(main())
