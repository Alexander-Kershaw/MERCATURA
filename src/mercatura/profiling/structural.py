from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from mercatura.discovery.catalogue_schema import DiscoveryCatalogue
from mercatura.profiling.dependency_discovery import (
    FunctionalDependencyCandidatePlan,
    FunctionalDependencyDecision,
    FunctionalDependencyDiscoveryResult,
    plan_functional_dependencies,
)
from mercatura.profiling.dependency_schema import (
    DependencySnapshot,
    FunctionalDependencyCounts,
    FunctionalDependencyProfile,
    FunctionalDependencyRequest,
    Name,
)
from mercatura.profiling.grain import GrainProfile, validate_grain_profile
from mercatura.profiling.key_schema import KeyCounts
from mercatura.profiling.key_search import KeySearchProfile
from mercatura.profiling.model import DatasetProfile
from mercatura.profiling.relationship_discovery import (
    RelationshipCandidatePlan,
    RelationshipDiscoveryResult,
    plan_relationship_candidates,
)
from mercatura.profiling.relationship_schema import RelationshipProfile, RelationshipSnapshot

SourceCoverage = Literal[
    "NO_ELIGIBLE_SOURCE",
    "DISJOINT_ELIGIBLE_SOURCE",
    "PARTIAL_ELIGIBLE_COVERAGE",
    "FULL_ELIGIBLE_ONLY",
    "FULL_SOURCE_POPULATION",
]
MatchMultiplicity = Literal[
    "NO_MATCHES", "SINGLE_SOURCE_PER_MATCHED_TARGET", "REPEATED_MATCHED_SOURCE"
]
TargetParticipation = Literal["NO_TARGET_MATCHED", "PARTIAL_TARGET_MATCHED", "ALL_TARGET_MATCHED"]
DependencyDisposition = Literal[
    "EMPTY_POPULATION",
    "NO_ELIGIBLE_ROWS",
    "VIOLATED",
    "INCOMPLETE",
    "COMPLETE_VACUOUS_HOLD",
    "COMPLETE_NONVACUOUS_HOLD",
]


class RelationshipContext(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    measurement: RelationshipProfile

    @model_validator(mode="after")
    def validate_target(self) -> Self:
        if self.measurement.target_counts.status != "OBSERVED_UNIQUE":
            raise ValueError("structural relationship requires observed unique target")

        return self

    @property
    def source_coverage(self) -> SourceCoverage:
        item: RelationshipProfile = self.measurement
        counts: KeyCounts = item.source_counts
        if counts.eligible_row_count == 0:
            return "NO_ELIGIBLE_SOURCE"

        if item.matched_source_rows == 0:
            return "DISJOINT_ELIGIBLE_SOURCE"

        if item.unmatched_source_rows:
            return "PARTIAL_ELIGIBLE_COVERAGE"

        if counts.eligible_row_count != counts.row_count:
            return "FULL_ELIGIBLE_ONLY"

        return "FULL_SOURCE_POPULATION"

    @property
    def matched_multiplicity(self) -> MatchMultiplicity:
        item: RelationshipProfile = self.measurement
        if item.matched_source_rows == 0:
            return "NO_MATCHES"

        if item.matched_source_rows > item.matched_distinct_tuples:
            return "REPEATED_MATCHED_SOURCE"

        return "SINGLE_SOURCE_PER_MATCHED_TARGET"

    @property
    def target_participation(self) -> TargetParticipation:
        item: RelationshipProfile = self.measurement
        if item.matched_distinct_tuples == 0:
            return "NO_TARGET_MATCHED"

        if item.unreferenced_target_tuples:
            return "PARTIAL_TARGET_MATCHED"

        return "ALL_TARGET_MATCHED"


def dependency_disposition(item: FunctionalDependencyProfile) -> DependencyDisposition:
    status = item.counts.status
    if status != "OBSERVED_HOLDS":
        return status

    if item.counts.vacuous_on_eligible_rows:
        return "COMPLETE_VACUOUS_HOLD"

    return "COMPLETE_NONVACUOUS_HOLD"


def bidirectional_singleton_dependencies(
    result: FunctionalDependencyDiscoveryResult,
) -> tuple[tuple[str, str], ...]:
    pairs: set[tuple[Name, Name]] = {
        (item.request.determinant_columns[0], item.request.dependent_column)
        for item in result.measurements
        if len(item.request.determinant_columns) == 1
        and dependency_disposition(item) == "COMPLETE_NONVACUOUS_HOLD"
    }
    return tuple(sorted((a, b) for a, b in pairs if a < b and (b, a) in pairs))


def prefer_wider_dependency_result(
    baseline: FunctionalDependencyDiscoveryResult,
    wider: FunctionalDependencyDiscoveryResult,
) -> FunctionalDependencyDiscoveryResult:
    width: int = baseline.plan.policy.max_determinant_width
    if (
        wider.plan.policy.max_determinant_width <= width
        or wider.plan.scope != baseline.plan.scope
        or wider.plan.key_profile != baseline.plan.key_profile
    ):
        raise ValueError("dependency expansion requires the same scope and wider policy")

    decisions: tuple[FunctionalDependencyDecision, ...] = tuple(
        item for item in wider.plan.decisions if len(item.request.determinant_columns) <= width
    )
    measurements: tuple[FunctionalDependencyProfile, ...] = tuple(
        item for item in wider.measurements if len(item.request.determinant_columns) <= width
    )
    if decisions != baseline.plan.decisions or measurements != baseline.measurements:
        raise ValueError("overlapping dependency evidence differs")

    return wider


def _reconcile_source_key(
    search: KeySearchProfile, columns: tuple[str, ...], counts: KeyCounts
) -> None:
    for item in search.profile.assessments:
        if item.column_names == columns:
            if item.counts != counts:
                raise ValueError("relationship source counts differ from measured key evidence")

            return

    for item in search.pruned:
        if item.column_names != columns:
            continue

        if item.reason == "INCOMPLETE_SINGLETON":
            valid = counts.eligible_row_count != counts.row_count
        elif item.reason == "UNIQUE_PROPER_SUBSET":
            valid = counts.status == "OBSERVED_UNIQUE"
        elif item.reason == "CARDINALITY_UPPER_BOUND":
            valid = counts.status == "DUPLICATE" and counts.eligible_row_count == counts.row_count
        else:
            valid = counts.status == "EMPTY_POPULATION"

        if not valid:
            raise ValueError("relationship source counts contradict key pruning evidence")

        return


def _reconcile_complete_dependency(
    search: KeySearchProfile, item: FunctionalDependencyProfile
) -> None:
    counts: FunctionalDependencyCounts = item.counts
    if counts.eligible_row_count != counts.row_count:
        return

    request: FunctionalDependencyRequest = item.request
    determinant: tuple[Name, ...] = request.determinant_columns
    combined: tuple[Name, ...] = tuple(sorted((*determinant, request.dependent_column)))
    for key in search.profile.assessments:
        evidence = key.counts
        if key.column_names == determinant and (
            evidence.eligible_row_count != counts.eligible_row_count
            or evidence.distinct_tuple_count != counts.distinct_determinant_count
            or evidence.duplicate_group_count != counts.repeated_determinant_group_count
        ):
            raise ValueError("complete dependency determinant differs from measured key evidence")

        if key.column_names == combined and (
            evidence.eligible_row_count != counts.eligible_row_count
            or evidence.distinct_tuple_count != counts.distinct_combined_tuple_count
        ):
            raise ValueError(
                "complete dependency combined tuple differs from measured key evidence"
            )


class StructuralProfile(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    schema_version: Literal[1] = 1
    policy_version: Literal["mercatura-structural-v1"] = "mercatura-structural-v1"
    grains: Annotated[tuple[GrainProfile, ...], Field(min_length=1)]
    relationships: RelationshipDiscoveryResult
    dependencies: tuple[FunctionalDependencyDiscoveryResult, ...]

    @model_validator(mode="after")
    def validate_evidence(self) -> Self:
        names: tuple[str, ...] = tuple(grain.definition.qualified_name for grain in self.grains)
        if names != tuple(sorted(set(names))):
            raise ValueError("structural grains must be unique and canonical")

        plan: RelationshipCandidatePlan = self.relationships.plan
        if (
            tuple(item.snapshot.qualified_name for item in plan.sources) != names
            or tuple(item.snapshot.qualified_name for item in plan.targets) != names
            or tuple(item.plan.scope.snapshot.qualified_name for item in self.dependencies) != names
        ):
            raise ValueError("structural evidence must cover the same dataset scope")

        searches: dict[str, KeySearchProfile] = {
            grain.definition.qualified_name: grain.key_search for grain in self.grains
        }
        for name, source, target, dependency in zip(
            names, plan.sources, plan.targets, self.dependencies, strict=True
        ):
            search: KeySearchProfile = searches[name]
            presence: DatasetProfile = search.profile.presence
            snapshot: RelationshipSnapshot = source.snapshot
            dependency_snapshot: DependencySnapshot = dependency.plan.scope.snapshot
            if (
                presence.catalogue_id != snapshot.catalogue_id
                or presence.simulation_id != snapshot.simulation_id
                or presence.source_sha256 != snapshot.source_sha256
                or presence.row_count != snapshot.row_count
                or target.snapshot != snapshot
                or dependency_snapshot.model_dump() != snapshot.model_dump()
            ):
                raise ValueError("structural evidence source snapshots differ")

            if (
                target.minimal_keys != search.minimal_keys
                or target.max_key_width != search.profile.policy.max_key_width
                or dependency.plan.key_profile != search
            ):
                raise ValueError("structural evidence does not use the same key search")

            for item in dependency.measurements:
                _reconcile_complete_dependency(search, item)

        for item in self.relationships.measurements:
            columns: tuple[Name, ...] = tuple(pair.source for pair in item.mapping.pairs)
            _reconcile_source_key(
                searches[item.mapping.source_dataset], columns, item.source_counts
            )

        return self

    @property
    def relationship_contexts(self) -> tuple[RelationshipContext, ...]:
        return tuple(
            RelationshipContext(measurement=item) for item in self.relationships.measurements
        )


def validate_structural_profile(catalogue: DiscoveryCatalogue, report: StructuralProfile) -> None:
    names: tuple[str, ...] = tuple(grain.definition.qualified_name for grain in report.grains)
    if names != tuple(item.qualified_name for item in catalogue.payload.datasets):
        raise ValueError("structural profile does not cover the complete catalogue")

    for grain in report.grains:
        validate_grain_profile(catalogue=catalogue, report=grain)

    key_profiles: tuple[KeySearchProfile, ...] = tuple(grain.key_search for grain in report.grains)
    expected: RelationshipCandidatePlan = plan_relationship_candidates(
        catalogue,
        source_datasets=names,
        target_profiles=key_profiles,
        policy=report.relationships.plan.policy,
    )
    if expected != report.relationships.plan:
        raise ValueError("structural relationship plan differs from catalogue")

    for grain, dependency in zip(report.grains, report.dependencies, strict=True):
        expected_dependency: FunctionalDependencyCandidatePlan = plan_functional_dependencies(
            catalogue,
            qualified_name=grain.definition.qualified_name,
            key_profile=grain.key_search,
            policy=dependency.plan.policy,
        )
        if expected_dependency != dependency.plan:
            raise ValueError("structural dependency plan differs from catalogue")


def interpret_estate_structure(
    catalogue: DiscoveryCatalogue,
    *,
    grains: tuple[GrainProfile, ...],
    relationships: RelationshipDiscoveryResult,
    dependencies: tuple[FunctionalDependencyDiscoveryResult, ...],
) -> StructuralProfile:

    report = StructuralProfile(
        grains=tuple(sorted(grains, key=lambda item: item.definition.qualified_name)),
        relationships=relationships,
        dependencies=tuple(
            sorted(dependencies, key=lambda item: item.plan.scope.snapshot.qualified_name)
        ),
    )
    validate_structural_profile(catalogue, report)
    return report
