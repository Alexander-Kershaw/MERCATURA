from collections import Counter
from enum import Enum

from mercatura.profiling.logical_schema import LogicalCounts


class LogicalOutcome(Enum):
    VALID = "valid"
    PHYSICAL_MISMATCH = "physical_mismatch"
    INVALID_SYNTAX = "invalid_syntax"
    INVALID_VALUE = "invalid_value"
    UNSUPPORTED_PRECISION = "unsupported_precision"


class LogicalOutcomeCounter:
    def __init__(self) -> None:
        self._counts: Counter[LogicalOutcome] = Counter()

    def add(self, outcome: LogicalOutcome) -> None:
        self._counts[outcome] += 1

    def merge(self, counts: LogicalCounts) -> None:
        self._counts[LogicalOutcome.VALID] += counts.valid_count
        self._counts[LogicalOutcome.PHYSICAL_MISMATCH] += counts.physical_mismatch_count
        self._counts[LogicalOutcome.INVALID_SYNTAX] += counts.invalid_syntax_count
        self._counts[LogicalOutcome.INVALID_VALUE] += counts.invalid_value_count
        self._counts[LogicalOutcome.UNSUPPORTED_PRECISION] += counts.unsupported_precision_count

    def finish(self) -> LogicalCounts:
        return LogicalCounts(
            non_null_count=self._counts.total(),
            valid_count=self._counts[LogicalOutcome.VALID],
            physical_mismatch_count=self._counts[LogicalOutcome.PHYSICAL_MISMATCH],
            invalid_syntax_count=self._counts[LogicalOutcome.INVALID_SYNTAX],
            invalid_value_count=self._counts[LogicalOutcome.INVALID_VALUE],
            unsupported_precision_count=self._counts[LogicalOutcome.UNSUPPORTED_PRECISION],
        )
