"""Snapshot-bound directional inclusion evidence, not foreign-key approval."""

from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from mercatura.profiling.key_schema import Count, KeyCounts, KeyKind

Name = Annotated[str, Field(strict=True, min_length=1)]
Digest = Annotated[str, Field(strict=True, pattern=r"^[0-9a-f]{64}$")]
CoverageStatus = Literal[
    "NO_ELIGIBLE_SOURCE",
    "UNMATCHED_SOURCE_VALUES",
    "FULL_ELIGIBLE_COVERAGE",
]


class ColumnPair(BaseModel):
    """A directional source-to-target component mapping."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    source: Name
    target: Name


class RelationshipMapping(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    source_dataset: Name
    target_dataset: Name
    pairs: Annotated[tuple[ColumnPair, ...], Field(min_length=1, max_length=3)]

    @model_validator(mode="after")
    def validate_mapping(self) -> Self:
        source = tuple(pair.source for pair in self.pairs)
        target = tuple(pair.target for pair in self.pairs)
        if len(set(source)) != len(source) or len(set(target)) != len(target):
            raise ValueError("relationship mapping contains repeated columns")

        if source != tuple(sorted(source)):
            raise ValueError("relationship pairs must be ordered by source column name")

        if self.source_dataset == self.target_dataset and source == target:
            raise ValueError("identity mapping does not describe a relationship")

        return self


class RelationshipSnapshot(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    catalogue_id: Digest
    simulation_id: Name
    qualified_name: Name
    source_sha256: Digest
    file_size_bytes: Count
    row_count: Count


class RelationshipProfile(BaseModel):
    """Exact coverage over eligible typed tuples, with independent target key evidence."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    schema_version: Literal[1] = 1
    policy_version: Literal["mercatura-relationship-v1"] = "mercatura-relationship-v1"
    identity_policy: Literal["strict-declared-string-integer-v1"] = (
        "strict-declared-string-integer-v1"
    )
    eligibility_policy: Literal["missing-null-type-priority-v1"] = "missing-null-type-priority-v1"
    mapping: RelationshipMapping
    component_kinds: tuple[KeyKind, ...]
    source_snapshot: RelationshipSnapshot
    target_snapshot: RelationshipSnapshot
    source_counts: KeyCounts
    target_counts: KeyCounts
    matched_source_rows: Count
    matched_distinct_tuples: Count

    @model_validator(mode="after")
    def validate_evidence(self) -> Self:
        source = self.source_snapshot
        target = self.target_snapshot
        if (
            source.catalogue_id != target.catalogue_id
            or source.simulation_id != target.simulation_id
        ):
            raise ValueError("relationship snapshots must belong to the same catalogue and estate")

        if (
            source.qualified_name != self.mapping.source_dataset
            or target.qualified_name != self.mapping.target_dataset
        ):
            raise ValueError("relationship snapshot identity differs from mapping")

        if source.qualified_name == target.qualified_name and source != target:
            raise ValueError("self-relationship snapshots must be identical")

        if len(self.component_kinds) != len(self.mapping.pairs):
            raise ValueError("relationship component kinds differ from mapping width")

        if (
            self.source_counts.row_count != source.row_count
            or self.target_counts.row_count != target.row_count
        ):
            raise ValueError("relationship population differs from snapshot row count")

        eligible = self.source_counts.eligible_row_count
        distinct = self.source_counts.distinct_tuple_count
        matched_rows = self.matched_source_rows
        matched_distinct = self.matched_distinct_tuples
        if (
            matched_rows > eligible
            or matched_distinct > distinct
            or matched_distinct > self.target_counts.distinct_tuple_count
        ):
            raise ValueError("relationship matches exceed eligible populations")

        unmatched_rows = self.unmatched_source_rows
        unmatched_distinct = self.unmatched_distinct_tuples
        if (
            matched_distinct > matched_rows
            or unmatched_distinct > unmatched_rows
            or (matched_distinct == 0) != (matched_rows == 0)
            or (unmatched_distinct == 0) != (unmatched_rows == 0)
        ):
            raise ValueError("relationship row and distinct coverage do not reconcile")

        # Duplicate groups are wholly contained in either the matched or unmatched partition.
        matched_excess = matched_rows - matched_distinct
        unmatched_excess = unmatched_rows - unmatched_distinct
        lower = int(matched_excess > 0) + int(unmatched_excess > 0)
        upper = min(matched_excess, matched_distinct) + min(unmatched_excess, unmatched_distinct)
        if not lower <= self.source_counts.duplicate_group_count <= upper:
            raise ValueError("relationship coverage violates duplicate group bounds")

        return self

    @property
    def unmatched_source_rows(self) -> int:
        return self.source_counts.eligible_row_count - self.matched_source_rows

    @property
    def unmatched_distinct_tuples(self) -> int:
        return self.source_counts.distinct_tuple_count - self.matched_distinct_tuples

    @property
    def unreferenced_target_tuples(self) -> int:
        return self.target_counts.distinct_tuple_count - self.matched_distinct_tuples

    @property
    def row_coverage(self) -> float | None:
        eligible = self.source_counts.eligible_row_count
        return self.matched_source_rows / eligible if eligible else None

    @property
    def distinct_coverage(self) -> float | None:
        distinct = self.source_counts.distinct_tuple_count
        return self.matched_distinct_tuples / distinct if distinct else None

    @property
    def target_coverage(self) -> float | None:
        distinct = self.target_counts.distinct_tuple_count
        return self.matched_distinct_tuples / distinct if distinct else None

    @property
    def coverage_status(self) -> CoverageStatus:
        if self.source_counts.eligible_row_count == 0:
            return "NO_ELIGIBLE_SOURCE"

        if self.unmatched_source_rows:
            return "UNMATCHED_SOURCE_VALUES"

        return "FULL_ELIGIBLE_COVERAGE"
