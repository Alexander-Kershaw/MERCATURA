from _hashlib import HASH
from dataclasses import dataclass, field
from hashlib import sha256
from pathlib import Path
from sys import getsizeof
from typing import Literal

from mercatura.discovery.catalogue_schema import CatalogueDataset, DiscoveryCatalogue
from mercatura.discovery.observed import parse_jsonl_record
from mercatura.discovery.observed_schema import ObservedField
from mercatura.discovery.schema import TypeDescriptor
from mercatura.profiling.key_schema import (
    KeyColumn,
    KeyCounts,
    KeyDiscoveryPolicy,
    KeyDiscoveryProfile,
    KeyEvidence,
    KeyKind,
)
from mercatura.profiling.model import DatasetProfile

MAX_JSONL_RECORD_BYTES = 8 * 1024 * 1024
KeySkipReason = Literal["UNDECLARED", "UNSUPPORTED_DECLARATION"]


class KeyScanResourceLimitError(RuntimeError):
    """Exact assessment could not complete within an execution budget."""


@dataclass(frozen=True, slots=True)
class KeyScanLimits:
    max_distinct_values: int = 2_000_000
    max_key_object_bytes: int = 128 * 1024 * 1024

    def __post_init__(self) -> None:
        for limit in (self.max_distinct_values, self.max_key_object_bytes):
            if type(limit) is not int or limit < 1:
                raise ValueError("key scan limits must be positive integers")


@dataclass(frozen=True, slots=True)
class SkippedKeyField:
    name: str
    reason: KeySkipReason


@dataclass(frozen=True, slots=True)
class SingleColumnKeyPlan:
    columns: tuple[KeyColumn, ...]
    skipped: tuple[SkippedKeyField, ...]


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


def _resolve_key_kind(descriptor: TypeDescriptor) -> KeyKind | None:
    members: tuple[TypeDescriptor, ...] = _non_null_members(descriptor)
    if len(members) != 1:
        return None

    kind = members[0].kind
    if kind == "string" or kind == "integer":
        return kind

    return None


def plan_single_column_keys(
    dataset: CatalogueDataset, *, policy: KeyDiscoveryPolicy | None = None
) -> SingleColumnKeyPlan:

    if policy is None:
        policy = KeyDiscoveryPolicy()

    declared: dict[str, TypeDescriptor] = {
        item.name: item.data_type for item in dataset.declared.fields
    }
    names: list[str] = sorted(set(declared) | {item.name for item in dataset.observed.fields})
    columns: list[KeyColumn] = []
    skipped: list[SkippedKeyField] = []
    for name in names:
        descriptor: TypeDescriptor | None = declared.get(name)
        if descriptor is None:
            skipped.append(SkippedKeyField(name=name, reason="UNDECLARED"))
            continue

        kind: Literal["string"] | Literal["integer"] | None = _resolve_key_kind(descriptor)
        if kind is None:
            skipped.append(SkippedKeyField(name=name, reason="UNSUPPORTED_DECLARATION"))
        else:
            columns.append(KeyColumn(name=name, kind=kind))

    if len(columns) > policy.max_assessments:
        raise KeyScanResourceLimitError("single-column key assessment budget exceeded")

    return SingleColumnKeyPlan(columns=tuple(columns), skipped=tuple(skipped))


@dataclass(slots=True)
class _GroupBudget:
    limits: KeyScanLimits
    entries: int = 0
    key_object_bytes: int = 0

    def reserve(self, value: str | int) -> None:
        size: int = getsizeof(value)
        if self.entries + 1 > self.limits.max_distinct_values:
            raise KeyScanResourceLimitError("distinct key entry budget exceeded")

        if self.key_object_bytes + size > self.limits.max_key_object_bytes:
            raise KeyScanResourceLimitError("key object byte budget exceeded")

        self.entries += 1
        self.key_object_bytes += size


@dataclass(slots=True)
class _SingleColumnState:
    column: KeyColumn
    groups: dict[str | int, bool] = field(default_factory=dict)
    eligible_count: int = 0
    duplicate_group_count: int = 0

    def observe(self, value: object, budget: _GroupBudget) -> None:
        if self.column.kind == "string":
            if not isinstance(value, str):
                return
        elif not isinstance(value, int) or isinstance(value, bool):
            return

        previous: bool | None = self.groups.get(value)
        if previous is None:
            budget.reserve(value)
            self.groups[value] = False
        elif not previous:
            self.groups[value] = True
            self.duplicate_group_count += 1

        self.eligible_count += 1

    def finish(self, *, rows: int, present: int, nulls: int) -> KeyEvidence:
        return KeyEvidence(
            columns=(self.column,),
            counts=KeyCounts(
                row_count=rows,
                missing_row_count=rows - present,
                null_row_count=nulls,
                physical_mismatch_row_count=present - nulls - self.eligible_count,
                eligible_row_count=self.eligible_count,
                distinct_tuple_count=len(self.groups),
                duplicate_group_count=self.duplicate_group_count,
            ),
        )


def _scan_single_column_keys(
    dataset: CatalogueDataset,
    source_path: Path,
    presence: DatasetProfile,
    plan: SingleColumnKeyPlan,
    limits: KeyScanLimits,
) -> tuple[KeyEvidence, ...]:
    observed: dict[str, ObservedField] = {item.name: item for item in dataset.observed.fields}
    expected_names: set[str] = set(observed) | {item.name for item in dataset.declared.fields}
    if {item.name for item in presence.fields} != expected_names:
        raise ValueError("key presence field coverage differs from catalogue")

    if (
        presence.qualified_name != dataset.qualified_name
        or presence.source_sha256 != dataset.observed.file_sha256
        or presence.row_count != dataset.observed.row_count
    ):
        raise ValueError("key presence snapshot differs from catalogue")

    present: dict[str, int] = dict.fromkeys(expected_names, 0)
    nulls: dict[str, int] = dict.fromkeys(expected_names, 0)
    for item in presence.fields:
        original: ObservedField | None = observed.get(item.name)
        expected_present: int = original.present_count if original is not None else 0
        expected_nulls: int = original.null_count if original is not None else 0
        if (
            item.present_count != expected_present
            or item.null_count != expected_nulls
            or item.missing_count != presence.row_count - expected_present
        ):
            raise ValueError("key presence counts differ from catalogue")

    states: dict[str, _SingleColumnState] = {
        column.name: _SingleColumnState(column) for column in plan.columns
    }
    budget = _GroupBudget(limits)
    digest: HASH = sha256()
    size = 0
    rows = 0

    with source_path.open(mode="rb") as source:
        while line := source.readline(MAX_JSONL_RECORD_BYTES + 1):
            if len(line) > MAX_JSONL_RECORD_BYTES:
                raise KeyScanResourceLimitError("key JSONL record exceeds execution limit")

            digest.update(line)
            size += len(line)
            rows += 1
            record: dict[str, object] = parse_jsonl_record(line, path=source_path, line_number=rows)

            for name, value in record.items():
                if name not in present:
                    raise ValueError("key scan encountered a field outside the catalogue")

                present[name] += 1
                if value is None:
                    nulls[name] += 1
                elif (state := states.get(name)) is not None:
                    state.observe(value, budget)

    if digest.hexdigest() != presence.source_sha256 or size != dataset.observed.file_size_bytes:
        raise ValueError("source file fingerprint mismatch during key profiling")

    if rows != presence.row_count:
        raise ValueError("key scan row count differs from presence profile")

    for item in presence.fields:
        if present[item.name] != item.present_count or nulls[item.name] != item.null_count:
            raise ValueError("key scan field counts differ from presence profile")

    evidence: list[KeyEvidence] = []
    for name, state in states.items():
        observation: ObservedField | None = observed.get(name)
        expected_eligible: int = (
            sum(item.count for item in observation.type_counts if item.kind == state.column.kind)
            if observation is not None
            else 0
        )
        if state.eligible_count != expected_eligible:
            raise ValueError("key physical eligibility differs from catalogue type evidence")

        evidence.append(state.finish(rows=rows, present=present[name], nulls=nulls[name]))

    return tuple(evidence)


def profile_single_column_keys(
    catalogue: DiscoveryCatalogue,
    *,
    estate_directory: Path,
    qualified_name: str,
    policy: KeyDiscoveryPolicy | None = None,
    limits: KeyScanLimits | None = None,
) -> KeyDiscoveryProfile:

    from mercatura.profiling.engine import profile_dataset

    if policy is None:
        policy = KeyDiscoveryPolicy()

    if limits is None:
        limits = KeyScanLimits()

    dataset: CatalogueDataset = catalogue.payload.get_dataset(qualified_name)
    plan: SingleColumnKeyPlan = plan_single_column_keys(dataset, policy=policy)
    presence: DatasetProfile = profile_dataset(
        catalogue,
        estate_directory=estate_directory,
        qualified_name=qualified_name,
        policy=policy.presence_policy,
    )
    if (
        presence.catalogue_id != catalogue.catalogue_id
        or presence.simulation_id != catalogue.payload.simulation_id
    ):
        raise ValueError("key presence catalogue identity mismatch")

    return KeyDiscoveryProfile(
        policy=policy,
        presence=presence,
        assessments=_scan_single_column_keys(
            dataset,
            estate_directory / "data" / dataset.observed.file_name,
            presence,
            plan,
            limits,
        ),
    )
