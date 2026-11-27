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
import shutil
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
def active_fault() -> str | None:
    """The fault named in KESTREL_FAULT, for example "F2", or None when none is set.

    The fault switch tests (tests/scenario/test_fault_switches.py) ask for this to find out
    whether they are already inside a fault run, so that only this file reads the variable.
    """
    # os.environ.get returns None when the variable is not set; "or None" also turns an empty
    # string into None.
    return os.environ.get(FAULT_VARIABLE) or None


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


# The 21 rows added to the golden customers.csv for BK-047, typed in from section 5 of
# docs/04-expected-results.md. Columns, in the order of the file: customer_id, first_name,
# last_name, date_of_birth, national_id, phone, email, address, city, kyc_status, updated_at.
# C00004 to C00023 are good rows. C00024 is the bad one: 31 February does not exist, so the
# pipeline must reject it, and its national ID, phone and email must be masked.
# "fmt: off" keeps one customer per line.
# fmt: off
REJECTED_CUSTOMER_ROWS = [
    "C00004,Peter,Kamau,1980-01-15,20000004,0700000004,peter.kamau@example.com,4 Test Road,Nairobi,verified,2026-01-05T09:00:00",
    "C00005,Mary,Achieng,1981-02-15,20000005,0700000005,mary.achieng@example.com,5 Test Road,Kisumu,verified,2026-01-05T09:00:00",
    "C00006,John,Mwangi,1982-03-15,20000006,0700000006,john.mwangi@example.com,6 Test Road,Nakuru,verified,2026-01-05T09:00:00",
    "C00007,Faith,Njeri,1983-04-15,20000007,0700000007,faith.njeri@example.com,7 Test Road,Thika,verified,2026-01-05T09:00:00",
    "C00008,David,Ouma,1984-05-15,20000008,0700000008,david.ouma@example.com,8 Test Road,Mombasa,verified,2026-01-05T09:00:00",
    "C00009,Esther,Wambui,1985-06-15,20000009,0700000009,esther.wambui@example.com,9 Test Road,Nairobi,verified,2026-01-05T09:00:00",
    "C00010,James,Kiprop,1986-07-15,20000010,0700000010,james.kiprop@example.com,10 Test Road,Eldoret,verified,2026-01-05T09:00:00",
    "C00011,Lucy,Chebet,1987-08-15,20000011,0700000011,lucy.chebet@example.com,11 Test Road,Eldoret,verified,2026-01-05T09:00:00",
    "C00012,Samuel,Mutua,1988-09-15,20000012,0700000012,samuel.mutua@example.com,12 Test Road,Machakos,verified,2026-01-05T09:00:00",
    "C00013,Ann,Nyambura,1989-10-15,20000013,0700000013,ann.nyambura@example.com,13 Test Road,Nyeri,verified,2026-01-05T09:00:00",
    "C00014,Joseph,Barasa,1990-11-15,20000014,0700000014,joseph.barasa@example.com,14 Test Road,Kakamega,verified,2026-01-05T09:00:00",
    "C00015,Mercy,Atieno,1991-12-15,20000015,0700000015,mercy.atieno@example.com,15 Test Road,Kisumu,verified,2026-01-05T09:00:00",
    "C00016,Daniel,Kariuki,1992-01-15,20000016,0700000016,daniel.kariuki@example.com,16 Test Road,Nairobi,verified,2026-01-05T09:00:00",
    "C00017,Ruth,Moraa,1993-02-15,20000017,0700000017,ruth.moraa@example.com,17 Test Road,Kisii,verified,2026-01-05T09:00:00",
    "C00018,Paul,Wekesa,1994-03-15,20000018,0700000018,paul.wekesa@example.com,18 Test Road,Bungoma,verified,2026-01-05T09:00:00",
    "C00019,Joyce,Wairimu,1995-04-15,20000019,0700000019,joyce.wairimu@example.com,19 Test Road,Thika,verified,2026-01-05T09:00:00",
    "C00020,Kevin,Onyango,1996-05-15,20000020,0700000020,kevin.onyango@example.com,20 Test Road,Mombasa,verified,2026-01-05T09:00:00",
    "C00021,Naomi,Jepkosgei,1997-06-15,20000021,0700000021,naomi.jepkosgei@example.com,21 Test Road,Nakuru,verified,2026-01-05T09:00:00",
    "C00022,Hassan,Ali,1998-07-15,20000022,0700000022,hassan.ali@example.com,22 Test Road,Malindi,verified,2026-01-05T09:00:00",
    "C00023,Zainab,Omar,1999-08-15,20000023,0700000023,zainab.omar@example.com,23 Test Road,Lamu,verified,2026-01-05T09:00:00",
    "C00024,Victor,Otieno,31/02/1988,45678912,+254799887766,victor.otieno@example.com,24 Test Road,Nairobi,verified,2026-01-05T09:00:00",
]
# fmt: on


@pytest.fixture(scope="session")
def rejected_customer_run(tmp_path_factory, warehouse_dir, pipeline_config) -> PipelineRun:
    """The pipeline run on the golden files plus REJECTED_CUSTOMER_ROWS (used by BK-047).

    The golden files are copied into a new temporary folder, <temp>/rejected_customer/, and the
    21 rows are added to the copy of customers.csv, which then has 4 + 21 = 25 rows. 1 of 25
    rejected is 4%, under the 5% threshold, so the run completes. The files in
    tests/fixtures/golden/ are only read.
    """
    folder = tmp_path_factory.mktemp("rejected_customer_data")  # new and empty
    scenario_dir = folder / "rejected_customer"  # run() reads folder / scenario name
    # copytree copies the whole golden folder (the four source files) to the new place.
    shutil.copytree(FIXTURES_DIR / "golden", scenario_dir)

    customers_file = scenario_dir / "customers.csv"  # the copy, not the golden original
    original = customers_file.read_text(encoding="utf-8").rstrip("\n")  # no trailing newline
    # "\n".join puts each new row on its own line; the final "\n" ends the last line.
    added = "\n".join(REJECTED_CUSTOMER_ROWS)
    customers_file.write_text(f"{original}\n{added}\n", encoding="utf-8")

    # "completed": with all faults off, this run must load; see _run_pipeline.
    return _run_pipeline(folder, "rejected_customer", warehouse_dir, pipeline_config, "completed")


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
