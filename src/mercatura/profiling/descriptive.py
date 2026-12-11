from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import duckdb

from mercatura.discovery.catalogue_schema import (
    CatalogueDataset,
    DiscoveryCatalogue,
)
from mercatura.discovery.fingerprint import sha256_file
from mercatura.discovery.observed_schema import ObservedField
from mercatura.discovery.schema import DeclaredField
from mercatura.profiling.descriptive_schema import (
    DescriptiveFieldProfile,
    DescriptivePolicy,
    DescriptiveProfile,
    NumericProfile,
    NumericSummary,
    ScalarFrequencyProfile,
)
from mercatura.profiling.engine import (
    json_pointer,
    profile_dataset,
)
from mercatura.profiling.model import DatasetProfile

"""
========================================================================================================

PROFILE DESCRIPTIVE ENGINE

========================================================================================================

With the descriptive profiling model established in descriptive_schema.py, this module implements 
the actual profiling engine that computes the descriptive statistics profile for a source dataset.
The engine leverages DuckDB for the efficient processing of JSON data and the computation of the 
various statistical measures. The engine materializes the dataset into a temporary DuckDB table. and
computes the scalar and numeric distributions for each field in the dataset. The results are then
compiled into a DescriptiveProfile object, which encapsulates the descriptive statistics for the 
entire dataset.

---------------------------------------------------------------------------------------------------------

Functionality Overview:

1. Materialization: The engine reads the source dataset (in NDJSON format) and materializes it into 
  a temporary DuckDB table for efficient querying.

2. Scalar Distribution Measurement: For each field in the dataset, the engine computes the scalar
  distribution, including frequency counts, distinct counts, singleton counts, maximum frequency,
  entropy, and concentration.

3. Numeric Distribution Measurement: For fields designated as numeric, the engine computes 
  additional statistics, including minimum, maximum, mean, variance, standard deviation, quartiles, 
  skewness, excess kurtosis, and outlier counts.

4. Validation: The engine validates the computed statistics against the expected counts and types,
  ensuring consistency with the declared schema and observed data.

5. Result Compilation: The engine compiles the results into a DescriptiveProfile object, which
 encapsulates the descriptive statistics for the entire dataset, including field-level profiles.

---------------------------------------------------------------------------------------------------------

Function definitions:

- materialize_records: Materializes the source dataset into a temporary DuckDB table and returns the
  number of records processed.

- measure_scalar_distribution: Computes the scalar distribution for a given field, returning a
  ScalarFrequencyProfile object.

- measure_numeric_distribution: Computes the numeric distribution for a given field, returning a
  NumericProfile object.

- _validate_numeric_policy: Validates the numeric profiling policy against the declared and observed
  fields in the dataset.

- describe_dataset: The main function that orchestrates the descriptive profiling process, returning
 a DescriptiveProfile object that encapsulates the descriptive statistics for the entire dataset.

---------------------------------------------------------------------------------------------------------

SQL Queries:

- SCALAR_FREQUENCY_SQL: SQL query to compute the scalar distribution for a given field, including 
frequency counts, distinct counts, singleton counts, maximum frequency, entropy, and concentration.

- NUMERIC_STATISTICS_SQL: SQL query to compute the numeric distribution for a given field, including
minimum, maximum, mean, variance, standard deviation, quartiles, skewness, excess kurtosis, 
and outlier counts.

========================================================================================================
"""


SCALAR_FREQUENCY_SQL = """
WITH extracted AS (
    SELECT
        json_type(json, ?) AS physical_type,
        json_extract_string(json, ?) AS scalar_text
    FROM profile_records
),
frequencies AS (
    SELECT
        physical_type,
        scalar_text,
        COUNT(*) AS frequency
    FROM extracted
    WHERE physical_type IN (
        'VARCHAR',
        'BIGINT',
        'UBIGINT',
        'DOUBLE',
        'BOOLEAN'
    )
      AND scalar_text IS NOT NULL
    GROUP BY
        physical_type,
        scalar_text
),
probabilities AS (
    SELECT
        frequency,
        frequency::DOUBLE
            / SUM(frequency) OVER () AS probability
    FROM frequencies
)
SELECT
    COALESCE(SUM(frequency), 0),
    COUNT(*),
    COUNT(*) FILTER (WHERE frequency = 1),
    COALESCE(MAX(frequency), 0),
    -SUM(probability * LOG2(probability)),
    SUM(probability * probability)
FROM probabilities
"""


NUMERIC_STATISTICS_SQL = """
WITH integer_values AS MATERIALIZED (
    SELECT
        TRY_CAST(
            json_extract_string(json, ?)
            AS BIGINT
        ) AS integer_value

    FROM profile_records

    WHERE json_type(json, ?) IN (
        'BIGINT',
        'UBIGINT'
    )
),
numeric_values AS MATERIALIZED (
    SELECT
        CASE
            WHEN integer_value BETWEEN
                -9007199254740991 AND 9007199254740991
            THEN integer_value::DOUBLE
            ELSE NULL
        END AS x
    FROM integer_values
),
statistics AS (
    SELECT
        COUNT(x) AS n,
        MIN(x) AS minimum,
        MAX(x) AS maximum,
        AVG(x) AS mean_value,
        VAR_POP(x) AS variance_value,
        STDDEV_POP(x) AS stddev_value,
        QUANTILE_CONT(x, 0.25) AS q1,
        QUANTILE_CONT(x, 0.50) AS median_value,
        QUANTILE_CONT(x, 0.75) AS q3,
        QUANTILE_CONT(x, 0.95) AS p95
    FROM numeric_values
),
higher_moments AS (
    SELECT
        AVG(
            POWER(
                (x - s.mean_value)
                / NULLIF(s.stddev_value, 0),
                3
            )
        ) AS skewness,

        AVG(
            POWER(
                (x - s.mean_value)
                / NULLIF(s.stddev_value, 0),
                4
            )
        ) - 3 AS excess_kurtosis,

        COUNT(*) FILTER (
            WHERE x < s.q1 - 1.5 * (s.q3 - s.q1)
        ) AS lower_outliers,

        COUNT(*) FILTER (
            WHERE x > s.q3 + 1.5 * (s.q3 - s.q1)
        ) AS upper_outliers

    FROM numeric_values
    CROSS JOIN statistics AS s
)
SELECT
    s.*,
    m.*
FROM statistics AS s
CROSS JOIN higher_moments AS m
"""


def materialize_records(
    connection: duckdb.DuckDBPyConnection,
    path: Path,
) -> int:

    if not path.is_file():
        raise FileNotFoundError(path)

    resolved_path = str(object=path.resolve())

    if any(character in resolved_path for character in "*?[]"):
        raise ValueError("glob characters are not supported in profiling paths")

    connection.execute(
        query="""
        CREATE TEMP TABLE profile_records (
            json JSON
        )
        """
    )

    if path.stat().st_size > 0:
        connection.execute(
            query="""
            INSERT INTO profile_records

            SELECT json
            FROM read_ndjson_objects(
                ?,
                ignore_errors=false
            )
            """,
            parameters=[resolved_path],
        )

    result: tuple[Any, ...] | None = connection.execute(
        query="SELECT COUNT(*) FROM profile_records"
    ).fetchone()

    if result is None:
        raise RuntimeError("materialized row count unavailable")

    return int(result[0])


def measure_scalar_distribution(
    connection: duckdb.DuckDBPyConnection,
    field_name: str,
    *,
    expected_non_null_count: int,
) -> ScalarFrequencyProfile:

    pointer: str = json_pointer(field_name)
    result: tuple[Any, ...] | None = connection.execute(
        query=SCALAR_FREQUENCY_SQL,
        parameters=[pointer, pointer],
    ).fetchone()

    if result is None:
        raise RuntimeError("scalar distribution query returned no result")

    non_null_count = int(result[0])

    if non_null_count != expected_non_null_count:
        raise ValueError(
            f"scalar population mismatch: {field_name}; "
            f"expected={expected_non_null_count}, "
            f"actual={non_null_count}"
        )

    entropy: float | None = max(0.0, float(result[4])) if result[4] is not None else None

    concentration: float | None = min(1.0, float(result[5])) if result[5] is not None else None

    return ScalarFrequencyProfile(
        non_null_count=non_null_count,
        distinct_count=int(result[1]),
        singleton_count=int(result[2]),
        max_frequency=int(result[3]),
        entropy_bits=entropy,
        concentration=concentration,
    )


def measure_numeric_distribution(
    connection: duckdb.DuckDBPyConnection,
    field_name: str,
    *,
    expected_non_null_count: int,
) -> NumericProfile:

    pointer: str = json_pointer(field_name)

    result: tuple[Any, ...] | None = connection.execute(
        query=NUMERIC_STATISTICS_SQL,
        parameters=[pointer, pointer],
    ).fetchone()

    if result is None:
        raise RuntimeError("numerical distribution query returned no result")

    count = int(result[0])

    if count != expected_non_null_count:
        raise ValueError(
            f"numeric values cannot be represented safely: "
            f"{field_name}; "
            f"expected={expected_non_null_count}, "
            f"actual={count}"
        )

    if count == 0:
        return NumericProfile(
            count=0,
            summary=None,
        )

    summary = NumericSummary(
        minimum=float(result[1]),
        maximum=float(result[2]),
        mean=float(result[3]),
        variance_pop=float(result[4]),
        stddev_pop=float(result[5]),
        q1=float(result[6]),
        median=float(result[7]),
        q3=float(result[8]),
        p95=float(result[9]),
        skewness_pop=(float(result[10]) if result[10] is not None else None),
        excess_kurtosis_pop=(float(result[11]) if result[11] is not None else None),
        lower_outlier_count=int(result[12]),
        upper_outlier_count=int(result[13]),
    )

    return NumericProfile(
        count=count,
        summary=summary,
    )


def _validate_numeric_policy(
    dataset: CatalogueDataset,
    policy: DescriptivePolicy,
) -> None:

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


def describe_dataset(
    catalogue: DiscoveryCatalogue,
    *,
    estate_directory: Path,
    qualified_name: str,
    policy: DescriptivePolicy | None = None,
) -> DescriptiveProfile:

    if policy is None:
        policy = DescriptivePolicy()

    dataset: CatalogueDataset = catalogue.payload.get_dataset(qualified_name)

    _validate_numeric_policy(
        dataset,
        policy,
    )

    presence: DatasetProfile = profile_dataset(
        catalogue,
        estate_directory=estate_directory,
        qualified_name=qualified_name,
        policy=policy.presence_policy,
    )

    source_path: Path = estate_directory / "data" / dataset.observed.file_name

    observed_fields: dict[str, ObservedField] = {
        field.name: field for field in dataset.observed.fields
    }

    numeric_fields: set[str] = set(policy.numeric_fields)

    results: list[DescriptiveFieldProfile] = []

    with TemporaryDirectory(prefix="mercatura-profile-") as temporary_directory:
        spill_directory: Path = Path(temporary_directory) / "spill"

        with duckdb.connect(
            database=":memory:",
            config={
                "threads": str(object=policy.presence_policy.threads),
                "temp_directory": str(object=spill_directory),
            },
        ) as connection:
            materialized_count: int = materialize_records(
                connection,
                path=source_path,
            )

            if materialized_count != presence.row_count:
                raise ValueError("descriptive materialized row count differs from presence profile")

            for field in presence.fields:
                observation: ObservedField | None = observed_fields.get(field.name)

                has_non_scalar_values: bool = observation is not None and bool(
                    {"array", "object"} & set(observation.non_null_types)
                )

                if has_non_scalar_values:
                    results.append(
                        DescriptiveFieldProfile(
                            name=field.name,
                            scalar_skip_reason=("NON_SCALAR_OBSERVED"),
                        )
                    )

                    continue

                scalar: ScalarFrequencyProfile = measure_scalar_distribution(
                    connection,
                    field_name=field.name,
                    expected_non_null_count=(field.non_null_count),
                )

                numeric: NumericProfile | None = None

                if field.name in numeric_fields:
                    numeric = measure_numeric_distribution(
                        connection,
                        field_name=field.name,
                        expected_non_null_count=(field.non_null_count),
                    )

                results.append(
                    DescriptiveFieldProfile(
                        name=field.name,
                        scalar=scalar,
                        numeric=numeric,
                    )
                )

    if sha256_file(path=source_path) != presence.source_sha256:
        raise ValueError("source file fingerprint changed during descriptive profiling")

    return DescriptiveProfile(
        policy=policy,
        presence=presence,
        fields=tuple(results),
    )
