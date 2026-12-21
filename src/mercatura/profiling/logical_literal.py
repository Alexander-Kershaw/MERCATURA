from collections.abc import Iterable

from pydantic.types import StrictBool, StrictInt, StrictStr

from mercatura.profiling.logical_outcomes import LogicalOutcome, LogicalOutcomeCounter
from mercatura.profiling.logical_schema import LiteralLogicalEvidence, NonNullLiteral


def _typed_vocabulary(
    values: tuple[NonNullLiteral, ...],
) -> tuple[tuple[type, NonNullLiteral], ...]:
    return tuple((type(value), value) for value in values)


class LiteralInterpreter:
    def __init__(self, allowed_values: tuple[NonNullLiteral, ...]) -> None:
        validated = LiteralLogicalEvidence(
            counts=LogicalOutcomeCounter().finish(),
            allowed_values=allowed_values,
        )
        self._allowed_values: tuple[StrictStr | StrictInt | StrictBool, ...] = (
            validated.allowed_values
        )
        self._keys: frozenset[tuple[type, StrictStr | StrictInt | StrictBool]] = frozenset(
            _typed_vocabulary(self._allowed_values)
        )
        self._types: frozenset[type[str] | type[int] | type[bool]] = frozenset(
            type(value) for value in self._allowed_values
        )

    @property
    def allowed_values(self) -> tuple[NonNullLiteral, ...]:
        return self._allowed_values

    def interpret(self, value: object) -> LogicalOutcome:
        if value is None:
            raise ValueError("literal interpretation requires a non-null observation")

        if type(value) not in self._types:
            return LogicalOutcome.PHYSICAL_MISMATCH

        if (type(value), value) in self._keys:
            return LogicalOutcome.VALID

        return LogicalOutcome.INVALID_VALUE


def profile_literal_values(
    values: Iterable[object], allowed_values: tuple[NonNullLiteral, ...]
) -> LiteralLogicalEvidence:
    interpreter = LiteralInterpreter(allowed_values)
    counter = LogicalOutcomeCounter()
    for value in values:
        counter.add(outcome=interpreter.interpret(value))

    return LiteralLogicalEvidence(
        counts=counter.finish(),
        allowed_values=interpreter.allowed_values,
    )


def merge_literal_evidence(
    partitions: Iterable[LiteralLogicalEvidence],
    allowed_values: tuple[NonNullLiteral, ...],
) -> LiteralLogicalEvidence:
    interpreter = LiteralInterpreter(allowed_values)
    expected: tuple[tuple[type, StrictStr | StrictInt | StrictBool], ...] = _typed_vocabulary(
        values=interpreter.allowed_values
    )
    counter = LogicalOutcomeCounter()
    for evidence in partitions:
        if _typed_vocabulary(values=evidence.allowed_values) != expected:
            raise ValueError("literal partition vocabulary mismatch")

        counter.merge(counts=evidence.counts)

    return LiteralLogicalEvidence(
        counts=counter.finish(),
        allowed_values=interpreter.allowed_values,
    )
