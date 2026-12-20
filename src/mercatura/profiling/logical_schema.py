from typing import Annotated, Literal, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    StrictStr,
    model_validator,
)

from mercatura.profiling.model import DatasetProfile, FieldPresenceProfile, ProfilingPolicy

Count = Annotated[int, Field(ge=0, strict=True)]
FractionalDigits = Annotated[int, Field(ge=0, le=6, strict=True)]
NonNullLiteral = StrictStr | StrictInt | StrictBool
LogicalSkipReason = Literal["UNDECLARED", "NOT_APPLICABLE", "UNSUPPORTED_DECLARATION"]


class LogicalPolicy(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    policy_version: Literal["mercatura-logical-v1"] = "mercatura-logical-v1"
    decimal_policy: Literal["finite-exact-ascii-decimal-v1"] = "finite-exact-ascii-decimal-v1"
    date_policy: Literal["gregorian-extended-date-v1"] = "gregorian-extended-date-v1"
    timestamp_policy: Literal["extended-timestamp-max6-classify-offset-v1"] = (
        "extended-timestamp-max6-classify-offset-v1"
    )
    literal_policy: Literal["typed-exact-membership-v1"] = "typed-exact-membership-v1"
    presence_policy: ProfilingPolicy = Field(default_factory=ProfilingPolicy)


class LogicalCounts(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    non_null_count: Count
    valid_count: Count
    physical_mismatch_count: Count
    invalid_syntax_count: Count
    invalid_value_count: Count
    unsupported_precision_count: Count

    @model_validator(mode="after")
    def validate_counts(self) -> Self:
        if (
            self.valid_count
            + self.physical_mismatch_count
            + self.invalid_syntax_count
            + self.invalid_value_count
            + self.unsupported_precision_count
            != self.non_null_count
        ):
            raise ValueError("logical outcome counts do not reconcile")

        return self

    @property
    def valid_rate(self) -> float | None:
        if self.non_null_count == 0:
            return None

        return self.valid_count / self.non_null_count


class DecimalShape(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    max_integer_digits: Count
    max_scale: Count

    @property
    def required_precision(self) -> int:
        return max(1, self.max_integer_digits + self.max_scale)


class DecimalLogicalEvidence(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: Literal["decimal"] = "decimal"
    counts: LogicalCounts
    shape: DecimalShape | None

    @model_validator(mode="after")
    def validate_shape(self) -> Self:
        if (self.counts.valid_count == 0) != (self.shape is None):
            raise ValueError("decimal shape must exist exactly when valid values exist")

        if self.counts.unsupported_precision_count != 0:
            raise ValueError("decimal interpretation does not impose a target precision")

        return self


class DateLogicalEvidence(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: Literal["date"] = "date"
    counts: LogicalCounts

    @model_validator(mode="after")
    def validate_outcomes(self) -> Self:
        if self.counts.unsupported_precision_count != 0:
            raise ValueError("date interpretation has no fractional precision")

        return self


class TimestampLogicalEvidence(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: Literal["datetime"] = "datetime"
    counts: LogicalCounts
    offset_aware_count: Count
    naive_count: Count
    max_fractional_digits: FractionalDigits | None

    @model_validator(mode="after")
    def validate_outcomes(self) -> Self:
        if self.offset_aware_count + self.naive_count != self.counts.valid_count:
            raise ValueError("timestamp offset counts do not reconcile")

        if (self.counts.valid_count == 0) != (self.max_fractional_digits is None):
            raise ValueError("timestamp precision must exist exactly when valid values exist")

        return self


class LiteralLogicalEvidence(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: Literal["literal"] = "literal"
    counts: LogicalCounts
    allowed_values: tuple[NonNullLiteral, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_vocabulary(self) -> Self:
        typed_values = {(type(value), value) for value in self.allowed_values}
        if len(typed_values) != len(self.allowed_values):
            raise ValueError("duplicate typed literal values")

        if self.counts.invalid_syntax_count != 0 or self.counts.unsupported_precision_count != 0:
            raise ValueError("literal membership has no parsing or precision failures")

        return self


LogicalEvidence = Annotated[
    DecimalLogicalEvidence
    | DateLogicalEvidence
    | TimestampLogicalEvidence
    | LiteralLogicalEvidence,
    Field(discriminator="kind"),
]


class LogicalFieldProfile(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    evidence: LogicalEvidence | None = None
    skip_reason: LogicalSkipReason | None = None

    @model_validator(mode="after")
    def validate_assessment(self) -> Self:
        if (self.evidence is None) == (self.skip_reason is None):
            raise ValueError("field requires exactly one of logical evidence or skip reason")

        return self


class LogicalProfile(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    schema_version: Literal[1] = 1
    policy: LogicalPolicy
    presence: DatasetProfile
    fields: tuple[LogicalFieldProfile, ...]

    @model_validator(mode="after")
    def validate_evidence(self) -> Self:
        if self.presence.policy != self.policy.presence_policy:
            raise ValueError("presence execution policy mismatch")

        names: list[str] = [field.name for field in self.fields]
        if len(names) != len(set(names)):
            raise ValueError("duplicate logical field names")

        presence_fields: dict[str, FieldPresenceProfile] = {
            field.name: field for field in self.presence.fields
        }
        if set(names) != set(presence_fields):
            raise ValueError("logical field coverage mismatch")

        for field in self.fields:
            expected: int = presence_fields[field.name].non_null_count
            if field.evidence is not None and field.evidence.counts.non_null_count != expected:
                raise ValueError(f"logical population mismatch: {field.name}")

        return self

    @property
    def qualified_name(self) -> str:
        return self.presence.qualified_name

    @property
    def row_count(self) -> int:
        return self.presence.row_count

    @property
    def field_count(self) -> int:
        return len(self.fields)

    def get_field(self, name: str) -> LogicalFieldProfile:
        for field in self.fields:
            if field.name == name:
                return field

        raise KeyError(f"unknown logical field: {self.qualified_name}.{name}")
