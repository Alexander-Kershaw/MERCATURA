from _hashlib import HASH
from collections.abc import Callable, Iterator
from hashlib import sha256
from itertools import combinations
from math import comb, prod
from pathlib import Path
from sys import getsizeof
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, model_validator

from mercatura.discovery.catalogue_schema import CatalogueDataset, DiscoveryCatalogue
from mercatura.discovery.observed import parse_jsonl_record
from mercatura.profiling.key_engine import (
    MAX_JSONL_RECORD_BYTES,
    KeyScanLimits,
    KeyScanResourceLimitError,
    SingleColumnKeyPlan,
    SkippedKeyField,
    plan_single_column_keys,
    profile_single_column_keys,
)
from mercatura.profiling.key_schema import (
    Count,
    KeyColumn,
    KeyCounts,
    KeyDiscoveryPolicy,
    KeyDiscoveryProfile,
    KeyEvidence,
)
from mercatura.profiling.model import DatasetProfile

MAX_SEARCH_SETS = 4096
PruningReason = Literal[
    "EMPTY_POPULATION",
    "INCOMPLETE_SINGLETON",
    "UNIQUE_PROPER_SUBSET",
    "CARDINALITY_UPPER_BOUND",
]


class PrunedKeySet(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    column_names: tuple[str, ...]
    reason: PruningReason


def _check_scope_size(column_count: int, max_width: int) -> None:
    if sum(comb(column_count, width) for width in range(1, max_width + 1)) > MAX_SEARCH_SETS:
        raise KeyScanResourceLimitError("key search scope exceeds combination limit")


def _composites(columns: tuple[KeyColumn, ...], max_width: int) -> Iterator[tuple[KeyColumn, ...]]:
    for width in range(2, max_width + 1):
        yield from combinations(iterable=columns, r=width)


def _proper_subsets(names: tuple[str, ...]) -> Iterator[tuple[str, ...]]:
    for width in range(1, len(names)):
        yield from combinations(iterable=names, r=width)


def _pruning_reason(
    names: tuple[str, ...], measured: dict[tuple[str, ...], KeyEvidence], rows: int
) -> PruningReason | None:
    if rows == 0:
        return "EMPTY_POPULATION"

    singletons: tuple[KeyCounts, ...] = tuple(measured[(name,)].counts for name in names)
    if any(counts.eligible_row_count != rows for counts in singletons):
        return "INCOMPLETE_SINGLETON"

    for subset in _proper_subsets(names):
        evidence: KeyEvidence | None = measured.get(subset)
        if evidence is not None and evidence.counts.status == "OBSERVED_UNIQUE":
            return "UNIQUE_PROPER_SUBSET"

    if prod(counts.distinct_tuple_count for counts in singletons) < rows:
        return "CARDINALITY_UPPER_BOUND"

    return None


class KeySearchProfile(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    schema_version: Literal[1] = 1
    search_policy_version: Literal["mercatura-minimal-key-v1"] = "mercatura-minimal-key-v1"
    profile: KeyDiscoveryProfile
    supported_columns: tuple[KeyColumn, ...]
    skipped_fields: tuple[SkippedKeyField, ...]
    pruned: tuple[PrunedKeySet, ...]

    @model_validator(mode="after")
    def validate_search(self) -> Self:
        names: tuple[str, ...] = tuple(column.name for column in self.supported_columns)
        skipped: tuple[str, ...] = tuple(item.name for item in self.skipped_fields)
        if names != tuple(sorted(set(names))) or skipped != tuple(sorted(set(skipped))):
            raise ValueError("key search scope must contain canonical unique field names")

        if set(names) & set(skipped) or set(names) | set(skipped) != {
            item.name for item in self.profile.presence.fields
        }:
            raise ValueError("key search scope does not partition presence fields")

        max_width: int = self.profile.policy.max_key_width
        try:
            _check_scope_size(column_count=len(names), max_width=max_width)
        except KeyScanResourceLimitError as error:
            raise ValueError(str(object=error)) from error

        measured: dict[tuple[str, ...], KeyEvidence] = {
            item.column_names: item for item in self.profile.assessments
        }
        singleton_columns: tuple[KeyColumn, ...] = tuple(
            item.columns[0] for item in self.profile.assessments if len(item.columns) == 1
        )
        if singleton_columns != self.supported_columns:
            raise ValueError("key search requires every supported singleton assessment")

        seen: set[tuple[str, ...]] = {(name,) for name in names}
        expected_pruned: list[PrunedKeySet] = []
        rows: int = self.profile.presence.row_count
        for columns in _composites(columns=self.supported_columns, max_width=max_width):
            key: tuple[str, ...] = tuple(column.name for column in columns)
            reason = _pruning_reason(key, measured, rows)
            item: KeyEvidence | None = measured.get(key)
            if reason is not None:
                if item is not None:
                    raise ValueError("key search measured a set that must be pruned")

                expected_pruned.append(PrunedKeySet(column_names=key, reason=reason))
                continue

            if item is None:
                raise ValueError("key search omitted an unpruned column set")

            if item.columns != columns or item.counts.eligible_row_count != rows:
                raise ValueError("composite evidence has inconsistent scope or eligibility")

            lower: Count = max(
                measured[subset].counts.distinct_tuple_count
                for subset in _proper_subsets(names=key)
                if subset in measured
            )
            upper: int = min(
                rows, prod(measured[(name,)].counts.distinct_tuple_count for name in key)
            )
            if not lower <= item.counts.distinct_tuple_count <= upper:
                raise ValueError("composite distinct count violates projection bounds")

            seen.add(key)

        if seen != set(measured) or tuple(expected_pruned) != self.pruned:
            raise ValueError("key search manifest differs from the deterministic search scope")

        return self

    @property
    def minimal_keys(self) -> tuple[KeyEvidence, ...]:
        return tuple(
            item for item in self.profile.assessments if item.counts.status == "OBSERVED_UNIQUE"
        )

    @property
    def search_set_count(self) -> int:
        return len(self.profile.assessments) + len(self.pruned)


def _complete_search(
    singletons: KeyDiscoveryProfile,
    plan: SingleColumnKeyPlan,
    measure: Callable[[tuple[KeyColumn, ...]], KeyEvidence],
) -> KeySearchProfile:
    policy: KeyDiscoveryPolicy = singletons.policy
    _check_scope_size(len(plan.columns), policy.max_key_width)
    if tuple(item.columns for item in singletons.assessments) != tuple(
        (column,) for column in plan.columns
    ):
        raise ValueError("singleton assessments differ from the catalogue key plan")

    measured: dict[tuple[str, ...], KeyEvidence] = {
        item.column_names: item for item in singletons.assessments
    }
    pruned: list[PrunedKeySet] = []
    for columns in _composites(columns=plan.columns, max_width=policy.max_key_width):
        names = tuple(column.name for column in columns)
        reason = _pruning_reason(names, measured, singletons.presence.row_count)
        if reason is not None:
            pruned.append(PrunedKeySet(column_names=names, reason=reason))
            continue

        if len(measured) >= policy.max_assessments:
            raise KeyScanResourceLimitError("key search assessment budget exceeded")

        evidence: KeyEvidence = measure(columns)
        if evidence.columns != columns:
            raise ValueError("composite measurement returned a different column set")

        measured[names] = evidence

    return KeySearchProfile(
        profile=KeyDiscoveryProfile(
            policy=policy,
            presence=singletons.presence,
            assessments=tuple(measured.values()),
        ),
        supported_columns=plan.columns,
        skipped_fields=plan.skipped,
        pruned=tuple(pruned),
    )


def _typed_component(value: object, column: KeyColumn) -> str | int:
    if column.kind == "string" and isinstance(value, str):
        return value

    if column.kind == "integer" and isinstance(value, int) and not isinstance(value, bool):
        return value

    raise ValueError("composite scan encountered an ineligible key component")


def _measure_composite(
    dataset: CatalogueDataset,
    source_path: Path,
    presence: DatasetProfile,
    columns: tuple[KeyColumn, ...],
    limits: KeyScanLimits,
) -> KeyEvidence:

    groups: dict[tuple[str | int, ...], bool] = {}
    duplicate_groups = 0
    retained_bytes = 0
    digest: HASH = sha256()
    size = 0
    rows = 0
    with source_path.open(mode="rb") as source:
        while line := source.readline(MAX_JSONL_RECORD_BYTES + 1):
            if len(line) > MAX_JSONL_RECORD_BYTES:
                raise KeyScanResourceLimitError("composite JSONL record exceeds execution limit")

            digest.update(line)
            rows += 1
            size += len(line)
            record: dict[str, object] = parse_jsonl_record(line, path=source_path, line_number=rows)
            key: tuple[str | int, ...] = tuple(
                _typed_component(record.get(column.name), column) for column in columns
            )
            previous: bool | None = groups.get(key)
            if previous is None:
                if len(groups) >= limits.max_distinct_values:
                    raise KeyScanResourceLimitError("composite distinct entry budget exceeded")

                charge: int = getsizeof(key) + sum(getsizeof(value) for value in key)
                if retained_bytes + charge > limits.max_key_object_bytes:
                    raise KeyScanResourceLimitError("composite key object byte budget exceeded")

                retained_bytes += charge
                groups[key] = False
            elif not previous:
                groups[key] = True
                duplicate_groups += 1

    if (
        digest.hexdigest() != presence.source_sha256
        or digest.hexdigest() != dataset.observed.file_sha256
        or size != dataset.observed.file_size_bytes
    ):
        raise ValueError("source file fingerprint mismatch during composite key profiling")

    if rows != presence.row_count or rows != dataset.observed.row_count:
        raise ValueError("composite scan row count differs from discovery")

    return KeyEvidence(
        columns=columns,
        counts=KeyCounts(
            row_count=rows,
            missing_row_count=0,
            null_row_count=0,
            physical_mismatch_row_count=0,
            eligible_row_count=rows,
            distinct_tuple_count=len(groups),
            duplicate_group_count=duplicate_groups,
        ),
    )


def profile_candidate_keys(
    catalogue: DiscoveryCatalogue,
    *,
    estate_directory: Path,
    qualified_name: str,
    policy: KeyDiscoveryPolicy | None = None,
    limits: KeyScanLimits | None = None,
) -> KeySearchProfile:

    if policy is None:
        policy = KeyDiscoveryPolicy()

    if limits is None:
        limits = KeyScanLimits()

    dataset: CatalogueDataset = catalogue.payload.get_dataset(qualified_name)
    plan: SingleColumnKeyPlan = plan_single_column_keys(dataset, policy=policy)
    _check_scope_size(column_count=len(plan.columns), max_width=policy.max_key_width)
    singletons: KeyDiscoveryProfile = profile_single_column_keys(
        catalogue,
        estate_directory=estate_directory,
        qualified_name=qualified_name,
        policy=policy,
        limits=limits,
    )
    path: Path = estate_directory / "data" / dataset.observed.file_name

    def measure(columns: tuple[KeyColumn, ...]) -> KeyEvidence:
        return _measure_composite(
            dataset, source_path=path, presence=singletons.presence, columns=columns, limits=limits
        )

    return _complete_search(singletons, plan, measure)
