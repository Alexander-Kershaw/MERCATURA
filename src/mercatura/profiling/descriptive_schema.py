from decimal import Decimal, localcontext
from math import isclose, log2, sqrt
from typing import Literal, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    model_validator,
)

from mercatura.discovery.catalogue_schema import CatalogueDataset
from mercatura.discovery.observed_schema import ObservedField
from mercatura.discovery.schema import DeclaredField
from mercatura.profiling.model import (
    DatasetProfile,
    FieldPresenceProfile,
    ProfilingPolicy,
)

"""
============================================================================================================

DESCRIPTIVE PROFILING MODEL

============================================================================================================

Descriptive profiling includes the statistical analysis of the data values originating from source 
data in a discovery catalogue. The discovery catalogue is the collection of metadata describing the 
data, this is fed into a presence profile which defines the overall presence of data fields and 
various counts such as null counts, and some completeness metrics.

This is then fed into the descriptive profiling where deeper analysis of the data is performed, in 
conjunction with a statistical applicability policy which defines the rules for how the data is to 
be statistically analysed.

-------------------------------------------------------------------------------------------------------------

Statistical analysis includes the following:

- Scalar frequency analysis, which includes the following metrics:
    - Non-null count
    - Distinct count
    - Singleton count
    - Maximum frequency
    - Entropy (in bits)
    - Concentration 

- Numerical analysis, which includes the following metrics:
    - Minimum
    - Maximum
    - Mean
    - Variance (population)
    - Standard deviation (population)
    - Quantiles (Q1, Median, Q3, P95) 
    - Skewness (population)
    - Excess kurtosis (population)
    - lower outlier count
    - upper outlier count

-------------------------------------------------------------------------------------------------------------

Class descriptions:

- DescriptivePolicy: Defines the policy for descriptive profiling, including the version, equality 
  policy, presence policy, and numeric fields to be analysed.

- ScalarFrequencyProfile: Represents the frequency profile of scalar values, including counts and
  statistical measures. 

- NumericSummary: Represents the summary statistics of numerical values, including minimum, maximum,
  mean, variance, standard deviation, quantiles, skewness, excess kurtosis, and outlier counts.

- NumericProfile: Represents the profile of numerical values, including count and summary 
  statistics.

- DescriptiveFieldProfile: Represents the profile of a single field, including its name, scalar 
  frequency profile, numeric profile.

============================================================================================================
"""


class DescriptivePolicy(BaseModel):
    model_config = ConfigDict(
        frozen=True,
        extra="forbid",
    )
    policy_version: Literal["mercatura-descriptive-v2"] = "mercatura-descriptive-v2"
    equality_policy: Literal["duckdb-json-type-and-text-v1"] = "duckdb-json-type-and-text-v1"
    presence_policy: ProfilingPolicy = Field(
        default_factory=ProfilingPolicy,
    )
    numeric_fields: tuple[str, ...] = ()

    @model_validator(mode="after")
    def validate_numeric_fields(self) -> Self:
        if len(self.numeric_fields) != len(set(self.numeric_fields)):
            raise ValueError("duplicate numerical profiling fields")

        return self


class ScalarFrequencyProfile(BaseModel):
    model_config = ConfigDict(
        frozen=True,
        extra="forbid",
        allow_inf_nan=False,
    )

    non_null_count: int = Field(ge=0)
    distinct_count: int = Field(ge=0)
    singleton_count: int = Field(ge=0)
    max_frequency: int = Field(ge=0)
    entropy_bits: float | None = Field(ge=0)
    concentration: float | None = Field(ge=0, le=1)

    @model_validator(mode="after")
    def validate_statistics(self) -> Self:
        n: int = self.non_null_count
        d: int = self.distinct_count
        s: int = self.singleton_count
        f: int = self.max_frequency

        if n == 0:
            if (
                d != 0
                or s != 0
                or f != 0
                or self.entropy_bits is not None
                or self.concentration is not None
            ):
                raise ValueError("invalid empty scalar distribution")

            return self

        if not 1 <= d <= n:
            raise ValueError("invalid distinct count")

        if not 0 <= s <= d:
            raise ValueError("invalid singleton count")

        if not 1 <= f <= n - d + 1:
            raise ValueError("invalid maximum frequency")

        if f * d < n:
            raise ValueError("maximum frequency cannot explain population")

        if s + 2 * (d - s) > n:
            raise ValueError("singleton counts cannot explain population")

        repeated_distinct_count: int = d - s
        repeated_population: int = n - s

        if repeated_distinct_count == 0:
            if n != s or f != 1:
                raise ValueError("all singleton distribution cannot explain population")

        else:
            if f < 2:
                raise ValueError("repeated values require a maximum frequency of at least 2")

            minimum_repeat_population: int = f + 2 * (repeated_distinct_count - 1)
            maximum_repeat_population: int = f * repeated_distinct_count

            if not minimum_repeat_population <= repeated_population <= maximum_repeat_population:
                raise ValueError(
                    "repeated population is inconsistent with maximum frequency counts"
                )

        if self.entropy_bits is None or self.concentration is None:
            raise ValueError("non-empty distribution requires statistics")

        if self.entropy_bits > log2(d) + 1e-9:
            raise ValueError("entropy exceeds theoretical maximum")

        if self.concentration < 1 / d - 1e-9:
            raise ValueError("concentration below theoretical minimum")

        return self

    @property
    def relative_cardinality(self) -> float | None:
        if self.non_null_count == 0:
            return None

        return self.distinct_count / self.non_null_count

    @property
    def singleton_rate(self) -> float | None:
        if self.non_null_count == 0:
            return None

        return self.singleton_count / self.non_null_count

    @property
    def duplicate_excess(self) -> int:
        return self.non_null_count - self.distinct_count

    @property
    def duplicate_participating_rows(self) -> int:
        return self.non_null_count - self.singleton_count

    @property
    def dominance_rate(self) -> float | None:
        if self.non_null_count == 0:
            return None

        return self.max_frequency / self.non_null_count

    @property
    def normalized_entropy(self) -> float | None:
        if self.distinct_count <= 1 or self.entropy_bits is None:
            return None

        return min(
            1.0,
            self.entropy_bits / log2(self.distinct_count),
        )


class NumericSummary(BaseModel):
    model_config = ConfigDict(
        frozen=True,
        extra="forbid",
        allow_inf_nan=False,
    )

    minimum: float
    maximum: float
    mean: float
    variance_pop: float = Field(ge=0)
    stddev_pop: float = Field(ge=0)
    q1: Decimal = Field(max_digits=18, decimal_places=2)
    median: Decimal = Field(max_digits=18, decimal_places=2)
    q3: Decimal = Field(max_digits=18, decimal_places=2)
    p95: Decimal = Field(max_digits=18, decimal_places=2)
    skewness_pop: float | None
    excess_kurtosis_pop: float | None
    lower_outlier_count: int = Field(ge=0)
    upper_outlier_count: int = Field(ge=0)

    @model_validator(mode="after")
    def validate_summary(self) -> Self:
        if not (self.minimum <= self.q1 <= self.median <= self.q3 <= self.p95 <= self.maximum):
            raise ValueError("invalid quantile ordering")

        if not self.minimum <= self.mean <= self.maximum:
            raise ValueError("mean outside population bounds")

        if self.stddev_pop == 0:
            if self.skewness_pop is not None or self.excess_kurtosis_pop is not None:
                raise ValueError("standardized moments undefined for zero variance")

        elif self.skewness_pop is None or self.excess_kurtosis_pop is None:
            raise ValueError("non-constant population requires standardized moments")

        if not isclose(
            self.stddev_pop,
            sqrt(self.variance_pop),
            rel_tol=1e-12,
            abs_tol=0.0,
        ):
            raise ValueError("variance and standard deviation are inconsistent")

        is_constant = self.minimum == self.maximum
        has_zero_variance = self.variance_pop == 0

        if is_constant != has_zero_variance:
            raise ValueError("population range and variance are inconsistent")

        if is_constant and self.outlier_count != 0:
            raise ValueError("constant population cannot contain outliers")

        if self.skewness_pop is not None and self.excess_kurtosis_pop is not None:
            minimum_kurtosis = self.skewness_pop * self.skewness_pop - 2.0

            if self.excess_kurtosis_pop < minimum_kurtosis and not isclose(
                self.excess_kurtosis_pop,
                minimum_kurtosis,
                rel_tol=1e-12,
                abs_tol=1e-12,
            ):
                raise ValueError("population moments violate Pearson's inequality")

        return self

    @property
    def interquartile_range(self) -> Decimal:
        with localcontext() as ctx:
            ctx.prec = 40

            return self.q3 - self.q1

    @property
    def lower_fence(self) -> Decimal:
        with localcontext() as ctx:
            ctx.prec = 40

            return self.q1 - Decimal(value="1.5") * self.interquartile_range

    @property
    def upper_fence(self) -> Decimal:
        with localcontext() as ctx:
            ctx.prec = 40

            return self.q3 + Decimal(value="1.5") * self.interquartile_range

    @property
    def outlier_count(self) -> int:
        return self.lower_outlier_count + self.upper_outlier_count


class NumericProfile(BaseModel):
    model_config = ConfigDict(
        frozen=True,
        extra="forbid",
    )

    count: int = Field(ge=0)
    summary: NumericSummary | None

    @model_validator(mode="after")
    def validate_population(self) -> Self:
        if self.count == 0:
            if self.summary is not None:
                raise ValueError("empty numerical population has a summary")

            return self

        if self.summary is None:
            raise ValueError("non-empty numerical population lacks a summary")

        if self.summary.outlier_count > self.count:
            raise ValueError("outlier count exceeds population")

        if self.count == 1 and self.summary.minimum != self.summary.maximum:
            raise ValueError("singleton population has inconsistent bounds")

        return self

    @property
    def outlier_rate(self) -> float | None:
        if self.summary is None:
            return None

        return self.summary.outlier_count / self.count


class DescriptiveFieldProfile(BaseModel):
    model_config = ConfigDict(
        frozen=True,
        extra="forbid",
    )

    name: str
    scalar: ScalarFrequencyProfile | None = None
    scalar_skip_reason: Literal["NON_SCALAR_OBSERVED"] | None = None
    numeric: NumericProfile | None = None

    @model_validator(mode="after")
    def validate_measurements(self) -> Self:
        if self.scalar is None:
            if self.scalar_skip_reason is None:
                raise ValueError("missing scalar profile requires a skip reason")

            if self.numeric is not None:
                raise ValueError("non-scalar field cannot have numerical statistics")

        elif self.scalar_skip_reason is not None:
            raise ValueError("measured scalar field cannot have a skip reason")

        return self


class DescriptiveProfile(BaseModel):
    model_config = ConfigDict(
        frozen=True,
        extra="forbid",
    )

    schema_version: Literal[2] = 2
    policy: DescriptivePolicy
    presence: DatasetProfile
    fields: tuple[DescriptiveFieldProfile, ...]

    @model_validator(mode="after")
    def validate_evidence(self) -> Self:
        if self.presence.policy != self.policy.presence_policy:
            raise ValueError("presence execution policy mismatch")

        names: list[str] = [field.name for field in self.fields]

        if len(names) != len(set(names)):
            raise ValueError("duplicate descriptive field names")

        presence_fields: dict[str, FieldPresenceProfile] = {
            field.name: field for field in self.presence.fields
        }

        if set(names) != set(presence_fields):
            raise ValueError("descriptive field coverage mismatch")

        numeric_names: set[str] = {field.name for field in self.fields if field.numeric is not None}

        if numeric_names != set(self.policy.numeric_fields):
            raise ValueError("numerical profiling policy mismatch")

        for field in self.fields:
            expected = presence_fields[field.name].non_null_count

            if field.scalar is not None and field.scalar.non_null_count != expected:
                raise ValueError(f"scalar population mismatch: {field.name}")

            if field.numeric is not None and field.numeric.count != expected:
                raise ValueError(f"numerical population mismatch: {field.name}")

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

    def get_field(
        self,
        name: str,
    ) -> DescriptiveFieldProfile:
        for field in self.fields:
            if field.name == name:
                return field

        raise KeyError(f"unknown descriptive field: {self.qualified_name}.{name}")


def validate_numeric_policy(dataset: CatalogueDataset, policy: DescriptivePolicy) -> None:

    declared_fields: dict[str, DeclaredField] = {
        field.name: field for field in dataset.declared.fields
    }

    observed_fields: dict[str, ObservedField] = {
        field.name: field for field in dataset.observed.fields
    }

    for name in policy.numeric_fields:
        declared: DeclaredField | None = declared_fields.get(name)

        if declared is None:
            raise ValueError(f"unknown declared numerical field: {name}")

        if declared.data_type.kind != "integer":
            raise ValueError(
                f"numerical profiling currently requires a declared integer field: {name}"
            )

        observed: ObservedField | None = observed_fields.get(name)

        if observed is not None:
            incompatible_types = set(observed.non_null_types) - {"integer"}

            if incompatible_types:
                raise ValueError(f"incompatible observed numerical types: {name}")
