import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta, timezone
from typing import Any

from mercatura.profiling.logical_outcomes import LogicalOutcome, LogicalOutcomeCounter
from mercatura.profiling.logical_schema import DateLogicalEvidence, TimestampLogicalEvidence

MAX_TEMPORAL_TEXT_LENGTH = 4096
MAX_TIMESTAMP_FRACTIONAL_DIGITS = 6

_DATE_PATTERN = r"[0-9]{4}-[0-9]{2}-[0-9]{2}"
_DATE: re.Pattern[str] = re.compile(pattern=_DATE_PATTERN)
_TIMESTAMP: re.Pattern[str] = re.compile(
    pattern=rf"(?P<base>{_DATE_PATTERN}T[0-9]{{2}}:[0-9]{{2}}:[0-9]{{2}})"
    r"(?:\.(?P<fraction>[0-9]+))?(?P<offset>Z|[+-][0-9]{2}:[0-9]{2})?"
)


class TemporalResourceLimitError(RuntimeError):
    """The observation exceeds the temporal interpretation execution budget."""


@dataclass(frozen=True, slots=True)
class InterpretedTimestamp:
    value: datetime
    fractional_digits: int


def _temporal_text(value: object) -> str | LogicalOutcome:
    if value is None:
        raise ValueError("temporal interpretation requires a non-null observation")

    if not isinstance(value, str):
        return LogicalOutcome.PHYSICAL_MISMATCH

    if len(value) > MAX_TEMPORAL_TEXT_LENGTH:
        raise TemporalResourceLimitError("temporal text length exceeds execution limit")

    return value


def interpret_date(value: object) -> date | LogicalOutcome:
    text: str | LogicalOutcome = _temporal_text(value)
    if isinstance(text, LogicalOutcome):
        return text

    if _DATE.fullmatch(string=text) is None:
        return LogicalOutcome.INVALID_SYNTAX

    try:
        return date.fromisoformat(text)
    except ValueError:
        return LogicalOutcome.INVALID_VALUE


def interpret_timestamp(value: object) -> InterpretedTimestamp | LogicalOutcome:
    text: str | LogicalOutcome = _temporal_text(value)
    if isinstance(text, LogicalOutcome):
        return text

    match: re.Match[str] | None = _TIMESTAMP.fullmatch(string=text)
    if match is None:
        return LogicalOutcome.INVALID_SYNTAX

    try:
        base: datetime = datetime.fromisoformat(match.group("base"))
    except ValueError:
        return LogicalOutcome.INVALID_VALUE

    offset: str | Any = match.group("offset")
    zone: timezone | None = None
    if offset == "Z":
        zone = UTC
    elif offset is not None:
        hours = int(offset[1:3])
        minutes = int(offset[4:6])
        if hours > 23 or minutes > 59 or offset == "-00:00":
            return LogicalOutcome.INVALID_VALUE

        magnitude: int = hours * 60 + minutes
        signed_minutes: int = -magnitude if offset.startswith("-") else magnitude
        zone = timezone(offset=timedelta(minutes=signed_minutes))

    fraction: str | Any = match.group("fraction") or ""
    if len(fraction) > MAX_TIMESTAMP_FRACTIONAL_DIGITS:
        return LogicalOutcome.UNSUPPORTED_PRECISION

    microsecond = int(fraction.ljust(MAX_TIMESTAMP_FRACTIONAL_DIGITS, "0"))
    return InterpretedTimestamp(
        value=base.replace(microsecond=microsecond, tzinfo=zone),
        fractional_digits=len(fraction),
    )


def profile_date_values(values: Iterable[object]) -> DateLogicalEvidence:
    counter = LogicalOutcomeCounter()
    for value in values:
        result: date | LogicalOutcome = interpret_date(value)
        counter.add(outcome=result if isinstance(result, LogicalOutcome) else LogicalOutcome.VALID)

    return DateLogicalEvidence(counts=counter.finish())


def merge_date_evidence(partitions: Iterable[DateLogicalEvidence]) -> DateLogicalEvidence:
    counter = LogicalOutcomeCounter()
    for evidence in partitions:
        counter.merge(counts=evidence.counts)

    return DateLogicalEvidence(counts=counter.finish())


@dataclass(slots=True)
class _TimestampAccumulator:
    counter: LogicalOutcomeCounter
    offset_aware_count: int = 0
    naive_count: int = 0
    max_fractional_digits: int | None = None

    def observe(self, value: object) -> None:
        result: InterpretedTimestamp | LogicalOutcome = interpret_timestamp(value)
        if isinstance(result, LogicalOutcome):
            self.counter.add(result)
            return

        self.counter.add(outcome=LogicalOutcome.VALID)
        if result.value.tzinfo is None:
            self.naive_count += 1
        else:
            self.offset_aware_count += 1

        self.max_fractional_digits = max(self.max_fractional_digits or 0, result.fractional_digits)

    def merge(self, evidence: TimestampLogicalEvidence) -> None:
        self.counter.merge(counts=evidence.counts)
        self.offset_aware_count += evidence.offset_aware_count
        self.naive_count += evidence.naive_count

        if evidence.max_fractional_digits is not None:
            self.max_fractional_digits = max(
                self.max_fractional_digits or 0, evidence.max_fractional_digits
            )

    def finish(self) -> TimestampLogicalEvidence:
        return TimestampLogicalEvidence(
            counts=self.counter.finish(),
            offset_aware_count=self.offset_aware_count,
            naive_count=self.naive_count,
            max_fractional_digits=self.max_fractional_digits,
        )


def profile_timestamp_values(values: Iterable[object]) -> TimestampLogicalEvidence:
    accumulator = _TimestampAccumulator(counter=LogicalOutcomeCounter())
    for value in values:
        accumulator.observe(value)

    return accumulator.finish()


def merge_timestamp_evidence(
    partitions: Iterable[TimestampLogicalEvidence],
) -> TimestampLogicalEvidence:
    accumulator = _TimestampAccumulator(counter=LogicalOutcomeCounter())
    for evidence in partitions:
        accumulator.merge(evidence)

    return accumulator.finish()
