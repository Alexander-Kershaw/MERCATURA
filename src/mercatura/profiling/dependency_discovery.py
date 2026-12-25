from _hashlib import HASH
from hashlib import sha256
from itertools import combinations
from math import comb
from pathlib import Path
from typing import Annotated, Literal, Never, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from mercatura.discovery.catalogue_schema import CatalogueDataset, DiscoveryCatalogue
from mercatura.discovery.observed import parse_jsonl_record
from mercatura.discovery.observed_schema import ObservedField
from mercatura.profiling.dependency_engine import (
    _ComponentState,
    _DependencyBudget,
    _PopulationState,
    _snapshot,
    _validate_component_evidence,
)
from mercatura.profiling.dependency_schema import (
    DependencySnapshot,
    FunctionalDependencyProfile,
    FunctionalDependencyRequest,
    Name,
)
from mercatura.profiling.key_engine import (
    MAX_JSONL_RECORD_BYTES,
    KeyScanLimits,
    KeyScanResourceLimitError,
    SingleColumnKeyPlan,
    SkippedKeyField,
    plan_single_column_keys,
)
from mercatura.profiling.key_schema import Count, KeyColumn, KeyKind
from mercatura.profiling.key_search import KeySearchProfile
from mercatura.profiling.model import DatasetProfile

DecisionReason = Literal[
    "CANDIDATE",
    "EMPTY_POPULATION",
    "NO_ELIGIBLE_COMPONENT",
    "UNIQUE_DETERMINANT_SUBSET",
]


class FunctionalDependencyDiscoveryPolicy(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    policy_version: Literal["mercatura-fd-discovery-v1"] = "mercatura-fd-discovery-v1"
    max_determinant_width: Annotated[int, Field(strict=True, ge=1, le=3)] = 1
    max_plan_entries: Annotated[int, Field(strict=True, ge=1, le=8192)] = 4096
    max_candidates: Annotated[int, Field(strict=True, ge=1, le=4096)] = 256
    batch_size: Annotated[int, Field(strict=True, ge=1, le=64)] = 4


class DependencyColumnScope(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    column: KeyColumn
    eligible_row_count: Count


class DependencyScope(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    snapshot: DependencySnapshot
    columns: tuple[DependencyColumnScope, ...]
    skipped_fields: tuple[SkippedKeyField, ...]

    @model_validator(mode="after")
    def validate_scope(self) -> Self:
        names: tuple[str, ...] = tuple(item.column.name for item in self.columns)
        skipped: tuple[str, ...] = tuple(item.name for item in self.skipped_fields)
        if (
            names != tuple(sorted(set(names)))
            or skipped != tuple(sorted(set(skipped)))
            or set(names) & set(skipped)
        ):
            raise ValueError("dependency field scope must be unique and canonical")

        if any(item.eligible_row_count > self.snapshot.row_count for item in self.columns):
            raise ValueError("dependency component eligibility exceeds population")

        return self


class FunctionalDependencyDecision(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    request: FunctionalDependencyRequest
    reason: DecisionReason
    witness_columns: tuple[Name, ...] = ()


def _validate_key_scope(scope: DependencyScope, profile: KeySearchProfile) -> None:
    snapshot: DependencySnapshot = scope.snapshot
    presence: DatasetProfile = profile.profile.presence
    if (
        presence.catalogue_id != snapshot.catalogue_id
        or presence.simulation_id != snapshot.simulation_id
        or presence.qualified_name != snapshot.qualified_name
        or presence.source_sha256 != snapshot.source_sha256
        or presence.row_count != snapshot.row_count
    ):
        raise ValueError("dependency key evidence snapshot differs from catalogue")

    if (
        profile.supported_columns != tuple(item.column for item in scope.columns)
        or profile.skipped_fields != scope.skipped_fields
    ):
        raise ValueError("dependency key evidence field scope differs from catalogue")

    singletons: dict[str, Count] = {
        item.column_names[0]: item.counts.eligible_row_count
        for item in profile.profile.assessments
        if len(item.columns) == 1
    }
    if any(singletons.get(item.column.name) != item.eligible_row_count for item in scope.columns):
        raise ValueError("dependency key evidence eligibility differs from catalogue")


def _build_decisions(
    scope: DependencyScope,
    policy: FunctionalDependencyDiscoveryPolicy,
    key_profile: KeySearchProfile | None,
) -> tuple[FunctionalDependencyDecision, ...]:
    names: tuple[str, ...] = tuple(item.column.name for item in scope.columns)
    n: int = len(names)
    max_width: int = min(policy.max_determinant_width, n - 1)
    size: int = sum(comb(n, width) * (n - width) for width in range(1, max_width + 1))
    if size > policy.max_plan_entries:
        raise KeyScanResourceLimitError("dependency plan entry budget exceeded")

    empty_components: set[str] = {
        item.column.name for item in scope.columns if not item.eligible_row_count
    }
    keys: tuple[tuple[str, ...], ...] | tuple[Never] = (
        tuple(item.column_names for item in key_profile.minimal_keys)
        if key_profile is not None
        else ()
    )
    decisions: list[FunctionalDependencyDecision] = []
    candidates = 0
    for width in range(1, max_width + 1):
        for determinant in combinations(names, width):
            key_witness: tuple[str, ...] | tuple[Never] = next(
                (key for key in keys if set(key) <= set(determinant)), ()
            )
            for dependent in names:
                if dependent in determinant:
                    continue

                request = FunctionalDependencyRequest(
                    qualified_name=scope.snapshot.qualified_name,
                    determinant_columns=determinant,
                    dependent_column=dependent,
                )
                no_eligible: tuple[str, ...] = tuple(
                    sorted(empty_components & set((*determinant, dependent)))
                )
                reason: DecisionReason
                witness: tuple[str, ...] = ()
                if scope.snapshot.row_count == 0:
                    reason = "EMPTY_POPULATION"
                elif no_eligible:
                    reason = "NO_ELIGIBLE_COMPONENT"
                    witness = no_eligible
                elif key_witness:
                    reason = "UNIQUE_DETERMINANT_SUBSET"
                    witness = key_witness
                else:
                    reason = "CANDIDATE"
                    candidates += 1
                    if candidates > policy.max_candidates:
                        raise KeyScanResourceLimitError("dependency candidate budget exceeded")

                decisions.append(
                    FunctionalDependencyDecision(
                        request=request, reason=reason, witness_columns=witness
                    )
                )

    return tuple(decisions)


class FunctionalDependencyCandidatePlan(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    schema_version: Annotated[int, Field(strict=True, ge=1, le=1)] = 1
    scope: DependencyScope
    policy: FunctionalDependencyDiscoveryPolicy
    key_profile: KeySearchProfile | None = None
    decisions: tuple[FunctionalDependencyDecision, ...]

    @model_validator(mode="after")
    def validate_plan(self) -> Self:
        if self.key_profile is not None:
            _validate_key_scope(scope=self.scope, profile=self.key_profile)

        try:
            expected: tuple[FunctionalDependencyDecision, ...] = _build_decisions(
                self.scope, self.policy, self.key_profile
            )
        except KeyScanResourceLimitError as error:
            raise ValueError(str(error)) from error

        if self.decisions != expected:
            raise ValueError("dependency decision manifest differs from deterministic scope")

        return self

    @property
    def candidates(self) -> tuple[FunctionalDependencyDecision, ...]:
        return tuple(item for item in self.decisions if item.reason == "CANDIDATE")


class FunctionalDependencyDiscoveryResult(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    schema_version: Annotated[int, Field(strict=True, ge=1, le=1)] = 1
    plan: FunctionalDependencyCandidatePlan
    measurements: tuple[FunctionalDependencyProfile, ...]

    @model_validator(mode="after")
    def validate_measurements(self) -> Self:
        candidates: tuple[FunctionalDependencyDecision, ...] = self.plan.candidates
        if len(self.measurements) != len(candidates):
            raise ValueError("dependency measurements do not cover every selected candidate")

        kinds: dict[str, str] = {
            item.column.name: item.column.kind for item in self.plan.scope.columns
        }
        marginal_counts: dict[str, Count] = {
            item.column.name: item.eligible_row_count for item in self.plan.scope.columns
        }
        rows = self.plan.scope.snapshot.row_count
        for decision, result in zip(candidates, self.measurements, strict=True):
            request: FunctionalDependencyRequest = decision.request
            if result.request != request or result.snapshot != self.plan.scope.snapshot:
                raise ValueError("dependency measurement identity differs from candidate")

            if (
                result.determinant_kinds
                != tuple(kinds[name] for name in request.determinant_columns)
                or result.dependent_kind != kinds[request.dependent_column]
            ):
                raise ValueError("dependency measurement domains differ from candidate")

            marginals: tuple[Count, ...] = tuple(
                marginal_counts[name]
                for name in (*request.determinant_columns, request.dependent_column)
            )
            lower = max(0, sum(marginals) - (len(marginals) - 1) * rows)
            if not lower <= result.counts.eligible_row_count <= min(marginals):
                raise ValueError("dependency joint eligibility violates component bounds")

        return self


def _scope(
    catalogue: DiscoveryCatalogue,
    dataset: CatalogueDataset,
    key_profile: KeySearchProfile | None,
) -> DependencyScope:
    key_plan: SingleColumnKeyPlan = plan_single_column_keys(
        dataset, policy=key_profile.profile.policy if key_profile is not None else None
    )
    observed: dict[str, ObservedField] = {item.name: item for item in dataset.observed.fields}
    columns: list[DependencyColumnScope] = []
    for column in key_plan.columns:
        item: ObservedField | None = observed.get(column.name)
        eligible: int = (
            sum(count.count for count in item.type_counts if count.kind == column.kind)
            if item is not None
            else 0
        )
        columns.append(DependencyColumnScope(column=column, eligible_row_count=eligible))

    scope = DependencyScope(
        snapshot=_snapshot(catalogue, dataset),
        columns=tuple(columns),
        skipped_fields=key_plan.skipped,
    )
    if key_profile is not None:
        _validate_key_scope(scope=scope, profile=key_profile)
        for field in key_profile.profile.presence.fields:
            item = observed.get(field.name)
            present: int = item.present_count if item is not None else 0
            nulls: int = item.null_count if item is not None else 0
            if (
                field.present_count != present
                or field.null_count != nulls
                or field.missing_count != scope.snapshot.row_count - present
            ):
                raise ValueError("dependency key evidence presence differs from catalogue")

    return scope


def plan_functional_dependencies(
    catalogue: DiscoveryCatalogue,
    *,
    qualified_name: str,
    key_profile: KeySearchProfile | None = None,
    policy: FunctionalDependencyDiscoveryPolicy | None = None,
) -> FunctionalDependencyCandidatePlan:

    if policy is None:
        policy = FunctionalDependencyDiscoveryPolicy()

    dataset: CatalogueDataset = catalogue.payload.get_dataset(qualified_name)
    scope: DependencyScope = _scope(catalogue, dataset, key_profile)
    decisions: tuple[FunctionalDependencyDecision, ...] = _build_decisions(
        scope, policy, key_profile
    )
    return FunctionalDependencyCandidatePlan(
        scope=scope, policy=policy, key_profile=key_profile, decisions=decisions
    )


def _scan_batch(
    dataset: CatalogueDataset,
    scope: DependencyScope,
    path: Path,
    requests: tuple[FunctionalDependencyRequest, ...],
    limits: KeyScanLimits,
) -> tuple[FunctionalDependencyProfile, ...]:

    columns: dict[str, KeyColumn] = {item.column.name: item.column for item in scope.columns}
    states: tuple[_PopulationState, ...] = tuple(
        _PopulationState(
            tuple(
                _ComponentState(column=columns[name])
                for name in (*request.determinant_columns, request.dependent_column)
            )
        )
        for request in requests
    )
    expected_names: set[str] = {item.name for item in dataset.observed.fields} | {
        item.name for item in dataset.declared.fields
    }
    budget = _DependencyBudget(limits)
    digest: HASH = sha256()
    size = 0
    rows = 0

    with path.open(mode="rb") as stream:
        while line := stream.readline(MAX_JSONL_RECORD_BYTES + 1):
            if len(line) > MAX_JSONL_RECORD_BYTES:
                raise KeyScanResourceLimitError("dependency JSONL record exceeds execution limit")

            digest.update(line)
            size += len(line)
            rows += 1
            record: dict[str, object] = parse_jsonl_record(line, path=path, line_number=rows)
            if record.keys() - expected_names:
                raise ValueError("dependency scan encountered field outside catalogue")

            for state in states:
                state.observe(record, budget)

    snapshot: DependencySnapshot = scope.snapshot
    if digest.hexdigest() != snapshot.source_sha256 or size != snapshot.file_size_bytes:
        raise ValueError("source fingerprint mismatch during dependency profiling")

    if rows != snapshot.row_count:
        raise ValueError("dependency scan row count differs from catalogue")

    results: list[FunctionalDependencyProfile] = []
    for request, state in zip(requests, states, strict=True):
        _validate_component_evidence(dataset, state)
        kinds: tuple[KeyKind, ...] = tuple(
            columns[name].kind for name in request.determinant_columns
        )
        results.append(
            FunctionalDependencyProfile(
                request=request,
                snapshot=snapshot,
                determinant_kinds=kinds,
                dependent_kind=columns[request.dependent_column].kind,
                counts=state.finish(),
            )
        )

    return tuple(results)


def _execute_batch(
    dataset: CatalogueDataset,
    scope: DependencyScope,
    path: Path,
    requests: tuple[FunctionalDependencyRequest, ...],
    limits: KeyScanLimits,
) -> tuple[FunctionalDependencyProfile, ...]:
    try:
        return _scan_batch(dataset, scope, path, requests, limits)
    except KeyScanResourceLimitError:
        if len(requests) == 1:
            raise

    middle: int = len(requests) // 2
    return _execute_batch(dataset, scope, path, requests[:middle], limits) + _execute_batch(
        dataset, scope, path, requests[middle:], limits
    )


def execute_functional_dependency_plan(
    catalogue: DiscoveryCatalogue,
    *,
    estate_directory: Path,
    plan: FunctionalDependencyCandidatePlan,
    limits: KeyScanLimits | None = None,
) -> FunctionalDependencyDiscoveryResult:

    if estate_directory.name != catalogue.payload.simulation_id:
        raise ValueError("estate directory does not match catalogue simulation")

    if limits is None:
        limits = KeyScanLimits()

    dataset: CatalogueDataset = catalogue.payload.get_dataset(
        qualified_name=plan.scope.snapshot.qualified_name
    )
    expected: FunctionalDependencyCandidatePlan = plan_functional_dependencies(
        catalogue,
        qualified_name=dataset.qualified_name,
        key_profile=plan.key_profile,
        policy=plan.policy,
    )
    if expected != plan:
        raise ValueError("dependency plan differs from catalogue or deterministic scope")

    requests: tuple[FunctionalDependencyRequest, ...] = tuple(
        item.request for item in plan.candidates
    )
    measurements: list[FunctionalDependencyProfile] = []
    path: Path = estate_directory / "data" / dataset.observed.file_name
    for index in range(0, len(requests), plan.policy.batch_size):
        measurements.extend(
            _execute_batch(
                dataset,
                plan.scope,
                path,
                requests[index : index + plan.policy.batch_size],
                limits,
            )
        )

    return FunctionalDependencyDiscoveryResult(plan=plan, measurements=tuple(measurements))
