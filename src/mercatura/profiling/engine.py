from pathlib import Path
from typing import Any

import duckdb

from mercatura.discovery.catalogue_schema import (
    CatalogueDataset,
    DiscoveryCatalogue,
)
from mercatura.discovery.fingerprint import sha256_file
from mercatura.discovery.observed_schema import ObservedField, ObservedSchema
from mercatura.profiling.model import (
    DatasetProfile,
    FieldPresenceProfile,
    ProfilingPolicy,
)

"""
======================================================================================================

SOURCE PROFILING ENGINE

======================================================================================================

With the profiling model established, the profiling engine is used to establish the presence of
data fields, the physical characteristics of the source data, and then reconcile it with the
canonical source data producer declarations.

The profiling engine essentially investigates the characteristics of a delivered population relative
to established producer expectations. This is done with a catalogue driven analytical execution
with DuckDB, providing exact field presence mesurements and the reconciliation of those 
measurements.

DuckDB is an embedded analytical engine, which is vectorised. So its execution processes batches of
values which reduces python interpreter overhead (python would do a sequential row boy row loop)

------------------------------------------------------------------------------------------------------

The profiling engine is responsible for the following:

1) Verify the source file against the discovery fingerprint (size and SHA256)
2) Measure the presence of each field in the source file using DuckDB
3) Reconcile the measured presence with the discovery fingerprint (present, missing, null counts)

------------------------------------------------------------------------------------------------------

Functions and their responsibilities:

1) json_pointer: Converts a field name into a JSON Pointer string, 
escaping special characters as needed.

2) measure_presence: Executes a DuckDB query to measure the presence of specified fields 
in a source file. It returns the total row count and a tuple of FieldPresenceProfile instances.

3) _verify_source_file: Verifies the source file against the discovery fingerprint, checking
the file size and SHA256 hash. Raises an error if the verification fails.

4) _reconcile_presence: Compares the measured presence of fields with the discovery fingerprint,
raising an error if there are discrepancies.

5) profile_dataset: The main function that orchestrates the profiling of a dataset. It verifies
the source file, measures field presence, reconciles the results, and returns a DatasetProfile
instance representing the profiling results.

======================================================================================================
"""


def json_pointer(field_name: str) -> str:

    escaped: str = field_name.replace("~", "~0").replace("/", "~1")

    return f"/{escaped}"


def measure_presence(
    connection: duckdb.DuckDBPyConnection,
    path: Path,
    field_names: tuple[str, ...],
) -> tuple[int, tuple[FieldPresenceProfile, ...]]:

    if len(field_names) != len(set(field_names)):
        raise ValueError("duplicate requested profiling fields")

    if not path.is_file():
        raise FileNotFoundError(path)

    if path.stat().st_size == 0:
        return (
            0,
            tuple(
                FieldPresenceProfile(
                    name=name,
                    row_count=0,
                    present_count=0,
                    missing_count=0,
                    null_count=0,
                )
                for name in field_names
            ),
        )

    if any(character in str(object=path.resolve()) for character in "*?[]"):
        raise ValueError("glob characters are not supported in profiling paths")

    expressions: list[str] = ["COUNT(*)"]
    parameters: list[str] = []

    for name in field_names:
        pointer: str = json_pointer(field_name=name)

        expressions.extend(
            [
                ("COUNT(*) FILTER (WHERE json_exists(json, ?))"),
                ("COUNT(*) FILTER (WHERE json_type(json, ?) = 'NULL')"),
            ]
        )

        parameters.extend([pointer, pointer])

    parameters.append(str(object=path.resolve()))

    query: str = (
        "SELECT " + ", ".join(expressions) + " FROM read_ndjson_objects(?, ignore_errors=false)"
    )

    result: tuple[Any, ...] | None = connection.execute(
        query,
        parameters,
    ).fetchone()

    if result is None:
        raise RuntimeError("profiling query returned no aggregate result")

    row_count = int(result[0])

    profiles: list[FieldPresenceProfile] = []

    for index, name in enumerate(iterable=field_names):
        offset: int = 1 + 2 * index

        present_count = int(result[offset])
        null_count = int(result[offset + 1])

        profiles.append(
            FieldPresenceProfile(
                name=name,
                row_count=row_count,
                present_count=present_count,
                missing_count=row_count - present_count,
                null_count=null_count,
            )
        )

    return row_count, tuple(profiles)


def _verify_source_file(
    dataset: CatalogueDataset,
    path: Path,
) -> str:

    observation: ObservedSchema = dataset.observed
    expected_digest: str | None = observation.file_sha256
    expected_size: int | None = observation.file_size_bytes

    if expected_digest is None or expected_size is None:
        raise ValueError(f"missing discovery fingerprint: {dataset.qualified_name}")

    if path.stat().st_size != expected_size:
        raise ValueError(f"source file size mismatch: {dataset.qualified_name}")

    actual_digest: str = sha256_file(path)

    if actual_digest != expected_digest:
        raise ValueError(f"source file fingerprint mismatch: {dataset.qualified_name}")

    return actual_digest


def _reconcile_presence(
    dataset: CatalogueDataset,
    row_count: int,
    profiles: tuple[FieldPresenceProfile, ...],
) -> None:

    if row_count != dataset.observed.row_count:
        raise ValueError(f"profiling row count differs from discovery: {dataset.qualified_name}")

    observed_fields: dict[str, ObservedField] = {
        field.name: field for field in dataset.observed.fields
    }

    for profile in profiles:
        observation: ObservedField | None = observed_fields.get(profile.name)

        if observation is None:
            expected_counts: tuple[int, int, int] = (
                0,
                row_count,
                0,
            )

        else:
            expected_counts = (
                observation.present_count,
                observation.missing_count,
                observation.null_count,
            )

        actual_counts: tuple[int, int, int] = (
            profile.present_count,
            profile.missing_count,
            profile.null_count,
        )

        if actual_counts != expected_counts:
            raise ValueError(
                "profiling presence evidence differs from discovery: "
                f"{dataset.qualified_name}.{profile.name}; "
                f"expected={expected_counts}, "
                f"actual={actual_counts}"
            )


def profile_dataset(
    catalogue: DiscoveryCatalogue,
    *,
    estate_directory: Path,
    qualified_name: str,
    policy: ProfilingPolicy | None = None,
) -> DatasetProfile:

    if policy is None:
        policy = ProfilingPolicy()

    if estate_directory.name != catalogue.payload.simulation_id:
        raise ValueError("estate directory does not match catalogue simulation")

    dataset: CatalogueDataset = catalogue.payload.get_dataset(qualified_name)
    source_path: Path = estate_directory / "data" / dataset.observed.file_name
    source_sha256: str = _verify_source_file(
        dataset,
        path=source_path,
    )

    field_names: tuple[str, ...] = tuple(
        sorted(
            {field.name for field in dataset.declared.fields}
            | {field.name for field in dataset.observed.fields}
        )
    )

    with duckdb.connect(
        database=":memory:",
        config={
            "threads": str(object=policy.threads),
        },
    ) as connection:
        row_count, profiles = measure_presence(
            connection,
            source_path,
            field_names,
        )

    _verify_source_file(
        dataset,
        path=source_path,
    )

    _reconcile_presence(
        dataset,
        row_count,
        profiles,
    )

    return DatasetProfile(
        catalogue_id=catalogue.catalogue_id,
        simulation_id=catalogue.payload.simulation_id,
        dataset_name=dataset.definition.dataset_name,
        source_system=dataset.definition.source_system,
        source_sha256=source_sha256,
        engine_version=duckdb.__version__,
        policy=policy,
        row_count=row_count,
        fields=profiles,
    )
