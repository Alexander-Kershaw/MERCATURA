from _hashlib import HASH
from dataclasses import dataclass, field
from datetime import date
from hashlib import sha256
from pathlib import Path
from typing import Literal, Protocol

from mercatura.discovery.catalogue_schema import CatalogueDataset, DiscoveryCatalogue
from mercatura.discovery.observed import parse_jsonl_record
from mercatura.discovery.observed_schema import ObservedField
from mercatura.discovery.schema import TypeDescriptor
from mercatura.profiling.logical_decimal import DecimalAccumulator
from mercatura.profiling.logical_literal import LiteralInterpreter
from mercatura.profiling.logical_outcomes import LogicalOutcome, LogicalOutcomeCounter
from mercatura.profiling.logical_schema import (
    DateLogicalEvidence,
    DecimalLogicalEvidence,
    LiteralLogicalEvidence,
    LogicalEvidence,
    LogicalFieldProfile,
    LogicalPolicy,
    LogicalProfile,
    LogicalSkipReason,
    TimestampLogicalEvidence,
)
from mercatura.profiling.logical_temporal import TimestampAccumulator, interpret_date
from mercatura.profiling.model import DatasetProfile

MAX_JSONL_RECORD_BYTES = 8 * 1024 * 1024


class LogicalScanResourceLimitError(RuntimeError):
    """A source record exceeds the logical scanning execution budget."""


class _Accumulator(Protocol):
    def observe(self, value: object) -> None: ...

    def finish(self) -> LogicalEvidence: ...


@dataclass(slots=True)
class _DateAccumulator:
    counter: LogicalOutcomeCounter = field(default_factory=LogicalOutcomeCounter)

    def observe(self, value: object) -> None:
        result: date | LogicalOutcome = interpret_date(value)
        self.counter.add(
            outcome=result if isinstance(result, LogicalOutcome) else LogicalOutcome.VALID
        )

    def finish(self) -> DateLogicalEvidence:
        return DateLogicalEvidence(counts=self.counter.finish())


@dataclass(slots=True)
class _LiteralAccumulator:
    interpreter: LiteralInterpreter
    counter: LogicalOutcomeCounter = field(default_factory=LogicalOutcomeCounter)

    def observe(self, value: object) -> None:
        self.counter.add(outcome=self.interpreter.interpret(value))

    def finish(self) -> LiteralLogicalEvidence:
        return LiteralLogicalEvidence(
            counts=self.counter.finish(),
            allowed_values=self.interpreter.allowed_values,
        )


def _non_null_members(descriptor: TypeDescriptor) -> tuple[TypeDescriptor, ...]:
    if descriptor.kind == "null":
        return ()

    if descriptor.kind == "literal" and descriptor.literal_values == (None,):
        return ()

    if descriptor.kind == "union" and descriptor.arguments:
        return tuple(
            member
            for argument in descriptor.arguments
            for member in _non_null_members(descriptor=argument)
        )

    return (descriptor,)


def _resolve(descriptor: TypeDescriptor) -> _Accumulator | LogicalSkipReason:
    members: tuple[TypeDescriptor, ...] = _non_null_members(descriptor)
    if not members:
        return "NOT_APPLICABLE"

    if len(members) != 1:
        return "UNSUPPORTED_DECLARATION"

    member: TypeDescriptor = members[0]
    if member.kind == "decimal":
        return DecimalAccumulator()

    if member.kind == "date":
        return _DateAccumulator()

    if member.kind == "datetime":
        return TimestampAccumulator(counter=LogicalOutcomeCounter())

    if member.kind == "literal":
        vocabulary: tuple[str | int | bool, ...] = tuple(
            value for value in member.literal_values if value is not None
        )
        if not vocabulary:
            return "UNSUPPORTED_DECLARATION"

        return _LiteralAccumulator(interpreter=LiteralInterpreter(allowed_values=vocabulary))

    if member.kind == "union":
        return "UNSUPPORTED_DECLARATION"

    return "NOT_APPLICABLE"


@dataclass(slots=True)
class _FieldState:
    assessment: _Accumulator | LogicalSkipReason
    present_count: int = 0
    null_count: int = 0

    def observe(self, value: object) -> None:
        self.present_count += 1
        if value is None:
            self.null_count += 1
        elif not isinstance(self.assessment, str):
            self.assessment.observe(value)

    def finish(self, name: str) -> LogicalFieldProfile:
        if isinstance(self.assessment, str):
            return LogicalFieldProfile(name=name, skip_reason=self.assessment)

        return LogicalFieldProfile(name=name, evidence=self.assessment.finish())


def _build_states(
    dataset: CatalogueDataset,
    presence: DatasetProfile,
) -> dict[str, _FieldState]:
    declared: dict[str, TypeDescriptor] = {
        field.name: field.data_type for field in dataset.declared.fields
    }
    observed: dict[str, ObservedField] = {field.name: field for field in dataset.observed.fields}
    expected_names: set[str] = set(declared) | set(observed)
    if {field.name for field in presence.fields} != expected_names:
        raise ValueError("logical presence field coverage differs from catalogue")

    if presence.row_count != dataset.observed.row_count:
        raise ValueError("logical presence row count differs from catalogue")

    states: dict[str, _FieldState] = {}
    for presence_field in presence.fields:
        name: str = presence_field.name
        observation: ObservedField | None = observed.get(name)
        expected_present: int = observation.present_count if observation is not None else 0
        expected_null: int = observation.null_count if observation is not None else 0
        if (
            presence_field.present_count != expected_present
            or presence_field.null_count != expected_null
        ):
            raise ValueError("logical presence counts differ from catalogue")

        descriptor: TypeDescriptor | None = declared.get(name)
        assessment: (
            _Accumulator
            | Literal["UNDECLARED"]
            | Literal["NOT_APPLICABLE"]
            | Literal["UNSUPPORTED_DECLARATION"]
        ) = _resolve(descriptor) if descriptor is not None else "UNDECLARED"
        states[name] = _FieldState(assessment=assessment)

    return states


def _scan_logical_fields(
    dataset: CatalogueDataset,
    source_path: Path,
    presence: DatasetProfile,
) -> tuple[LogicalFieldProfile, ...]:
    states: dict[str, _FieldState] = _build_states(dataset, presence)
    digest: HASH = sha256()
    size = 0
    row_count = 0

    with source_path.open(mode="rb") as source:
        while line := source.readline(MAX_JSONL_RECORD_BYTES + 1):
            if len(line) > MAX_JSONL_RECORD_BYTES:
                raise LogicalScanResourceLimitError("logical JSONL record exceeds execution limit")

            digest.update(line)
            size += len(line)
            row_count += 1
            record: dict[str, object] = parse_jsonl_record(
                line, path=source_path, line_number=row_count
            )

            for name, value in record.items():
                state: _FieldState | None = states.get(name)
                if state is None:
                    raise ValueError("logical scan encountered a field outside the catalogue")

                state.observe(value)

    actual_digest: str = digest.hexdigest()
    if (
        actual_digest != presence.source_sha256
        or actual_digest != dataset.observed.file_sha256
        or size != dataset.observed.file_size_bytes
    ):
        raise ValueError("source file fingerprint mismatch during logical profiling")

    if row_count != presence.row_count:
        raise ValueError("logical scan row count differs from presence profile")

    for presence_field in presence.fields:
        state = states[presence_field.name]
        if (
            state.present_count != presence_field.present_count
            or state.null_count != presence_field.null_count
        ):
            raise ValueError("logical scan field counts differ from presence profile")

    return tuple(states[name].finish(name) for name in sorted(states))


def profile_logical_dataset(
    catalogue: DiscoveryCatalogue,
    *,
    estate_directory: Path,
    qualified_name: str,
    policy: LogicalPolicy | None = None,
) -> LogicalProfile:

    from mercatura.profiling.engine import profile_dataset

    if policy is None:
        policy = LogicalPolicy()

    dataset: CatalogueDataset = catalogue.payload.get_dataset(qualified_name)
    presence: DatasetProfile = profile_dataset(
        catalogue,
        estate_directory=estate_directory,
        qualified_name=qualified_name,
        policy=policy.presence_policy,
    )
    source_path: Path = estate_directory / "data" / dataset.observed.file_name

    return LogicalProfile(
        policy=policy,
        presence=presence,
        fields=_scan_logical_fields(dataset, source_path, presence),
    )


def validate_logical_scope(dataset: CatalogueDataset, report: LogicalProfile) -> None:
    states: dict[str, _FieldState] = _build_states(dataset=dataset, presence=report.presence)
    observed: dict[str, ObservedField] = {item.name: item for item in dataset.observed.fields}
    for field_profile in report.fields:
        expected: LogicalFieldProfile = states[field_profile.name].finish(name=field_profile.name)
        if expected.skip_reason != field_profile.skip_reason:
            raise ValueError(f"logical skip reason differs from catalogue: {field_profile.name}")

        evidence: (
            DecimalLogicalEvidence
            | DateLogicalEvidence
            | TimestampLogicalEvidence
            | LiteralLogicalEvidence
            | None
        ) = field_profile.evidence
        planned: (
            DecimalLogicalEvidence
            | DateLogicalEvidence
            | TimestampLogicalEvidence
            | LiteralLogicalEvidence
            | None
        ) = expected.evidence
        if evidence is None:
            continue

        if planned is None or planned.kind != evidence.kind:
            raise ValueError(f"logical evidence kind differs from catalogue: {field_profile.name}")

        physical_types: set[str] = {"string"}
        if isinstance(planned, LiteralLogicalEvidence):
            if not isinstance(evidence, LiteralLogicalEvidence) or tuple(
                (type(value), value) for value in planned.allowed_values
            ) != tuple((type(value), value) for value in evidence.allowed_values):
                raise ValueError(
                    f"logical literal vocabulary differs from catalogue: {field_profile.name}"
                )

            literal_types: dict[type, str] = {str: "string", int: "integer", bool: "boolean"}
            physical_types = {literal_types[type(value)] for value in planned.allowed_values}

        observation: ObservedField | None = observed.get(field_profile.name)
        mismatches: int = (
            sum(
                item.count
                for item in observation.type_counts
                if item.kind != "null" and item.kind not in physical_types
            )
            if observation is not None
            else 0
        )
        if evidence.counts.physical_mismatch_count != mismatches:
            raise ValueError(
                f"logical physical mismatches differ from catalogue: {field_profile.name}"
            )
