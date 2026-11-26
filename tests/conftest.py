"""Shared test setup: build the warehouses the tests look at.

pytest reads conftest.py automatically. Each function marked @pytest.fixture below can be asked
for by any test, just by naming it as a parameter. For example, a test written as
`def test_verify_x(golden_run):` receives whatever the golden_run fixture returns.

Two rules hold for everything here:
- scope="session" means the fixture is built once per pytest run and then reused, and only when
  some test asks for it. The unit tests ask for none, so they pay nothing.
- Everything is written into temporary folders that pytest creates. Nothing is written into data/.
"""

import json
import os
from dataclasses import dataclass
from pathlib import Path

import duckdb
import pytest

from generator import config as generator_config
from generator import main as generator_main
from pipeline.config import Config, load_config
from pipeline.main import run
from pipeline.result import RunResult

# The only place the environment variable is named. The pipeline never reads it.
FAULT_VARIABLE = "KESTREL_FAULT"

# __file__ is this file (tests/conftest.py), so .parent is tests/. The golden source files are in
# tests/fixtures/golden/. run() joins "folder of scenarios" + "scenario name", so we keep the
# two parts apart: FIXTURES_DIR + "golden".
FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"


@dataclass(frozen=True)  # frozen: one test cannot change what the next test receives
class PipelineRun:
    """One finished pipeline run, as handed to a test."""

    result: RunResult  # status, error, row counts and rejections by reason
    warehouse: Path  # the DuckDB file the run wrote; a test opens it and queries it with SQL
    input_dir: Path  # the folder with the four source files (and the manifest, if generated)


def _run_pipeline(
    data_dir: Path, scenario: str, output_dir: Path, config: Config, expected_status: str
) -> PipelineRun:
    """Run the real pipeline on data_dir/scenario and write the warehouse into output_dir.

    For example, ("tests/fixtures", "golden", <temp>, <config>, "completed") reads
    tests/fixtures/golden/, writes <temp>/golden.duckdb and insists that the run completed.

    expected_status is "completed" or "stopped". With all faults off, any other outcome raises a
    RuntimeError, so every test using the fixture reports why, instead of failing later on empty
    or unexpected tables. With a fault on nothing is raised: a fault may change the outcome on
    purpose (F8 lets the threshold run complete), and it is the tests that must catch that.
    """
    warehouse = output_dir / f"{scenario}.duckdb"  # our own file name, inside the temp folder
    # output= is always passed: without it run() would write next to the source files, which for
    # the golden dataset would put a database file inside the repo.
    result = run(scenario, output=warehouse, config=config, data_dir=data_dir)

    # config.faults is a dict such as {"F1": False, "F2": True, ...}. any() is True when at least
    # one value is True. It covers a fault set by KESTREL_FAULT or in pipeline_config.yaml.
    fault_is_on = any(config.faults.values())
    # Raise only when no fault is on AND the run ended differently from what was expected.
    if not fault_is_on and result.status != expected_status:
        # result.error is the pipeline's stop message, or None when the run completed.
        raise RuntimeError(
            f"fixture setup: the {scenario} run should have status {expected_status!r} but has "
            f"{result.status!r} (run error: {result.error})"
        )
    return PipelineRun(result=result, warehouse=warehouse, input_dir=data_dir / scenario)


@pytest.fixture(scope="session")
def pipeline_config() -> Config:
    """The pipeline settings for this test run, with at most one fault switched on.

    KESTREL_FAULT unset or empty: load_config(None), the settings files as they are (all faults
    off). KESTREL_FAULT=F2: load_config("F2"), the same settings with only F2 turned on. A value
    such as F10 is refused by load_config with a ValueError, so a typo cannot pass as a normal run.

    In Git Bash, a fault run looks like: KESTREL_FAULT=F2 pytest
    """
    # os.environ.get returns None when the variable is not set. "or None" also turns an empty
    # string into None, which load_config reads as "no extra fault".
    fault = os.environ.get(FAULT_VARIABLE) or None
    return load_config(fault)


@pytest.fixture(scope="session")
def generated_data(tmp_path_factory) -> Path:
    """Generate main, threshold, schema and missing_rate into a temporary folder.

    Returns that folder; it holds one sub-folder per scenario, each with the four source files
    and defect_manifest.json. The same seed gives the same files as a run into data/.
    """
    # tmp_path_factory is built into pytest. mktemp makes a new empty folder for this session.
    folder = tmp_path_factory.mktemp("generated")
    # The generator writes to generator.config.DATA_DIR (normally data/). MonkeyPatch swaps that
    # value for our temp folder, and puts the real one back when the "with" block ends.
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(generator_config, "DATA_DIR", folder)
        for scenario in generator_config.SCENARIOS:  # the four scenario names
            generator_main.run(scenario)  # writes folder/<scenario>/
    return folder


@pytest.fixture(scope="session")
def warehouse_dir(tmp_path_factory) -> Path:
    """The temporary folder that receives every warehouse file built by the fixtures below."""
    return tmp_path_factory.mktemp("warehouses")


# One fixture per warehouse. Each is built only if a test asks for it, and every one gets the
# same pipeline_config, so a fault switched on with KESTREL_FAULT applies to all of them.


@pytest.fixture(scope="session")
def golden_run(warehouse_dir, pipeline_config) -> PipelineRun:
    """The pipeline run on the hand-written golden dataset (docs/04-expected-results.md)."""
    # "completed": the golden run must load; see _run_pipeline for what happens otherwise.
    return _run_pipeline(FIXTURES_DIR, "golden", warehouse_dir, pipeline_config, "completed")


@pytest.fixture(scope="session")
def golden_query(golden_run):
    """A function that runs one SQL query on the golden warehouse and returns all result rows.

    A test asks for golden_query and calls it like a normal function:
    golden_query("SELECT customer_id FROM dim_customer WHERE customer_id = 'C00002'") returns
    [("C00002",)]. Each row is a tuple, and [] means no rows. Values to fill into ? marks in the
    SQL go in a list: golden_query("... WHERE transaction_id = ?", ["T0000001"]).
    """

    def query(sql: str, parameters: list | None = None) -> list[tuple]:
        # golden_run.warehouse is the DuckDB file the golden_run fixture wrote. read_only: a test
        # only looks. "with" closes the file again when the block ends.
        with duckdb.connect(str(golden_run.warehouse), read_only=True) as db:
            # DuckDB fills each ? in the SQL with the next value of parameters (None: no ? marks).
            return db.execute(sql, parameters).fetchall()  # every row, as a list of tuples

    # The fixture's value is the inner function itself (no brackets), ready for the test to call.
    return query


@pytest.fixture(scope="session")
def main_run(generated_data, warehouse_dir, pipeline_config) -> PipelineRun:
    """The pipeline run on the full-size main dataset, with its planted defects."""
    # "completed": the planted defects are quarantined, so the main run must still finish.
    return _run_pipeline(generated_data, "main", warehouse_dir, pipeline_config, "completed")


@pytest.fixture(scope="session")
def main_query(main_run):
    """A function that runs one SQL query on the main warehouse and returns all result rows.

    It works like golden_query, on the full-size main dataset. For example,
    main_query("SELECT reason FROM rejected_records WHERE record_id = ?", ["T0000001"]) returns
    something like [("invalid_amount",)], and [] means no rows matched.
    """

    def query(sql: str, parameters: list | None = None) -> list[tuple]:
        # main_run.warehouse is the DuckDB file the main_run fixture wrote. read_only: a test
        # only looks. "with" closes the file again when the block ends.
        with duckdb.connect(str(main_run.warehouse), read_only=True) as db:
            # DuckDB fills each ? in the SQL with the next value of parameters (None: no ? marks).
            return db.execute(sql, parameters).fetchall()  # every row, as a list of tuples

    # The fixture's value is the inner function itself (no brackets), ready for the test to call.
    return query


@pytest.fixture(scope="session")
def threshold_run(generated_data, warehouse_dir, pipeline_config) -> PipelineRun:
    """The run on the threshold dataset (D13), which should stop and load nothing."""
    # "stopped": more than 5% of transactions.json is rejected.
    return _run_pipeline(generated_data, "threshold", warehouse_dir, pipeline_config, "stopped")


@pytest.fixture(scope="session")
def schema_run(generated_data, warehouse_dir, pipeline_config) -> PipelineRun:
    """The run on the schema dataset (D11), which should stop and load nothing."""
    # "stopped": a column in transactions.json is renamed.
    return _run_pipeline(generated_data, "schema", warehouse_dir, pipeline_config, "stopped")


@pytest.fixture(scope="session")
def missing_rate_run(generated_data, warehouse_dir, pipeline_config) -> PipelineRun:
    """The run on the missing_rate dataset (D9), which should stop and load nothing."""
    # "stopped": a weekday exchange rate is missing.
    return _run_pipeline(generated_data, "missing_rate", warehouse_dir, pipeline_config, "stopped")


@pytest.fixture(scope="session")
def main_manifest(generated_data) -> dict:
    """The main dataset's defect manifest: what the generator planted, and where.

    Only tests read it; the pipeline never does. Keys: scenario, seed, summary, entries.
    For example, main_manifest["summary"]["expected_rejected"]["transactions.json"] is the number
    of transaction rows the pipeline should reject.
    """
    path = generated_data / "main" / "defect_manifest.json"  # written by the generator above
    return json.loads(path.read_text(encoding="utf-8"))  # JSON text -> Python dict
