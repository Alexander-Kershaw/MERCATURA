from typing import Literal, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    model_validator,
)

"""
=================================================================================================

SOURCE PROFILING MODEL

=================================================================================================

This code defines a set of Pydantic models (data contracts) for the source profiling system.
The implementation utilizes Pydantic's BaseModel to create structured data models with 
validation and serialization capabilities, which enforce the structure, validity, and 
consistency of profiling results.

The model essentially defines how the results of profiling a dataset are represented, what
constitutes as a valid profiling result, and how any additional data quality mentrics may be
derived from the results. The actual reading of source files, execution of DuckDB queries, and
calculation of raw profiling counts are done in a seperate script.

-------------------------------------------------------------------------------------------------

Class Definitions:

1) ProfilingPolicy: Represents the profiling policy configuration, including the version and
   the number of threads to be used for profiling. The threads field refers the number
   of threads to be used for profiling, with a default value of 2 and a range between 1 and 32.

2) FieldPresenceProfile: Represents the profiling results for a specific field in the dataset.
   It includes the field name, row count, present count, missing count, and null count. It 
   also provides properties to calculate non-null count, presence rate, completeness rate,
   null rate.

3) DatasetProfile: Represents the overall profiling results for a dataset. It includes
   metadata such as schema version, catalogue ID, simulation ID, dataset name, source system,
   source SHA256, engine, engine version, profiling policy, row count, and a tuple of 
   FieldPresenceProfile instances representing the profiling results for each field 
   in the dataset. This aggregates all the field profiles and records the identity, provenance,
   and the execution metadata of the dataset profiling operation.

=================================================================================================
"""


class ProfilingPolicy(BaseModel):
    model_config = ConfigDict(
        frozen=True,
        extra="forbid",
    )

    policy_version: Literal["mercatura-profile-v1"] = "mercatura-profile-v1"
    threads: int = Field(
        default=2,
        ge=1,
        le=32,
    )


class FieldPresenceProfile(BaseModel):
    model_config = ConfigDict(
        frozen=True,
        extra="forbid",
    )
    name: str
    row_count: int = Field(ge=0)
    present_count: int = Field(ge=0)
    missing_count: int = Field(ge=0)
    null_count: int = Field(ge=0)

    @model_validator(mode="after")
    def validate_counts(self) -> Self:
        if self.present_count + self.missing_count != self.row_count:
            raise ValueError("field presence counts do not reconcile")

        if self.null_count > self.present_count:
            raise ValueError("null count exceeds present count")

        return self

    @property
    def non_null_count(self) -> int:
        return self.present_count - self.null_count

    @property
    def presence_rate(self) -> float | None:
        if self.row_count == 0:
            return None

        return self.present_count / self.row_count

    @property
    def completeness_rate(self) -> float | None:
        if self.row_count == 0:
            return None

        return self.non_null_count / self.row_count

    @property
    def null_rate(self) -> float | None:
        if self.row_count == 0:
            return None

        return self.null_count / self.row_count

    @property
    def missing_rate(self) -> float | None:
        if self.row_count == 0:
            return None

        return self.missing_count / self.row_count


class DatasetProfile(BaseModel):
    model_config = ConfigDict(
        frozen=True,
        extra="forbid",
    )

    schema_version: Literal[1] = 1
    catalogue_id: str = Field(
        pattern=r"^[0-9a-f]{64}$",
    )
    simulation_id: str
    dataset_name: str
    source_system: str
    source_sha256: str = Field(
        pattern=r"^[0-9a-f]{64}$",
    )
    engine: Literal["duckdb"] = "duckdb"
    engine_version: str
    policy: ProfilingPolicy
    row_count: int = Field(ge=0)
    fields: tuple[FieldPresenceProfile, ...]

    @model_validator(mode="after")
    def validate_fields(self) -> Self:
        names: list[str] = [field.name for field in self.fields]

        if len(names) != len(set(names)):
            raise ValueError("duplicate profiling field names")

        for field in self.fields:
            if field.row_count != self.row_count:
                raise ValueError(f"profile row count mismatch: {field.name}")

        return self

    @property
    def qualified_name(self) -> str:
        return f"{self.source_system}.{self.dataset_name}"

    @property
    def field_count(self) -> int:
        return len(self.fields)

    def get_field(
        self,
        name: str,
    ) -> FieldPresenceProfile:
        for field in self.fields:
            if field.name == name:
                return field

        raise KeyError(f"unknown profiling field: {self.qualified_name}.{name}")
