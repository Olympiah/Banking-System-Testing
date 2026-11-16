from pathlib import Path

import pytest
import yaml

THRESHOLDS_FILE = Path(__file__).resolve().parents[2] / "thresholds.yaml"


@pytest.mark.unit
def test_verify_thresholds_file_loads():
    """Verify the thresholds file loads with a 5% rejection threshold. Setup | R1, R9"""
    with THRESHOLDS_FILE.open() as f:
        thresholds = yaml.safe_load(f)
    assert thresholds["rejection_threshold"] == 0.05, (
        f"rejection_threshold in {THRESHOLDS_FILE} is {thresholds['rejection_threshold']!r}, "
        "expected 0.05"
    )
