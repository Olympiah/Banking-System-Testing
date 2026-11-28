"""Unit tests for the detection-rate script (scripts/detection_rate.py).

The script measures the test suite, so it is tested too. Every test uses small made-up tags and
results files in a temporary folder. Nothing here runs the real suite or needs the network.

"Setup" where a test docstring has a test case ID means this test has no BK ID: no case in the
workbook (BK-001 to BK-089) matches it. It is a supporting unit test for the script.
"""

from pathlib import Path

import pytest

from scripts import detection_rate
from scripts.detection_rate import (
    RunResults,
    Tag,
    Verdict,
    baseline_problems,
    build_report,
    check_case_ids,
    defect_caught,
    exit_code,
    fault_caught,
    judge_run,
    parse_tag,
    rate_text,
    read_results,
    read_tags,
)

# ----------------------------------------------------------------------------------------
# Handmade inputs
# ----------------------------------------------------------------------------------------


def write_results(path: Path, cases: list[tuple[str, str, str]]) -> None:
    """Write a JUnit XML file from (module, function name, outcome) triples.

    The outcome is "passed", "failure", "error" or "skipped": the name of the element pytest puts
    inside the <testcase>, or none for a passing test. For example
    ("tests.m", "test_a", "failure") writes <testcase classname="tests.m" name="test_a"><failure/>
    </testcase>.
    """
    parts = ['<?xml version="1.0" encoding="utf-8"?><testsuites><testsuite>']
    for module, name, outcome in cases:
        inside = "" if outcome == "passed" else f"<{outcome}/>"  # <failure/>, <error/>, <skipped/>
        parts.append(f'<testcase classname="{module}" name="{name}">{inside}</testcase>')
    parts.append("</testsuite></testsuites>")
    path.write_text("".join(parts), encoding="utf-8")


def results_of(statuses: dict[str, str]) -> RunResults:
    """A RunResults built from "module::function" -> status, with the counts worked out."""
    return RunResults(
        statuses=statuses,
        ran=sum(1 for status in statuses.values() if status != "skipped"),
        failures=sum(1 for status in statuses.values() if status == "failed"),
        errors=sum(1 for status in statuses.values() if status == "error"),
    )


def complete_tags() -> list[Tag]:
    """Tags for BK-001 to BK-085 that pass every check.

    BK-001 to BK-013 carry D1 to D13, BK-077 to BK-085 carry F1 to F9, and the rest carry no ID.
    """
    ids_of = {number: (f"D{number}",) for number in range(1, 14)}  # BK-001 -> ("D1",) and so on
    ids_of |= {76 + number: (f"F{number}",) for number in range(1, 10)}  # BK-077 -> ("F1",)
    return [
        Tag(f"tests.m::test_{number:03d}", f"BK-{number:03d}", ids_of.get(number, ()))
        for number in range(1, 86)
    ]


def verdict(planted_id: str, caught: bool) -> Verdict:
    """A verdict with no evidence text, for the report and exit code tests."""
    return Verdict(planted_id, caught, "")


# ----------------------------------------------------------------------------------------
# Reading tags
# ----------------------------------------------------------------------------------------


@pytest.mark.unit
@pytest.mark.parametrize(
    ("docstring", "expected"),
    [
        ("Verify one rule. BK-012 | R2 | D1", ("BK-012", ("D1",))),
        # The tag wraps onto the second line of the docstring.
        ("Verify a title long enough to wrap onto\n    a second line. BK-015 | R11 | D4",
         ("BK-015", ("D4",))),
        ("Verify a rule. BK-015 | R11 | D4, D5", ("BK-015", ("D4", "D5"))),
        ("Verify a rule. BK-019 | R8 | none", ("BK-019", ())),
        ("Verify a rule. BK-022 | R1", ("BK-022", ())),  # no defect part at all
        ("Verify a rule. BK-026 | R7 | E1", ("BK-026", ("E1",))),  # edge-case IDs are kept
        ("Verify a rule. Setup | none | none", ("Setup", ())),
        ("Verify a rule. EX-41 to EX-48 | R1", ("EX-41 to EX-48", ())),
        # A BK ID earlier in the text is not the tag: only the tag at the end counts.
        ("Verify BK-099 | R1 | D1 is not it. Setup | R2", ("Setup", ())),
    ],
    ids=[
        "one line", "wrapped line", "two defects", "none", "no defect part", "edge case",
        "Setup", "EX range", "BK ID earlier in the text",
    ],
)  # fmt: skip
def test_verify_parse_tag_reads_the_tag_at_the_end_of_a_docstring(docstring, expected):
    """Verify parse_tag returns the first part and the IDs of the tag at the end of a docstring.
    Setup | none | none"""
    # parse_tag returns (first part of the tag, tuple of defect or fault IDs).
    assert parse_tag(docstring) == expected, f"docstring: {docstring!r}"


@pytest.mark.unit
def test_verify_parse_tag_returns_none_when_there_is_no_tag():
    """Verify parse_tag returns None for a docstring without a tag. Setup | none | none"""
    assert parse_tag("Verify a rule with no tag at all.") is None


@pytest.mark.unit
def test_verify_read_tags_keeps_only_bk_test_functions(tmp_path):
    """Verify read_tags returns the BK test functions and leaves out Setup tests, EX tests and
    functions that are not tests. Setup | none | none"""
    tests_dir = tmp_path / "tests"  # a made-up tests folder, with one made-up test file
    tests_dir.mkdir()
    (tests_dir / "test_a.py").write_text(
        '''
def test_verify_one():
    """Verify one. BK-001 | R1 | D1"""

def test_verify_two():
    """Verify two. Setup | R1 | D1"""

def test_verify_three():
    """Verify three. EX-10 | R1 | D1"""

def helper_that_is_not_a_test():
    """Not a test. BK-002 | R1 | D2"""

def test_verify_without_a_docstring():
    pass
''',
        encoding="utf-8",
    )

    tags = read_tags(tests_dir, tmp_path)

    # Only BK-001. The module is counted from tmp_path, so the file is "tests.test_a".
    assert tags == [Tag("tests.test_a::test_verify_one", "BK-001", ("D1",))], f"tags: {tags}"


@pytest.mark.unit
def test_verify_read_tags_does_not_read_module_docstrings(tmp_path):
    """Verify a tag-like line in a module docstring is not read as a test tag.
    Setup | none | none"""
    tests_dir = tmp_path / "tests"
    tests_dir.mkdir()
    (tests_dir / "test_a.py").write_text(
        '"""Module text that ends like a tag. BK-050 | R1 | D2"""\n', encoding="utf-8"
    )

    assert read_tags(tests_dir, tmp_path) == []


@pytest.mark.unit
def test_verify_the_tags_in_the_real_test_files_pass_every_check():
    """Verify the real tests folder has BK-001 to BK-085 exactly once and a test for each of the
    22 planted problems. Setup | none | none"""
    tags = read_tags(detection_rate.REPO_ROOT / "tests", detection_rate.REPO_ROOT)

    # An empty list of problems; a failure prints every problem found.
    assert check_case_ids(tags) == []


# ----------------------------------------------------------------------------------------
# Checking the tags
# ----------------------------------------------------------------------------------------


@pytest.mark.unit
def test_verify_complete_tags_have_no_problems():
    """Verify tags for BK-001 to BK-085 with all 22 planted problems covered give no problem.
    Setup | none | none"""
    assert check_case_ids(complete_tags()) == []


@pytest.mark.unit
def test_verify_a_missing_case_id_is_a_problem():
    """Verify a BK ID that is on no test is reported. Setup | none | none"""
    tags = [tag for tag in complete_tags() if tag.case != "BK-040"]  # leave BK-040 out

    problems = check_case_ids(tags)

    assert problems == ["BK-040 is on 0 tests, expected exactly 1"], f"problems: {problems}"


@pytest.mark.unit
def test_verify_a_case_id_on_two_tests_is_a_problem():
    """Verify a BK ID that is on two tests is reported. Setup | none | none"""
    tags = [*complete_tags(), Tag("tests.m::test_extra", "BK-040", ())]  # a second BK-040

    problems = check_case_ids(tags)

    assert problems == ["BK-040 is on 2 tests, expected exactly 1"], f"problems: {problems}"


@pytest.mark.unit
def test_verify_a_manual_case_id_on_a_test_is_a_problem():
    """Verify a BK ID above BK-085 on a test is reported, because only BK-001 to BK-085 are
    automated. Setup | none | none"""
    tags = [*complete_tags(), Tag("tests.m::test_extra", "BK-086", ())]

    problems = check_case_ids(tags)

    assert problems == ["BK-086 is on a test, but only BK-001 to BK-085 are automated"], problems


@pytest.mark.unit
def test_verify_an_unknown_defect_id_in_a_tag_is_a_problem():
    """Verify an ID such as D14 in a tag is reported as unknown. Setup | none | none"""
    tags = complete_tags()
    tags[39] = Tag(tags[39].test, tags[39].case, ("D14",))  # BK-040 now carries D14

    problems = check_case_ids(tags)

    assert problems == ["BK-040 has the unknown ID D14 in its tag"], f"problems: {problems}"


@pytest.mark.unit
def test_verify_a_defect_with_no_test_is_a_problem():
    """Verify a planted defect that no test case is tagged with is reported.
    Setup | none | none"""
    tags = complete_tags()
    tags[4] = Tag(tags[4].test, tags[4].case, ())  # BK-005 carried D5; now nothing does

    problems = check_case_ids(tags)

    assert problems == ["D5 has no test case"], f"problems: {problems}"


# ----------------------------------------------------------------------------------------
# Reading results files
# ----------------------------------------------------------------------------------------


@pytest.mark.unit
def test_verify_read_results_gives_each_function_its_status_and_the_counts(tmp_path):
    """Verify read_results gives passed, failed, error and skipped tests their status, and
    counts what ran, failed and had errors. Setup | none | none"""
    path = tmp_path / "results.xml"
    write_results(
        path,
        [
            ("tests.m", "test_a", "passed"),
            ("tests.m", "test_b", "failure"),
            ("tests.m", "test_c", "error"),
            ("tests.m", "test_d", "skipped"),
        ],
    )

    results = read_results(path)

    expected = {
        "tests.m::test_a": "passed",
        "tests.m::test_b": "failed",
        "tests.m::test_c": "error",
        "tests.m::test_d": "skipped",
    }
    assert results is not None and results.statuses == expected, f"results: {results}"
    # 3 ran (everything except the skipped one), 1 failure, 1 error.
    assert (results.ran, results.failures, results.errors) == (3, 1, 1)


@pytest.mark.unit
def test_verify_a_parametrized_test_takes_the_worst_result_of_its_variants(tmp_path):
    """Verify a test with several sets of values counts as failed when one set failed.
    Setup | none | none"""
    path = tmp_path / "results.xml"
    write_results(
        path,
        [
            ("tests.m", "test_a[first]", "passed"),
            ("tests.m", "test_a[second]", "failure"),
            ("tests.m", "test_a[third]", "passed"),
        ],
    )

    results = read_results(path)

    assert results is not None and results.statuses == {"tests.m::test_a": "failed"}


@pytest.mark.unit
def test_verify_read_results_returns_none_for_a_missing_or_unreadable_file(tmp_path):
    """Verify read_results returns None when the file is missing or is not XML.
    Setup | none | none"""
    broken = tmp_path / "broken.xml"
    broken.write_text("this is not xml", encoding="utf-8")

    assert read_results(tmp_path / "missing.xml") is None
    assert read_results(broken) is None


# ----------------------------------------------------------------------------------------
# Data defects
# ----------------------------------------------------------------------------------------

DEFECT_TAGS = [
    Tag("m::test_a", "BK-023", ("D1",)),
    Tag("m::test_b", "BK-024", ("D1",)),
    Tag("m::test_c", "BK-015", ("D4", "D5")),
]


@pytest.mark.unit
def test_verify_a_defect_is_caught_when_all_its_tests_passed():
    """Verify a defect is caught when every test tagged with it passed. Setup | none | none"""
    normal = results_of({"m::test_a": "passed", "m::test_b": "passed"})

    result = defect_caught("D1", DEFECT_TAGS, normal)

    assert (result.caught, result.detail) == (True, "BK-023, BK-024 passed")


@pytest.mark.unit
@pytest.mark.parametrize(
    ("statuses", "detail"),
    [
        ({"m::test_a": "passed", "m::test_b": "failed"}, "BK-024 failed; BK-023 passed"),
        ({"m::test_a": "passed", "m::test_b": "error"}, "BK-024 error; BK-023 passed"),
        ({"m::test_a": "passed", "m::test_b": "skipped"}, "BK-024 skipped; BK-023 passed"),
        ({"m::test_a": "passed"}, "BK-024 not in the results; BK-023 passed"),
    ],
    ids=["failed", "error", "skipped", "not in the results"],
)
def test_verify_a_defect_is_missed_when_one_of_its_tests_did_not_pass(statuses, detail):
    """Verify a defect is missed when one of its tests failed, had an error, was skipped or is
    not in the results, so a test that did not run never counts as caught. Setup | none | none"""
    result = defect_caught("D1", DEFECT_TAGS, results_of(statuses))

    assert (result.caught, result.detail) == (False, detail)


@pytest.mark.unit
def test_verify_a_defect_with_no_tagged_test_is_missed():
    """Verify a defect that no test is tagged with is missed. Setup | none | none"""
    result = defect_caught("D2", DEFECT_TAGS, results_of({}))

    assert (result.caught, result.detail) == (False, "no test case is tagged with it")


@pytest.mark.unit
def test_verify_a_test_tagged_with_two_defects_counts_for_both():
    """Verify a test tagged D4 and D5 that failed makes both defects missed. Setup | none | none"""
    normal = results_of({"m::test_c": "failed"})  # BK-015 is the test tagged D4, D5

    d4 = defect_caught("D4", DEFECT_TAGS, normal)
    d5 = defect_caught("D5", DEFECT_TAGS, normal)

    assert (d4.caught, d5.caught) == (False, False)


# ----------------------------------------------------------------------------------------
# Pipeline faults
# ----------------------------------------------------------------------------------------

FAULT_TAGS = [
    Tag("m::test_checker", "BK-077", ("F1",)),  # the test case that runs the suite with F1 on
    Tag("m::test_dup", "BK-023", ("D1",)),  # a test the F1 run should make fail
]
NORMAL_OK = results_of({"m::test_checker": "passed", "m::test_dup": "passed"})


@pytest.mark.unit
def test_verify_a_fault_is_caught_when_a_test_failed_and_none_had_an_error():
    """Verify a fault is caught when its fault run had a failure, no error, and its test case
    passed in the normal run. Setup | none | none"""
    inner = results_of({"m::test_dup": "failed", "m::test_other": "passed"})

    result = fault_caught("F1", FAULT_TAGS, NORMAL_OK, inner)

    expected = "1 tests failed, none with errors; failing: BK-023; BK-077 passed"
    assert (result.caught, result.detail) == (True, expected)


@pytest.mark.unit
@pytest.mark.parametrize(
    ("inner", "normal", "detail"),
    [
        (results_of({"m::test_dup": "passed"}), NORMAL_OK, "no test failed in the fault run"),
        (
            results_of({"m::test_dup": "failed", "m::test_x": "error"}),
            NORMAL_OK,
            "1 tests had errors in the fault run",
        ),
        (results_of({"m::test_dup": "skipped"}), NORMAL_OK, "no test ran in the fault run"),
        (None, NORMAL_OK, "no results file for the fault run"),
        (
            results_of({"m::test_dup": "failed"}),
            results_of({"m::test_checker": "failed"}),
            "BK-077 failed",
        ),
        (results_of({"m::test_dup": "failed"}), results_of({}), "BK-077 not in the results"),
    ],
    ids=["no failure", "an error", "nothing ran", "no file", "checker failed", "checker missing"],
)
def test_verify_a_fault_is_missed_when_the_fault_run_cannot_be_trusted(inner, normal, detail):
    """Verify a fault is missed when no test failed, a test had an error, nothing ran, the file
    is missing, or its test case did not pass in the normal run. Setup | none | none"""
    result = fault_caught("F1", FAULT_TAGS, normal, inner)

    assert (result.caught, result.detail) == (False, detail)


@pytest.mark.unit
def test_verify_a_fault_is_missed_when_its_test_case_is_not_on_exactly_one_test():
    """Verify a fault is missed when no test carries its fault test case ID.
    Setup | none | none"""
    result = fault_caught("F1", [], NORMAL_OK, results_of({"m::test_dup": "failed"}))

    assert (result.caught, result.detail) == (False, "BK-077 is not on exactly one test")


# ----------------------------------------------------------------------------------------
# The normal run, judging a whole folder, and the report
# ----------------------------------------------------------------------------------------


@pytest.mark.unit
def test_verify_baseline_problems_lists_failed_and_errored_tests_only():
    """Verify baseline_problems lists a failed and an errored test of the normal run, and not a
    passed or skipped one. Setup | none | none"""
    normal = results_of({"m::a": "passed", "m::b": "failed", "m::c": "error", "m::d": "skipped"})

    assert baseline_problems(normal) == [
        "m::b failed in the normal run",
        "m::c error in the normal run",
    ]


@pytest.mark.unit
def test_verify_judge_run_catches_all_22_when_every_file_is_as_expected(tmp_path):
    """Verify judge_run decides all 22 caught for a normal run where everything passed and nine
    fault runs that each had one failure. Setup | none | none"""
    tags = complete_tags()
    # Normal run: every test passed. Module "tests.m", function "test_001" and so on.
    write_results(
        tmp_path / "normal.xml", [("tests.m", tag.test.split("::")[1], "passed") for tag in tags]
    )
    for number in range(1, 10):  # F1.xml to F9.xml: one test failed, one passed
        write_results(
            tmp_path / f"F{number}.xml",
            [("tests.m", "test_001", "failure"), ("tests.m", "test_002", "passed")],
        )

    defects, faults, problems = judge_run(tmp_path, tags)

    # 13 defects and 9 faults, all caught, and nothing to report.
    assert (len(defects), len(faults)) == (13, 9)
    missed = [item.planted_id for item in defects + faults if not item.caught]
    assert missed == [] and problems == [], f"missed: {missed}, problems: {problems}"


@pytest.mark.unit
def test_verify_judge_run_misses_everything_when_the_normal_results_are_missing(tmp_path):
    """Verify judge_run reports a problem and catches nothing when normal.xml is missing, even
    if the fault files exist. Setup | none | none"""
    for number in range(1, 10):
        write_results(tmp_path / f"F{number}.xml", [("tests.m", "test_001", "failure")])

    defects, faults, problems = judge_run(tmp_path, complete_tags())

    assert problems == ["normal.xml is missing or unreadable"], f"problems: {problems}"
    assert not any(item.caught for item in defects + faults)


@pytest.mark.unit
@pytest.mark.parametrize(("caught", "expected"), [(22, "100.0%"), (20, "90.9%"), (0, "0.0%")])
def test_verify_rate_text_shows_one_decimal(caught, expected):
    """Verify the rate is the caught share of 22 with one decimal, rounded half up.
    Setup | none | none"""
    assert rate_text(caught, 22) == expected


@pytest.mark.unit
@pytest.mark.parametrize(
    ("missed", "problems", "expected"),
    [(False, [], 0), (True, [], 1), (False, ["a problem"], 2), (True, ["a problem"], 2)],
    ids=["all caught", "something missed", "a problem", "a problem and a miss"],
)
def test_verify_the_exit_code_is_0_1_or_2(missed, problems, expected):
    """Verify the exit code is 0 when all are caught, 1 when one is missed, and 2 when there is
    a problem, whatever else happened. Setup | none | none"""
    verdicts = [verdict("D1", True), verdict("D2", not missed)]

    assert exit_code(verdicts, problems) == expected


@pytest.mark.unit
def test_verify_the_report_shows_the_count_and_marks_a_missed_problem():
    """Verify the report says how many were caught and marks a missed defect as MISSED.
    Setup | none | none"""
    defects = [verdict(defect, defect != "D5") for defect in detection_rate.DEFECTS]
    faults = [verdict(fault, True) for fault in detection_rate.FAULTS]

    report = build_report(defects, faults, [])

    assert "Caught 21 of 22 planted problems: 95.5%." in report
    assert "| D5 | A transaction dated before its account was opened | MISSED |" in report
    assert report.endswith("## Problems\n\nNone.\n")


@pytest.mark.unit
def test_verify_the_report_lists_problems_and_warns_that_the_result_cannot_be_trusted():
    """Verify the report lists every problem and says the measurement cannot be trusted.
    Setup | none | none"""
    defects = [verdict(defect, True) for defect in detection_rate.DEFECTS]
    faults = [verdict(fault, True) for fault in detection_rate.FAULTS]

    report = build_report(defects, faults, ["m::b failed in the normal run"])

    assert "The measurement cannot be trusted" in report
    assert report.endswith("## Problems\n\n- m::b failed in the normal run\n")


# ----------------------------------------------------------------------------------------
# The command line: read-only mode and running mode
# ----------------------------------------------------------------------------------------


def write_good_results(folder: Path) -> None:
    """Write normal.xml and F1.xml to F9.xml as they look when all 22 are caught.

    The test names match complete_tags(): module "tests.m", functions test_001 to test_085.
    """
    # Normal run: all 85 tests passed. :03d writes 1 as 001.
    write_results(
        folder / "normal.xml",
        [("tests.m", f"test_{number:03d}", "passed") for number in range(1, 86)],
    )
    for number in range(1, 10):  # one file per fault, each with one failing test
        write_results(folder / f"F{number}.xml", [("tests.m", "test_001", "failure")])


@pytest.fixture
def fake_main(tmp_path, monkeypatch) -> Path:
    """Prepare main() for a test. Returns the path where the report will be written.

    monkeypatch is built into pytest: it replaces a value for one test and puts the real one back
    afterwards. Here main() gets the made-up tags instead of the real test files, and writes its
    report into the temporary folder instead of the repo's reports folder.
    """
    report_file = tmp_path / "reports" / "detection-rate.md"
    monkeypatch.setattr(detection_rate, "REPORT_FILE", report_file)
    # main() calls read_tags(folder, base); the lambda ignores both and returns complete_tags().
    monkeypatch.setattr(detection_rate, "read_tags", lambda tests_dir, base_dir: complete_tags())
    return report_file


def refuse_to_run(results_folder: Path) -> str:
    """Stands in for run_suite in read-only tests: being called at all fails the test."""
    raise AssertionError(f"read-only mode ran the test suite, into {results_folder}")


@pytest.mark.unit
def test_verify_read_only_mode_judges_a_folder_without_running_tests(
    tmp_path, monkeypatch, fake_main
):
    """Verify --results judges the files in the folder, runs no test, writes the report, leaves
    the files in place and exits with 0 when all 22 are caught. Setup | none | none"""
    folder = tmp_path / "results"  # stands in for the folder a CI workflow would fill
    folder.mkdir()
    write_good_results(folder)
    monkeypatch.setattr(detection_rate, "run_suite", refuse_to_run)

    code = detection_rate.main(["--results", str(folder)])  # like typing --results <folder>

    assert code == 0
    assert "Caught 22 of 22 planted problems: 100.0%." in fake_main.read_text(encoding="utf-8")
    # normal.xml and the nine fault files are all still there: read-only mode deletes nothing.
    assert len(list(folder.glob("*.xml"))) == 10


@pytest.mark.unit
def test_verify_read_only_mode_exits_with_1_when_a_fault_file_is_missing(
    tmp_path, monkeypatch, fake_main
):
    """Verify --results exits with 1 and marks the fault as MISSED when its results file is not
    in the folder. Setup | none | none"""
    write_good_results(tmp_path)
    (tmp_path / "F4.xml").unlink()  # unlink deletes the file
    monkeypatch.setattr(detection_rate, "run_suite", refuse_to_run)

    code = detection_rate.main(["--results", str(tmp_path)])

    report = fake_main.read_text(encoding="utf-8")
    assert code == 1
    assert "no results file for the fault run" in report, report


@pytest.mark.unit
def test_verify_read_only_mode_exits_with_2_when_the_folder_does_not_exist(
    tmp_path, monkeypatch, fake_main
):
    """Verify --results exits with 2 for a folder that does not exist, and does not create it.
    Setup | none | none"""
    folder = tmp_path / "no_such_folder"
    monkeypatch.setattr(detection_rate, "run_suite", refuse_to_run)

    code = detection_rate.main(["--results", str(folder)])

    assert code == 2
    assert "normal.xml is missing or unreadable" in fake_main.read_text(encoding="utf-8")
    assert not folder.exists()


@pytest.mark.unit
def test_verify_without_results_the_script_still_runs_the_suite_first(monkeypatch, fake_main):
    """Verify that without --results the script runs the suite once and judges what it left.
    Setup | none | none"""
    folders = []  # every folder the stand-in run_suite was given

    def pretend_run(results_folder: Path) -> str:
        folders.append(results_folder)
        write_good_results(results_folder)  # what a real run would leave behind
        return ""  # the real function returns the end of pytest's output

    monkeypatch.setattr(detection_rate, "run_suite", pretend_run)

    code = detection_rate.main([])  # [] means no options were typed

    assert code == 0
    assert len(folders) == 1, f"run_suite calls: {folders}"


# ----------------------------------------------------------------------------------------
# The fixed lists
# ----------------------------------------------------------------------------------------


@pytest.mark.unit
def test_verify_there_are_13_defects_and_9_faults_which_make_22():
    """Verify the script counts 13 data defects and 9 faults, 22 in total. Setup | none | none"""
    assert len(detection_rate.DEFECTS) == 13
    assert len(detection_rate.FAULTS) == 9
    assert len(detection_rate.DEFECTS) + len(detection_rate.FAULTS) == 22


@pytest.mark.unit
def test_verify_the_script_and_the_fault_tests_use_the_same_variable_name():
    """Verify the environment variable the script sets is the one the fault switch tests read.
    Setup | none | none"""
    helper = detection_rate.REPO_ROOT / "tests" / "scenario" / "test_fault_switches.py"
    wanted = f'RESULTS_FOLDER_VARIABLE = "{detection_rate.RESULTS_FOLDER_VARIABLE}"'

    assert wanted in helper.read_text(encoding="utf-8")
