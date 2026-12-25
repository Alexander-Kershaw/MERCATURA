from pathlib import Path
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from mercatura.discovery.catalogue_schema import CatalogueDataset, DiscoveryCatalogue
from mercatura.discovery.observed_schema import ObservedField
from mercatura.discovery.schema import DeclaredField
from mercatura.profiling.key_engine import (
    KeyScanLimits,
    KeyScanResourceLimitError,
    SingleColumnKeyPlan,
    _resolve_key_kind,
    plan_single_column_keys,
)
from mercatura.profiling.key_schema import KeyColumn, KeyEvidence
from mercatura.profiling.key_search import KeySearchProfile
from mercatura.profiling.model import DatasetProfile
from mercatura.profiling.relationship_engine import _snapshot, profile_relationship
from mercatura.profiling.relationship_schema import (
    ColumnPair,
    Digest,
    Name,
    RelationshipMapping,
    RelationshipProfile,
    RelationshipSnapshot,
)

DecisionReason = Literal[
    "CANDIDATE",
    "SAME_DATASET",
    "SOURCE_COLUMN_NOT_DECLARED",
    "SOURCE_DOMAIN_UNSUPPORTED",
    "COMPONENT_DOMAIN_MISMATCH",
]


class RelationshipDiscoveryPolicy(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    policy_version: Literal["mercatura-relationship-discovery-v1"] = (
        "mercatura-relationship-discovery-v1"
    )
    selection_policy: Literal["exact-name-and-declared-domain-v1"] = (
        "exact-name-and-declared-domain-v1"
    )
    max_plan_entries: Annotated[int, Field(strict=True, ge=1, le=20_000)] = 4096
    max_candidates: Annotated[int, Field(strict=True, ge=1, le=1024)] = 128


class RelationshipSourceScope(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    snapshot: RelationshipSnapshot
    declared_fields: tuple[Name, ...]
    supported_columns: tuple[KeyColumn, ...]

    @model_validator(mode="after")
    def validate_scope(self) -> Self:
        names: tuple[str, ...] = tuple(column.name for column in self.supported_columns)
        if self.declared_fields != tuple(sorted(set(self.declared_fields))):
            raise ValueError("source declared fields must be unique and sorted")

        if names != tuple(sorted(set(names))) or not set(names) <= set(self.declared_fields):
            raise ValueError("source supported fields must be canonical and declared")

        return self


class RelationshipTargetScope(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    snapshot: RelationshipSnapshot
    max_key_width: Annotated[int, Field(strict=True, ge=1, le=3)]
    minimal_keys: tuple[KeyEvidence, ...]

    @model_validator(mode="after")
    def validate_scope(self) -> Self:
        ordering: tuple[tuple[int, tuple[str, ...]], ...] = tuple(
            (len(item.columns), item.column_names) for item in self.minimal_keys
        )
        if ordering != tuple(sorted(set(ordering))):
            raise ValueError("target keys must be unique and canonical")

        seen: list[set[str]] = []
        kinds: dict[str, str] = {}
        for key in self.minimal_keys:
            if (
                len(key.columns) > self.max_key_width
                or key.counts.row_count != self.snapshot.row_count
                or key.counts.status != "OBSERVED_UNIQUE"
            ):
                raise ValueError("target scope requires observed-unique keys of the stated width")

            names: set[str] = set(key.column_names)
            if any(previous < names for previous in seen):
                raise ValueError("target scope contains a nonminimal key")

            seen.append(names)
            for column in key.columns:
                if column.name in kinds and kinds[column.name] != column.kind:
                    raise ValueError("target scope contains inconsistent column domains")

                kinds[column.name] = column.kind

        return self


class CandidateDecision(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    source_dataset: Name
    target_dataset: Name
    target_columns: tuple[Name, ...]
    reason: DecisionReason

    @property
    def mapping(self) -> RelationshipMapping:
        if self.reason != "CANDIDATE":
            raise ValueError("excluded decision has no candidate mapping")

        return RelationshipMapping(
            source_dataset=self.source_dataset,
            target_dataset=self.target_dataset,
            pairs=tuple(ColumnPair(source=name, target=name) for name in self.target_columns),
        )


def _reason(
    source: RelationshipSourceScope, target: RelationshipTargetScope, key: KeyEvidence
) -> DecisionReason:
    if source.snapshot.qualified_name == target.snapshot.qualified_name:
        return "SAME_DATASET"

    if not set(key.column_names) <= set(source.declared_fields):
        return "SOURCE_COLUMN_NOT_DECLARED"

    supported = {column.name: column.kind for column in source.supported_columns}
    if any(column.name not in supported for column in key.columns):
        return "SOURCE_DOMAIN_UNSUPPORTED"

    if any(supported[column.name] != column.kind for column in key.columns):
        return "COMPONENT_DOMAIN_MISMATCH"

    return "CANDIDATE"


def _build_decisions(
    sources: tuple[RelationshipSourceScope, ...],
    targets: tuple[RelationshipTargetScope, ...],
    policy: RelationshipDiscoveryPolicy,
) -> tuple[CandidateDecision, ...]:
    size: int = len(sources) * sum(len(target.minimal_keys) for target in targets)
    if size > policy.max_plan_entries:
        raise KeyScanResourceLimitError("relationship plan entry budget exceeded")

    decisions: list[CandidateDecision] = []
    candidate_count = 0
    for source in sources:
        for target in targets:
            for key in target.minimal_keys:
                reason = _reason(source, target, key)
                if reason == "CANDIDATE":
                    candidate_count += 1
                    if candidate_count > policy.max_candidates:
                        raise KeyScanResourceLimitError("relationship candidate budget exceeded")

                decisions.append(
                    CandidateDecision(
                        source_dataset=source.snapshot.qualified_name,
                        target_dataset=target.snapshot.qualified_name,
                        target_columns=key.column_names,
                        reason=reason,
                    )
                )

    return tuple(decisions)


class RelationshipCandidatePlan(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    schema_version: Literal[1] = 1
    catalogue_id: Digest
    simulation_id: Name
    policy: RelationshipDiscoveryPolicy
    sources: Annotated[tuple[RelationshipSourceScope, ...], Field(min_length=1)]
    targets: Annotated[tuple[RelationshipTargetScope, ...], Field(min_length=1)]
    decisions: tuple[CandidateDecision, ...]

    @model_validator(mode="after")
    def validate_plan(self) -> Self:
        for snapshots in (
            tuple(source.snapshot for source in self.sources),
            tuple(target.snapshot for target in self.targets),
        ):
            names: tuple[Digest, ...] = tuple(snapshot.qualified_name for snapshot in snapshots)
            if names != tuple(sorted(set(names))):
                raise ValueError("relationship scope must be unique and canonical")

            if any(
                snapshot.catalogue_id != self.catalogue_id
                or snapshot.simulation_id != self.simulation_id
                for snapshot in snapshots
            ):
                raise ValueError("relationship scope snapshot identity differs from plan")

        sources: dict[Digest, RelationshipSnapshot] = {
            source.snapshot.qualified_name: source.snapshot for source in self.sources
        }
        for target in self.targets:
            name = target.snapshot.qualified_name
            if name in sources and target.snapshot != sources[name]:
                raise ValueError("overlapping source and target snapshots differ")

        try:
            expected: tuple[CandidateDecision, ...] = _build_decisions(
                sources=self.sources, targets=self.targets, policy=self.policy
            )
        except KeyScanResourceLimitError as error:
            raise ValueError(str(error)) from error

        if self.decisions != expected:
            raise ValueError("relationship decision manifest differs from deterministic scope")

        return self

    @property
    def candidates(self) -> tuple[CandidateDecision, ...]:
        return tuple(item for item in self.decisions if item.reason == "CANDIDATE")


class RelationshipDiscoveryResult(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    schema_version: Literal[1] = 1
    plan: RelationshipCandidatePlan
    measurements: tuple[RelationshipProfile, ...]

    @model_validator(mode="after")
    def validate_measurements(self) -> Self:
        candidates: tuple[CandidateDecision, ...] = self.plan.candidates
        if len(self.measurements) != len(candidates):
            raise ValueError("relationship measurements do not cover every selected candidate")

        sources: dict[Digest, RelationshipSnapshot] = {
            source.snapshot.qualified_name: source.snapshot for source in self.plan.sources
        }
        targets: dict[Digest, RelationshipTargetScope] = {
            target.snapshot.qualified_name: target for target in self.plan.targets
        }
        for decision, measurement in zip(candidates, self.measurements, strict=True):
            target: RelationshipTargetScope = targets[decision.target_dataset]
            key: KeyEvidence = next(
                item for item in target.minimal_keys if item.column_names == decision.target_columns
            )
            if (
                measurement.mapping != decision.mapping
                or measurement.source_snapshot != sources[decision.source_dataset]
                or measurement.target_snapshot != target.snapshot
            ):
                raise ValueError("relationship measurement identity differs from candidate")

            if (
                measurement.component_kinds != tuple(column.kind for column in key.columns)
                or measurement.target_counts != key.counts
            ):
                raise ValueError("relationship target measurement differs from key evidence")

        return self


def _source_scope(
    catalogue: DiscoveryCatalogue, dataset: CatalogueDataset
) -> RelationshipSourceScope:
    supported: list[KeyColumn] = []
    fields: list[DeclaredField] = sorted(dataset.declared.fields, key=lambda item: item.name)
    for item in fields:
        kind: Literal["string"] | Literal["integer"] | None = _resolve_key_kind(
            descriptor=item.data_type
        )
        if kind is not None:
            supported.append(KeyColumn(name=item.name, kind=kind))

    return RelationshipSourceScope(
        snapshot=_snapshot(catalogue, dataset),
        declared_fields=tuple(item.name for item in fields),
        supported_columns=tuple(supported),
    )


def _target_scope(
    catalogue: DiscoveryCatalogue, result: KeySearchProfile
) -> RelationshipTargetScope:
    presence: DatasetProfile = result.profile.presence
    dataset: CatalogueDataset = catalogue.payload.get_dataset(
        qualified_name=presence.qualified_name
    )
    snapshot: RelationshipSnapshot = _snapshot(catalogue, dataset)
    if (
        presence.catalogue_id != snapshot.catalogue_id
        or presence.simulation_id != snapshot.simulation_id
        or presence.source_sha256 != snapshot.source_sha256
        or presence.row_count != snapshot.row_count
    ):
        raise ValueError("target key search snapshot differs from catalogue")

    plan: SingleColumnKeyPlan = plan_single_column_keys(dataset, policy=result.profile.policy)
    if result.supported_columns != plan.columns or result.skipped_fields != plan.skipped:
        raise ValueError("target key search field scope differs from catalogue")

    observed: dict[str, ObservedField] = {item.name: item for item in dataset.observed.fields}
    for field in presence.fields:
        item: ObservedField | None = observed.get(field.name)
        present: int = item.present_count if item is not None else 0
        nulls: int = item.null_count if item is not None else 0
        if (
            field.present_count != present
            or field.null_count != nulls
            or field.missing_count != snapshot.row_count - present
        ):
            raise ValueError("target key search presence differs from catalogue")

    return RelationshipTargetScope(
        snapshot=snapshot,
        max_key_width=result.profile.policy.max_key_width,
        minimal_keys=result.minimal_keys,
    )


def plan_relationship_candidates(
    catalogue: DiscoveryCatalogue,
    *,
    source_datasets: tuple[str, ...],
    target_profiles: tuple[KeySearchProfile, ...],
    policy: RelationshipDiscoveryPolicy | None = None,
) -> RelationshipCandidatePlan:

    if policy is None:
        policy = RelationshipDiscoveryPolicy()

    if len(set(source_datasets)) != len(source_datasets):
        raise ValueError("duplicate source datasets in relationship scope")

    sources: tuple[RelationshipSourceScope, ...] = tuple(
        _source_scope(catalogue, dataset=catalogue.payload.get_dataset(qualified_name=name))
        for name in sorted(source_datasets)
    )
    targets: tuple[RelationshipTargetScope, ...] = tuple(
        sorted(
            (_target_scope(catalogue, result) for result in target_profiles),
            key=lambda target: target.snapshot.qualified_name,
        )
    )
    names: tuple[Digest, ...] = tuple(target.snapshot.qualified_name for target in targets)
    if len(set(names)) != len(names):
        raise ValueError("duplicate target key search profiles")

    decisions: tuple[CandidateDecision, ...] = _build_decisions(sources, targets, policy)
    return RelationshipCandidatePlan(
        catalogue_id=catalogue.catalogue_id,
        simulation_id=catalogue.payload.simulation_id,
        policy=policy,
        sources=sources,
        targets=targets,
        decisions=decisions,
    )


def execute_relationship_plan(
    catalogue: DiscoveryCatalogue,
    *,
    estate_directory: Path,
    plan: RelationshipCandidatePlan,
    limits: KeyScanLimits | None = None,
) -> RelationshipDiscoveryResult:

    if (
        catalogue.catalogue_id != plan.catalogue_id
        or catalogue.payload.simulation_id != plan.simulation_id
        or estate_directory.name != plan.simulation_id
    ):
        raise ValueError("relationship plan does not match catalogue or estate")

    for source in plan.sources:
        dataset: CatalogueDataset = catalogue.payload.get_dataset(
            qualified_name=source.snapshot.qualified_name
        )
        if source != _source_scope(catalogue, dataset):
            raise ValueError("relationship source scope differs from catalogue")

    for target in plan.targets:
        dataset = catalogue.payload.get_dataset(qualified_name=target.snapshot.qualified_name)
        actual_scope: RelationshipSourceScope = _source_scope(catalogue, dataset)
        if target.snapshot != actual_scope.snapshot or any(
            column not in actual_scope.supported_columns
            for key in target.minimal_keys
            for column in key.columns
        ):
            raise ValueError("relationship target scope differs from catalogue")

    if plan.decisions != _build_decisions(
        sources=plan.sources, targets=plan.targets, policy=plan.policy
    ):
        raise ValueError("relationship decision manifest differs from deterministic scope")

    measurements: tuple[RelationshipProfile, ...] = tuple(
        profile_relationship(
            catalogue, estate_directory=estate_directory, mapping=decision.mapping, limits=limits
        )
        for decision in plan.candidates
    )
    return RelationshipDiscoveryResult(plan=plan, measurements=measurements)
