from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from mercatura.profiling.model import DatasetProfile, FieldPresenceProfile, ProfilingPolicy

Count = Annotated[int, Field(strict=True, ge=0)]
KeyKind = Literal["string", "integer"]
KeyStatus = Literal["EMPTY_POPULATION", "DUPLICATE", "INCOMPLETE", "OBSERVED_UNIQUE"]


class KeyDiscoveryPolicy(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    policy_version: Literal["mercatura-key-v1"] = "mercatura-key-v1"
    identity_policy: Literal["strict-declared-string-integer-v1"] = (
        "strict-declared-string-integer-v1"
    )
    eligibility_policy: Literal["missing-null-type-priority-v1"] = "missing-null-type-priority-v1"
    max_key_width: Annotated[int, Field(strict=True, ge=1, le=3)] = 2
    max_assessments: Annotated[int, Field(strict=True, ge=1, le=4096)] = 256
    presence_policy: ProfilingPolicy = Field(default_factory=ProfilingPolicy)


class KeyColumn(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    name: Annotated[str, Field(strict=True, min_length=1)]
    kind: KeyKind


class KeyCounts(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    row_count: Count
    missing_row_count: Count
    null_row_count: Count
    physical_mismatch_row_count: Count
    eligible_row_count: Count
    distinct_tuple_count: Count
    duplicate_group_count: Count

    @model_validator(mode="after")
    def validate_counts(self) -> Self:
        if (
            self.missing_row_count
            + self.null_row_count
            + self.physical_mismatch_row_count
            + self.eligible_row_count
            != self.row_count
        ):
            raise ValueError("key eligibility counts do not reconcile")

        if self.distinct_tuple_count > self.eligible_row_count or (
            (self.distinct_tuple_count == 0) != (self.eligible_row_count == 0)
        ):
            raise ValueError("distinct tuple count is inconsistent with eligible rows")

        if (
            self.duplicate_group_count > self.distinct_tuple_count
            or self.duplicate_group_count > self.duplicate_excess_count
            or (self.duplicate_group_count == 0) != (self.duplicate_excess_count == 0)
        ):
            raise ValueError("duplicate group count is inconsistent with tuple multiplicities")

        return self

    @property
    def duplicate_excess_count(self) -> int:
        return self.eligible_row_count - self.distinct_tuple_count

    @property
    def duplicate_row_count(self) -> int:
        return self.duplicate_excess_count + self.duplicate_group_count

    @property
    def singleton_group_count(self) -> int:
        return self.distinct_tuple_count - self.duplicate_group_count

    @property
    def eligible_rate(self) -> float | None:
        if self.row_count == 0:
            return None

        return self.eligible_row_count / self.row_count

    @property
    def distinctness_rate(self) -> float | None:
        if self.eligible_row_count == 0:
            return None

        return self.distinct_tuple_count / self.eligible_row_count

    @property
    def status(self) -> KeyStatus:
        if self.row_count == 0:
            return "EMPTY_POPULATION"

        if self.duplicate_group_count > 0:
            return "DUPLICATE"

        if self.eligible_row_count != self.row_count:
            return "INCOMPLETE"

        return "OBSERVED_UNIQUE"


class KeyEvidence(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    columns: Annotated[tuple[KeyColumn, ...], Field(min_length=1)]
    counts: KeyCounts

    @property
    def column_names(self) -> tuple[str, ...]:
        return tuple(column.name for column in self.columns)

    @model_validator(mode="after")
    def validate_columns(self) -> Self:
        names: tuple[str, ...] = self.column_names
        if len(set(names)) != len(names):
            raise ValueError("duplicate key column names")

        if names != tuple(sorted(names)):
            raise ValueError("key columns must be sorted by name")

        return self


def _validate_presence_bounds(
    evidence: KeyEvidence, fields: tuple[FieldPresenceProfile, ...]
) -> None:
    counts: KeyCounts = evidence.counts
    missing = counts.missing_row_count
    unavailable: int = missing + counts.null_row_count
    if not (
        max(field.missing_count for field in fields)
        <= missing
        <= sum(field.missing_count for field in fields)
    ):
        raise ValueError("key missing population differs from presence bounds")

    if not (
        max(field.missing_count + field.null_count for field in fields)
        <= unavailable
        <= sum(field.missing_count + field.null_count for field in fields)
    ) or counts.null_row_count > sum(field.null_count for field in fields):
        raise ValueError("key null population differs from presence bounds")


class KeyDiscoveryProfile(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    schema_version: Literal[1] = 1
    policy: KeyDiscoveryPolicy
    presence: DatasetProfile
    assessments: tuple[KeyEvidence, ...]

    @model_validator(mode="after")
    def validate_assessments(self) -> Self:
        if self.policy.presence_policy != self.presence.policy:
            raise ValueError("key presence execution policy mismatch")

        if len(self.assessments) > self.policy.max_assessments:
            raise ValueError("key assessment budget exceeded")

        fields: dict[str, FieldPresenceProfile] = {
            field.name: field for field in self.presence.fields
        }
        seen: set[tuple[str, ...]] = set()
        kinds: dict[str, KeyKind] = {}
        for evidence in self.assessments:
            names: tuple[str, ...] = evidence.column_names
            if names in seen:
                raise ValueError("duplicate key assessment")

            seen.add(names)
            if len(names) > self.policy.max_key_width:
                raise ValueError("key width exceeds policy")

            if evidence.counts.row_count != self.presence.row_count:
                raise ValueError("key assessment row count differs from presence")

            for column in evidence.columns:
                if column.name not in fields:
                    raise ValueError("key column absent from presence profile")

                if column.name in kinds and kinds[column.name] != column.kind:
                    raise ValueError("inconsistent expected key column kind")

                kinds[column.name] = column.kind

            _validate_presence_bounds(evidence, fields=tuple(fields[name] for name in names))

        ordering: tuple[tuple[int, tuple[str, ...]], ...] = tuple(
            (len(item.column_names), item.column_names) for item in self.assessments
        )
        if ordering != tuple(sorted(ordering)):
            raise ValueError("key assessments must be sorted by width and column names")

        return self

    @property
    def qualified_name(self) -> str:
        return self.presence.qualified_name
