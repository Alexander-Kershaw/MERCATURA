from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from mercatura.profiling.key_schema import Count, KeyKind

Name = Annotated[str, Field(strict=True, min_length=1)]
Digest = Annotated[str, Field(strict=True, pattern=r"^[0-9a-f]{64}$")]
DependencyStatus = Literal[
    "EMPTY_POPULATION",
    "NO_ELIGIBLE_ROWS",
    "VIOLATED",
    "INCOMPLETE",
    "OBSERVED_HOLDS",
]


class FunctionalDependencyRequest(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    qualified_name: Name
    determinant_columns: Annotated[tuple[Name, ...], Field(min_length=1, max_length=3)]
    dependent_column: Name

    @model_validator(mode="after")
    def validate_request(self) -> Self:
        determinant: tuple[Name, ...] = self.determinant_columns
        if len(set(determinant)) != len(determinant):
            raise ValueError("dependency determinant contains repeated columns")

        if determinant != tuple(sorted(determinant)):
            raise ValueError("dependency determinant columns must be sorted by name")

        if self.dependent_column in determinant:
            raise ValueError("trivial dependency is outside the assessment scope")

        return self


class DependencySnapshot(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    catalogue_id: Digest
    simulation_id: Name
    qualified_name: Name
    source_sha256: Digest
    file_size_bytes: Count
    row_count: Count


class FunctionalDependencyCounts(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    row_count: Count
    missing_row_count: Count
    null_row_count: Count
    physical_mismatch_row_count: Count
    eligible_row_count: Count
    distinct_determinant_count: Count
    repeated_determinant_group_count: Count
    distinct_combined_tuple_count: Count
    violating_group_count: Count
    violating_row_count: Count

    @model_validator(mode="after")
    def validate_counts(self) -> Self:
        n = self.eligible_row_count
        g = self.distinct_determinant_count
        repeated = self.repeated_determinant_group_count
        combined = self.distinct_combined_tuple_count
        violating = self.violating_group_count
        affected = self.violating_row_count

        excluded: int = (
            self.missing_row_count + self.null_row_count + self.physical_mismatch_row_count
        )
        if excluded + n != self.row_count:
            raise ValueError("dependency eligibility counts do not reconcile")

        if not g <= combined <= n or (g == 0) != (n == 0):
            raise ValueError("dependency determinant and combined populations are inconsistent")

        determinant_excess: int = n - g
        if repeated > min(g, determinant_excess) or (repeated == 0) != (determinant_excess == 0):
            raise ValueError("repeated determinant groups are inconsistent")

        combined_excess: int = combined - g
        if violating > min(repeated, combined_excess) or (
            (violating == 0) != (combined_excess == 0)
        ):
            raise ValueError("violating group count differs from distinct combined tuples")

        if affected > n or (affected == 0) != (violating == 0):
            raise ValueError("violating row population is inconsistent")

        if affected < violating + combined_excess:
            raise ValueError("violating rows cannot contain the reported distinct tuples")

        other_groups: int = g - violating
        other_repeated: int = repeated - violating
        other_rows: int = n - affected
        if other_rows < other_groups + other_repeated or (
            other_repeated == 0 and other_rows != other_groups
        ):
            raise ValueError("nonviolating determinant population does not reconcile")

        return self

    @property
    def singleton_determinant_group_count(self) -> int:
        return self.distinct_determinant_count - self.repeated_determinant_group_count

    @property
    def nonviolating_group_count(self) -> int:
        return self.distinct_determinant_count - self.violating_group_count

    @property
    def nonviolating_row_count(self) -> int:
        return self.eligible_row_count - self.violating_row_count

    @property
    def eligible_rate(self) -> float | None:
        return self.eligible_row_count / self.row_count if self.row_count else None

    @property
    def violating_group_rate(self) -> float | None:
        groups = self.distinct_determinant_count
        return self.violating_group_count / groups if groups else None

    @property
    def violating_row_rate(self) -> float | None:
        eligible = self.eligible_row_count
        return self.violating_row_count / eligible if eligible else None

    @property
    def holds_on_eligible_rows(self) -> bool | None:
        if self.eligible_row_count == 0:
            return None

        return self.violating_group_count == 0

    @property
    def vacuous_on_eligible_rows(self) -> bool | None:
        if self.eligible_row_count == 0:
            return None

        return self.repeated_determinant_group_count == 0

    @property
    def status(self) -> DependencyStatus:
        if self.row_count == 0:
            return "EMPTY_POPULATION"

        if self.violating_group_count:
            return "VIOLATED"

        if self.eligible_row_count == 0:
            return "NO_ELIGIBLE_ROWS"

        if self.eligible_row_count != self.row_count:
            return "INCOMPLETE"

        return "OBSERVED_HOLDS"


class FunctionalDependencyProfile(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    schema_version: Literal[1] = 1
    policy_version: Literal["mercatura-functional-dependency-v1"] = (
        "mercatura-functional-dependency-v1"
    )
    identity_policy: Literal["strict-declared-string-integer-v1"] = (
        "strict-declared-string-integer-v1"
    )
    eligibility_policy: Literal["missing-null-type-priority-v1"] = "missing-null-type-priority-v1"
    request: FunctionalDependencyRequest
    snapshot: DependencySnapshot
    determinant_kinds: tuple[KeyKind, ...]
    dependent_kind: KeyKind
    counts: FunctionalDependencyCounts

    @field_validator("schema_version", mode="before")
    @classmethod
    def validate_schema_version(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("dependency schema version must be an integer")

        return value

    @model_validator(mode="after")
    def validate_profile(self) -> Self:
        if self.request.qualified_name != self.snapshot.qualified_name:
            raise ValueError("dependency request differs from snapshot dataset")

        if len(self.determinant_kinds) != len(self.request.determinant_columns):
            raise ValueError("dependency determinant kinds differ from request width")

        if self.counts.row_count != self.snapshot.row_count:
            raise ValueError("dependency population differs from snapshot row count")

        return self
