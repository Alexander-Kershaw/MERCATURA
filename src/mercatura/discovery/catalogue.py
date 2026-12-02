from datetime import UTC, datetime
from pathlib import Path

from mercatura.discovery.catalogue_schema import (
    CatalogueDataset,
    CataloguePayload,
    DiscoveryCatalogue,
)
from mercatura.discovery.comparison import (
    compare_estate_schemas,
)
from mercatura.discovery.comparison_schema import DatasetComparison
from mercatura.discovery.declared import (
    discover_declared_schemas,
)
from mercatura.discovery.fingerprint import (
    fingerprint_model,
    sha256_bytes,
    sha256_file,
)
from mercatura.discovery.manifest import (
    ManifestDataset,
    ProducerManifest,
    index_manifest_entries,
)
from mercatura.discovery.model import RegistryIdentifier, SourceRegistry
from mercatura.discovery.observed import (
    discover_observed_schemas,
)
from mercatura.discovery.observed_schema import ObservedSchema
from mercatura.discovery.schema import DeclaredSchema


def _validate_delivery_layout(
    data_directory: Path,
    expected_names: set[str],
) -> None:

    if not data_directory.is_dir():
        raise FileNotFoundError(f"source data directory not found: {data_directory}")

    actual_names: set[str] = {path.name for path in data_directory.glob(pattern="*.jsonl")}

    missing: list[str] = sorted(expected_names - actual_names)

    unexpected: list[str] = sorted(actual_names - expected_names)

    messages: list[str] = []

    if missing:
        messages.append("missing source files: " + ", ".join(missing))

    if unexpected:
        messages.append("unexpected source files: " + ", ".join(unexpected))

    if messages:
        raise ValueError("; ".join(messages))


def reconcile_manifest(
    registry: SourceRegistry,
    manifest: ProducerManifest,
    data_directory: Path,
) -> dict[str, ManifestDataset]:

    if not manifest.reconciliation_passed:
        raise ValueError("producer reconciliation did not pass")

    source_entries: dict[str, ManifestDataset] = index_manifest_entries(
        entries=manifest.source_datasets
    )

    internal_entries: dict[str, ManifestDataset] = index_manifest_entries(
        entries=manifest.internal_datasets
    )

    expected_source_names: set[RegistryIdentifier] = {
        definition.dataset_name for definition in registry.source_datasets
    }

    expected_internal_names: set[RegistryIdentifier] = {
        definition.dataset_name for definition in registry.internal_datasets
    }

    if set(source_entries) != expected_source_names:
        raise ValueError(
            "operational manifest coverage mismatch: "
            f"missing={sorted(expected_source_names - set(source_entries))}, "
            f"unexpected={sorted(set(source_entries) - expected_source_names)}"
        )

    if set(internal_entries) != expected_internal_names:
        raise ValueError("internal manifest coverage mismatch")

    expected_file_names: set[str] = set()

    for name, entry in source_entries.items():
        file_name: str = f"{name}.jsonl"

        permitted_manifest_names: set[str] = {
            file_name,
            f"data/{file_name}",
        }

        if entry.file_name not in permitted_manifest_names:
            raise ValueError(f"unexpected manifest file name: {name}")

        expected_file_names.add(file_name)

    for name, entry in internal_entries.items():
        if entry.file_name is not None:
            raise ValueError(f"internal dataset has an exported file: {name}")

    _validate_delivery_layout(
        data_directory,
        expected_names=expected_file_names,
    )

    return source_entries


def build_discovery_catalogue(
    *,
    registry_path: Path,
    source_root: Path,
    estate_directory: Path,
) -> DiscoveryCatalogue:

    manifest_path: Path = estate_directory / "manifest.json"
    data_directory: Path = estate_directory / "data"

    registry_bytes: bytes = registry_path.read_bytes()
    manifest_bytes: bytes = manifest_path.read_bytes()

    registry: SourceRegistry = SourceRegistry.model_validate_json(json_data=registry_bytes)

    manifest: ProducerManifest = ProducerManifest.model_validate_json(json_data=manifest_bytes)

    if estate_directory.name != manifest.simulation_id:
        raise ValueError("estate directory does not match simulation identity")

    manifest_entries: dict[str, ManifestDataset] = reconcile_manifest(
        registry,
        manifest,
        data_directory,
    )

    declared: tuple[DeclaredSchema, ...] = discover_declared_schemas(
        registry,
        source_root,
    )

    observed: tuple[ObservedSchema, ...] = discover_observed_schemas(
        registry,
        data_directory,
    )

    comparisons: tuple[DatasetComparison, ...] = compare_estate_schemas(
        declared_schemas=declared,
        observed_schemas=observed,
    )

    declared_by_name: dict[str, DeclaredSchema] = {
        schema.qualified_name: schema for schema in declared
    }

    observed_by_name: dict[str, ObservedSchema] = {
        schema.qualified_name: schema for schema in observed
    }

    comparisons_by_name: dict[str, DatasetComparison] = {
        result.qualified_name: result for result in comparisons
    }

    datasets: list[CatalogueDataset] = []

    for definition in registry.source_datasets:
        identity: str = definition.qualified_name

        entry: ManifestDataset = manifest_entries[definition.dataset_name]

        datasets.append(
            CatalogueDataset(
                definition=definition,
                manifest_row_count=entry.row_count,
                declared=declared_by_name[identity],
                observed=observed_by_name[identity],
                comparison=comparisons_by_name[identity],
            )
        )

    if registry_path.read_bytes() != registry_bytes:
        raise ValueError("source registry changed during discovery")

    if manifest_path.read_bytes() != manifest_bytes:
        raise ValueError("producer manifest changed during discovery")

    payload = CataloguePayload(
        simulation_id=manifest.simulation_id,
        generator_version=manifest.generator_version,
        registry_sha256=sha256_bytes(content=registry_bytes),
        manifest_sha256=sha256_bytes(content=manifest_bytes),
        datasets=tuple(
            sorted(
                datasets,
                key=lambda dataset: dataset.qualified_name,
            )
        ),
    )

    return DiscoveryCatalogue(
        catalogue_id=fingerprint_model(model=payload),
        created_at=datetime.now(UTC),
        payload=payload,
    )


def verify_catalogue_inputs(
    catalogue: DiscoveryCatalogue,
    *,
    registry_path: Path,
    estate_directory: Path,
) -> None:

    payload: CataloguePayload = catalogue.payload

    if estate_directory.name != payload.simulation_id:
        raise ValueError("estate directory does not match catalogue simulation")

    if sha256_file(path=registry_path) != payload.registry_sha256:
        raise ValueError("source registry fingerprint mismatch")

    manifest_path: Path = estate_directory / "manifest.json"

    if sha256_file(path=manifest_path) != payload.manifest_sha256:
        raise ValueError("producer manifest fingerprint mismatch")

    data_directory: Path = estate_directory / "data"

    _validate_delivery_layout(
        data_directory,
        expected_names={dataset.observed.file_name for dataset in payload.datasets},
    )

    for dataset in payload.datasets:
        observation: ObservedSchema = dataset.observed

        path: Path = data_directory / observation.file_name

        if path.stat().st_size != observation.file_size_bytes:
            raise ValueError(f"source file size mismatch: {dataset.qualified_name}")

        if sha256_file(path) != observation.file_sha256:
            raise ValueError(f"source file fingerprint mismatch: {dataset.qualified_name}")
