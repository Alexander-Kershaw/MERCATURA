import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from decimal import Decimal, DecimalTuple
from enum import StrEnum
from typing import Literal

from mercatura.profiling.logical_schema import (
    DecimalLogicalEvidence,
    DecimalShape,
    LogicalCounts,
)

MAX_DECIMAL_TEXT_LENGTH = 4096
MAX_ABS_WRITTEN_EXPONENT = 1_000_000

_FINITE_DECIMAL: re.Pattern[str] = re.compile(
    pattern=r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE](?P<exponent>[+-]?[0-9]+))?"
)
_NONFINITE_DECIMAL: re.Pattern[str] = re.compile(
    pattern=r"[+-]?(?:s?nan[0-9]*|inf(?:inity)?)",
    flags=re.ASCII | re.IGNORECASE,
)


class DecimalFailure(StrEnum):
    PHYSICAL_MISMATCH = "physical_mismatch"
    INVALID_SYNTAX = "invalid_syntax"
    INVALID_VALUE = "invalid_value"


class DecimalResourceLimitError(RuntimeError):
    """The observation cannot be safely assessed within the execution budget."""


def interpret_decimal(value: object) -> Decimal | DecimalFailure:

    if value is None:
        raise ValueError("decimal interpretation requires a non-null observation")

    if not isinstance(value, str):
        return DecimalFailure.PHYSICAL_MISMATCH

    if len(value) > MAX_DECIMAL_TEXT_LENGTH:
        raise DecimalResourceLimitError("decimal text length exceeds execution limit")

    if _NONFINITE_DECIMAL.fullmatch(string=value) is not None:
        return DecimalFailure.INVALID_VALUE

    match: re.Match[str] | None = _FINITE_DECIMAL.fullmatch(string=value)
    if match is None:
        return DecimalFailure.INVALID_SYNTAX

    written_exponent: str = match.group("exponent")
    if written_exponent is not None:
        magnitude: str = written_exponent.lstrip("+-").lstrip("0")
        limit = str(object=MAX_ABS_WRITTEN_EXPONENT)
        if len(magnitude) > len(limit) or (len(magnitude) == len(limit) and magnitude > limit):
            raise DecimalResourceLimitError("decimal written exponent exceeds execution limit")

    return Decimal(value)


def decimal_dimensions(value: Decimal) -> tuple[int, int]:

    parts: DecimalTuple = value.as_tuple()
    exponent: int | Literal["n"] | Literal["N"] | Literal["F"] = parts.exponent
    if not isinstance(exponent, int):
        raise ValueError("decimal dimensions require a finite value")

    integer_digits: int = 0 if value.is_zero() else max(0, len(parts.digits) + exponent)
    scale: int = max(0, -exponent)
    return integer_digits, scale


@dataclass(slots=True)
class _DecimalAccumulator:
    valid_count: int = 0
    failures: Counter[DecimalFailure] = field(default_factory=Counter)
    max_integer_digits: int = 0
    max_scale: int = 0

    def observe(self, value: object) -> None:
        result: Decimal | DecimalFailure = interpret_decimal(value)
        if isinstance(result, DecimalFailure):
            self.failures[result] += 1
            return

        integer_digits, scale = decimal_dimensions(value=result)
        self.valid_count += 1
        self.max_integer_digits = max(self.max_integer_digits, integer_digits)
        self.max_scale = max(self.max_scale, scale)

    def merge(self, evidence: DecimalLogicalEvidence) -> None:
        counts: LogicalCounts = evidence.counts
        self.valid_count += counts.valid_count
        self.failures[DecimalFailure.PHYSICAL_MISMATCH] += counts.physical_mismatch_count
        self.failures[DecimalFailure.INVALID_SYNTAX] += counts.invalid_syntax_count
        self.failures[DecimalFailure.INVALID_VALUE] += counts.invalid_value_count

        if evidence.shape is not None:
            self.max_integer_digits = max(
                self.max_integer_digits, evidence.shape.max_integer_digits
            )
            self.max_scale = max(self.max_scale, evidence.shape.max_scale)

    def finish(self) -> DecimalLogicalEvidence:
        counts = LogicalCounts(
            non_null_count=self.valid_count + self.failures.total(),
            valid_count=self.valid_count,
            physical_mismatch_count=self.failures[DecimalFailure.PHYSICAL_MISMATCH],
            invalid_syntax_count=self.failures[DecimalFailure.INVALID_SYNTAX],
            invalid_value_count=self.failures[DecimalFailure.INVALID_VALUE],
            unsupported_precision_count=0,
        )
        shape: DecimalShape | None = (
            DecimalShape(
                max_integer_digits=self.max_integer_digits,
                max_scale=self.max_scale,
            )
            if self.valid_count > 0
            else None
        )
        return DecimalLogicalEvidence(counts=counts, shape=shape)


def profile_decimal_values(values: Iterable[object]) -> DecimalLogicalEvidence:

    accumulator = _DecimalAccumulator()
    for value in values:
        accumulator.observe(value)

    return accumulator.finish()


def merge_decimal_evidence(
    partitions: Iterable[DecimalLogicalEvidence],
) -> DecimalLogicalEvidence:

    accumulator = _DecimalAccumulator()
    for evidence in partitions:
        accumulator.merge(evidence)

    return accumulator.finish()
