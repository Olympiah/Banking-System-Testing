"""Pipeline settings: the rejection threshold and the fault switches F1-F9.

Why a separate config file: the 5% threshold and the fault switches are test-relevant settings.
Keeping them in YAML (not in code) means a tester can change them without touching pipeline
logic, and the tests can load a different file to try other values. The threshold comes from
thresholds.yaml and the fault switches from pipeline_config.yaml, so no other file hard-codes
either.
"""

from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

import yaml

# Paths are built from this file's location, not from the current working directory, so the
# pipeline finds its settings whether it is started from the repo root, from pytest, or from CI.
REPO_ROOT = Path(__file__).resolve().parent.parent
THRESHOLDS_FILE = REPO_ROOT / "thresholds.yaml"
PIPELINE_CONFIG_FILE = REPO_ROOT / "pipeline_config.yaml"

# The nine pipeline faults (docs/05-defect-catalogue.md, section 3). This list is the single
# source of truth: a config file with a missing, extra or misspelt fault is refused.
FAULT_IDS = ("F1", "F2", "F3", "F4", "F5", "F6", "F7", "F8", "F9")


@dataclass(frozen=True)  # frozen: settings cannot be changed by accident during a run
class Config:
    # Share of a file's rows that may be rejected. Held as a Decimal, not a float, so the
    # "more than 5%" comparison is exact: exactly 5% must load, and a float could tip it over.
    rejection_threshold: Decimal
    # Fault id -> on or off. All off in normal runs; a fault run has exactly one on.
    faults: dict[str, bool]

    def fault_on(self, fault_id: str) -> bool:
        """Pipeline steps call this to ask whether they should misbehave on purpose."""
        return self.faults[fault_id]


def _read_yaml(path: Path) -> dict:
    with path.open(encoding="utf-8") as handle:
        return yaml.safe_load(handle)


def load_config(
    fault: str | None = None,
    thresholds_file: Path = THRESHOLDS_FILE,
    pipeline_config_file: Path = PIPELINE_CONFIG_FILE,
) -> Config:
    """Read both files. `fault` (for example "F4") switches that fault on for this run only.

    The file paths are parameters so tests can point at temporary files instead.
    """
    # str() first: Decimal(0.05) would carry the float's binary error, Decimal("0.05") is exact.
    threshold = Decimal(str(_read_yaml(thresholds_file)["rejection_threshold"]))

    faults = _read_yaml(pipeline_config_file)["faults"]
    if set(faults) != set(FAULT_IDS):
        raise ValueError(f"{pipeline_config_file.name}: faults must be exactly {FAULT_IDS}")
    # A YAML typo such as "yes" or "off" is read as a string. Refuse it rather than guess.
    for fault_id, value in faults.items():
        if not isinstance(value, bool):
            raise TypeError(f"{pipeline_config_file.name}: {fault_id} must be true or false")

    # The command-line override: copy the dict instead of editing it, so the loaded file
    # contents are never changed.
    if fault is not None:
        if fault not in FAULT_IDS:
            raise ValueError(f"unknown fault {fault!r}; expected one of {FAULT_IDS}")
        faults = {**faults, fault: True}

    # One fault at a time: each fault must be judged on its own (at least one test must fail
    # for it). With two on, a failing test could not be blamed on either one.
    switched_on = [fault_id for fault_id in FAULT_IDS if faults[fault_id]]
    if len(switched_on) > 1:
        raise ValueError(f"switch on one fault at a time; these are on: {switched_on}")

    return Config(rejection_threshold=threshold, faults=faults)
