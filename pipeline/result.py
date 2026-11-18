"""What a run reports: its outcome, and the three errors that stop it (data dictionary, section 5).

Two kinds of problem are kept apart on purpose:
- A bad row is quarantined in rejected_records and the run carries on.
- A run error means the whole night's data cannot be trusted, so the run stops and nothing is
  loaded. Only these three do that: a changed file layout, a missing exchange rate, and too
  many rejected rows. Loading half a night's data would be worse than loading none.
"""

from dataclasses import dataclass, field

SCHEMA_MISMATCH = "schema_mismatch"  # BR-01: a source file's columns changed
MISSING_FX_RATE = "missing_fx_rate"  # BR-12: no rate for a weekday, so amounts cannot be converted
REJECTION_THRESHOLD_EXCEEDED = "rejection_threshold_exceeded"  # BR-21: more than 5% rejected

RUN_ERROR_CODES = (SCHEMA_MISMATCH, MISSING_FX_RATE, REJECTION_THRESHOLD_EXCEEDED)


class RunError(Exception):
    """Stops the whole run before anything is loaded. The message names the file and the cause."""

    def __init__(self, code: str, message: str):
        # Only the three codes in the data dictionary are allowed: the spec says no invented
        # codes, and this makes a typo in a later step fail loudly instead of passing silently.
        if code not in RUN_ERROR_CODES:
            raise ValueError(f"unknown run error code {code!r}")
        super().__init__(message)
        self.code = code
        self.message = message

    def __str__(self) -> str:
        # What the command line prints, for example:
        # missing_fx_rate: fx_rates.csv: no USD rate for 2026-03-17 (a Tuesday)
        return f"{self.code}: {self.message}"


@dataclass
class RunResult:
    """The outcome of one run, so a test can check it without parsing printed text."""

    status: str  # "completed" or "stopped"
    error: RunError | None = None  # set only when the run stopped
    rows_loaded: dict[str, int] = field(default_factory=dict)  # per warehouse table
    rejected_by_reason: dict[str, int] = field(default_factory=dict)  # reason code -> rows

    @property
    def stopped(self) -> bool:
        return self.status == "stopped"
