import json
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

import pytest
from pydantic import ValidationError

from mercatura.discovery import catalogue as catalogue_module
from mercatura.discovery.catalogue import (
    build_discovery_catalogue,
    verify_catalogue_inputs,
)
from mercatura.discovery.catalogue_schema import (
    CatalogueDataset,
    CataloguePayload,
    DiscoveryCatalogue,
)
from mercatura.discovery.catalogue_store import (
    load_catalogue,
    publish_catalogue,
    render_catalogue_report,
)
from mercatura.discovery.declared import (
    inspect_declared_schema,
)
from mercatura.discovery.fingerprint import (
    fingerprint_model,
    sha256_file,
)
from mercatura.discovery.model import SourceRegistry
from mercatura.discovery.schema import DeclaredSchema


@dataclass(frozen=True)
class ExampleOrder:
    order_id: str
    amount: Decimal


@pytest.fixture
def catalogue_inputs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[Path, Path, Path]:
    registry_path = tmp_path / "source_registry.json"
    source_root = tmp_path / "source"

    estate_directory = tmp_path / "sim_test"

    data_directory = estate_directory / "data"

    data_directory.mkdir(
        parents=True,
    )

    registry_path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "datasets": [
                    {
                        "dataset_name": "orders",
                        "source_system": "oms",
                        "model_name": "ExampleOrder",
                        "grain": "One order",
                        "visibility": "source",
                    },
                    {
                        "dataset_name": "demand_profiles",
                        "source_system": "simulation",
                        "model_name": "DemandProfile",
                        "grain": "One demand profile",
                        "visibility": "internal",
                    },
                ],
            }
        ),
        encoding="utf-8",
    )

    manifest = {
        "simulation_id": "sim_test",
        "generator_version": "0.1.0",
        "reconciliation_passed": True,
        "source_datasets": [
            {
                "dataset_name": "orders",
                "row_count": 1,
                "file_name": "orders.jsonl",
            }
        ],
        "internal_datasets": [
            {
                "dataset_name": "demand_profiles",
                "row_count": 1,
                "file_name": None,
            }
        ],
    }

    (estate_directory / "manifest.json").write_text(
        json.dumps(manifest),
        encoding="utf-8",
    )

    (data_directory / "orders.jsonl").write_text(
        '{"order_id":"A","amount":"19.99"}\n',
        encoding="utf-8",
    )

    def fake_declared_discovery(
        registry: SourceRegistry,
        _source_root: Path,
    ) -> tuple[DeclaredSchema, ...]:
        return (
            inspect_declared_schema(
                registry.get_dataset("orders"),
                ExampleOrder,
            ),
        )

    monkeypatch.setattr(
        catalogue_module,
        "discover_declared_schemas",
        fake_declared_discovery,
    )

    return (
        registry_path,
        source_root,
        estate_directory,
    )


def _build(
    inputs: tuple[Path, Path, Path],
) -> DiscoveryCatalogue:
    registry_path, source_root, estate_directory = inputs

    return build_discovery_catalogue(
        registry_path=registry_path,
        source_root=source_root,
        estate_directory=estate_directory,
    )


def test_build_catalogue(
    catalogue_inputs: tuple[Path, Path, Path],
) -> None:
    catalogue = _build(catalogue_inputs)

    payload = catalogue.payload

    assert payload.dataset_count == 1
    assert payload.row_count == 1

    assert payload.declared_field_count == 2
    assert payload.observed_field_count == 2

    assert payload.compatible_count == 1
    assert payload.incompatible_count == 0

    assert payload.datasets[0].qualified_name == ("oms.orders")

    assert catalogue.catalogue_id == fingerprint_model(payload)


def test_source_file_fingerprint(
    catalogue_inputs: tuple[Path, Path, Path],
) -> None:
    catalogue = _build(catalogue_inputs)

    path = catalogue_inputs[2] / "data" / "orders.jsonl"

    observed = catalogue.payload.datasets[0].observed

    assert observed.file_sha256 == sha256_file(path)

    assert observed.file_size_bytes == path.stat().st_size


def test_catalogue_identity_is_deterministic(
    catalogue_inputs: tuple[Path, Path, Path],
) -> None:
    first = _build(catalogue_inputs)
    second = _build(catalogue_inputs)

    assert first.catalogue_id == second.catalogue_id
    assert first.payload == second.payload


def test_source_value_change_changes_catalogue_identity(
    catalogue_inputs: tuple[Path, Path, Path],
) -> None:
    first = _build(catalogue_inputs)

    path = catalogue_inputs[2] / "data" / "orders.jsonl"

    path.write_text(
        '{"order_id":"A","amount":"29.99"}\n',
        encoding="utf-8",
    )

    second = _build(catalogue_inputs)

    assert first.catalogue_id != second.catalogue_id

    assert first.payload.observed_field_count == second.payload.observed_field_count

    assert first.payload.row_count == second.payload.row_count

    assert second.payload.compatible_count == 1


def test_catalogue_publication_round_trip(
    catalogue_inputs: tuple[Path, Path, Path],
    tmp_path: Path,
) -> None:
    original = _build(catalogue_inputs)

    path = publish_catalogue(
        original,
        tmp_path / "discovery",
    )

    assert path.is_file()

    restored = load_catalogue(path)

    assert restored == original


def test_publication_is_idempotent(
    catalogue_inputs: tuple[Path, Path, Path],
    tmp_path: Path,
) -> None:
    first = _build(catalogue_inputs)
    second = _build(catalogue_inputs)

    output_root = tmp_path / "discovery"

    first_path = publish_catalogue(
        first,
        output_root,
    )

    first_bytes = first_path.read_bytes()

    second_path = publish_catalogue(
        second,
        output_root,
    )

    assert first_path == second_path

    assert second_path.read_bytes() == first_bytes


def test_modified_catalogue_is_rejected(
    catalogue_inputs: tuple[Path, Path, Path],
    tmp_path: Path,
) -> None:
    catalogue = _build(catalogue_inputs)

    path = publish_catalogue(
        catalogue,
        tmp_path / "discovery",
    )

    document = json.loads(path.read_text(encoding="utf-8"))

    document["payload"]["registry_sha256"] = "0" * 64

    path.write_text(
        json.dumps(document),
        encoding="utf-8",
    )

    with pytest.raises(
        ValidationError,
        match="catalogue fingerprint mismatch",
    ):
        load_catalogue(path)


def test_verify_catalogue_inputs(
    catalogue_inputs: tuple[Path, Path, Path],
) -> None:
    catalogue = _build(catalogue_inputs)

    verify_catalogue_inputs(
        catalogue,
        registry_path=catalogue_inputs[0],
        estate_directory=catalogue_inputs[2],
    )


def test_modified_source_file_is_detected(
    catalogue_inputs: tuple[Path, Path, Path],
) -> None:
    catalogue = _build(catalogue_inputs)

    path = catalogue_inputs[2] / "data" / "orders.jsonl"

    path.write_text(
        '{"order_id":"A","amount":"29.99"}\n',
        encoding="utf-8",
    )

    with pytest.raises(
        ValueError,
        match="source file fingerprint mismatch",
    ):
        verify_catalogue_inputs(
            catalogue,
            registry_path=catalogue_inputs[0],
            estate_directory=catalogue_inputs[2],
        )


def test_missing_source_file_is_rejected(
    catalogue_inputs: tuple[Path, Path, Path],
) -> None:
    path = catalogue_inputs[2] / "data" / "orders.jsonl"

    path.unlink()

    with pytest.raises(
        ValueError,
        match="missing source files",
    ):
        _build(catalogue_inputs)


def test_unregistered_source_file_is_rejected(
    catalogue_inputs: tuple[Path, Path, Path],
) -> None:
    path = catalogue_inputs[2] / "data" / "unexpected.jsonl"

    path.write_text(
        '{"id":1}\n',
        encoding="utf-8",
    )

    with pytest.raises(
        ValueError,
        match="unexpected source files",
    ):
        _build(catalogue_inputs)


def test_manifest_row_count_mismatch(
    catalogue_inputs: tuple[Path, Path, Path],
) -> None:
    path = catalogue_inputs[2] / "manifest.json"

    manifest = json.loads(path.read_text(encoding="utf-8"))

    manifest["source_datasets"][0]["row_count"] = 100

    path.write_text(
        json.dumps(manifest),
        encoding="utf-8",
    )

    with pytest.raises(
        ValueError,
        match="manifest row count mismatch",
    ):
        _build(catalogue_inputs)


def test_incompatible_schema_can_be_catalogued(
    catalogue_inputs: tuple[Path, Path, Path],
) -> None:
    path = catalogue_inputs[2] / "data" / "orders.jsonl"

    path.write_text(
        '{"order_id":"A","amount":19.99}\n',
        encoding="utf-8",
    )

    catalogue = _build(catalogue_inputs)

    assert catalogue.payload.incompatible_count == 1


def test_render_catalogue_report(
    catalogue_inputs: tuple[Path, Path, Path],
) -> None:
    catalogue = _build(catalogue_inputs)

    report = render_catalogue_report(catalogue)

    assert "# Mercatura Source Discovery Report" in report
    assert catalogue.catalogue_id in report
    assert "oms.orders" in report
    assert "COMPATIBLE" in report


@pytest.mark.parametrize(
    ("fault", "expected_error"),
    [
        ("failed_reconciliation", "producer reconciliation did not pass"),
        ("source_missing", "operational manifest coverage mismatch"),
        ("internal_missing", "internal manifest coverage mismatch"),
        ("incorrect_file", "unexpected manifest file name"),
        ("internal_export", "internal dataset has an exported file"),
        ("wrong_simulation", "estate directory does not match simulation identity"),
        ("duplicate_manifest_entry", "duplicate manifest dataset identities"),
    ],
)
def test_invalid_producer_manifest_is_rejected(
    catalogue_inputs: tuple[Path, Path, Path],
    fault: str,
    expected_error: str,
) -> None:
    path = catalogue_inputs[2] / "manifest.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))

    if fault == "failed_reconciliation":
        manifest["reconciliation_passed"] = False
    elif fault == "source_missing":
        manifest["source_datasets"] = []
    elif fault == "internal_missing":
        manifest["internal_datasets"] = []
    elif fault == "incorrect_file":
        manifest["source_datasets"][0]["file_name"] = "wrong.jsonl"
    elif fault == "internal_export":
        manifest["internal_datasets"][0]["file_name"] = "demand_profiles.jsonl"
    elif fault == "duplicate_manifest_entry":
        manifest["source_datasets"].append(manifest["source_datasets"][0])
    else:
        manifest["simulation_id"] = "sim_other"

    path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(ValueError, match=expected_error):
        _build(catalogue_inputs)


def test_missing_data_directory_is_rejected(
    catalogue_inputs: tuple[Path, Path, Path],
) -> None:
    data_directory = catalogue_inputs[2] / "data"
    (data_directory / "orders.jsonl").unlink()
    data_directory.rmdir()

    with pytest.raises(FileNotFoundError, match="source data directory not found"):
        _build(catalogue_inputs)


@pytest.mark.parametrize(
    ("fault", "expected_error"),
    [
        ("registry", "source registry changed during discovery"),
        ("manifest", "producer manifest changed during discovery"),
    ],
)
def test_metadata_change_during_discovery_is_rejected(
    catalogue_inputs: tuple[Path, Path, Path],
    monkeypatch: pytest.MonkeyPatch,
    fault: str,
    expected_error: str,
) -> None:
    registry_path, _, estate = catalogue_inputs
    changed_path = registry_path if fault == "registry" else estate / "manifest.json"
    original_discover = catalogue_module.discover_declared_schemas

    def discover_then_modify(
        registry: SourceRegistry,
        source_root: Path,
    ) -> tuple[DeclaredSchema, ...]:
        declared = original_discover(registry, source_root)

        # A whitespace-only change preserves the JSON meaning but alters its identity.
        changed_path.write_bytes(changed_path.read_bytes() + b"\n")

        return declared

    monkeypatch.setattr(
        catalogue_module,
        "discover_declared_schemas",
        discover_then_modify,
    )

    with pytest.raises(ValueError, match=expected_error):
        _build(catalogue_inputs)


@pytest.mark.parametrize(
    ("fault", "expected_error"),
    [
        ("registry", "source registry fingerprint mismatch"),
        ("manifest", "producer manifest fingerprint mismatch"),
        ("size", "source file size mismatch"),
        ("estate", "estate directory does not match catalogue simulation"),
    ],
)
def test_catalogue_input_verification_rejects_changed_artifacts(
    catalogue_inputs: tuple[Path, Path, Path],
    fault: str,
    expected_error: str,
) -> None:
    catalogue = _build(catalogue_inputs)
    registry_path, _, estate = catalogue_inputs

    if fault == "estate":
        renamed_estate = estate.with_name("sim_other")
        estate.rename(renamed_estate)
        estate = renamed_estate
    else:
        paths = {
            "registry": registry_path,
            "manifest": estate / "manifest.json",
            "size": estate / "data" / "orders.jsonl",
        }
        changed = paths[fault]
        changed.write_bytes(changed.read_bytes() + b"\n")

    with pytest.raises(ValueError, match=expected_error):
        verify_catalogue_inputs(
            catalogue,
            registry_path=registry_path,
            estate_directory=estate,
        )


@pytest.mark.parametrize(
    ("fault", "expected_error"),
    [
        ("internal", "internal dataset in catalogue"),
        ("identity", "catalogue dataset identity mismatch"),
        ("model", "catalogue model identity mismatch"),
        ("digest", "missing source file fingerprint"),
        ("size", "missing source file fingerprint"),
        ("filename", "unexpected source file name"),
        ("comparison", "inconsistent catalogue comparison"),
    ],
)
def test_catalogue_dataset_rejects_invalid_evidence(
    catalogue_inputs: tuple[Path, Path, Path],
    fault: str,
    expected_error: str,
) -> None:
    dataset = _build(catalogue_inputs).payload.datasets[0]
    data = dataset.model_dump()

    if fault == "internal":
        data["definition"]["visibility"] = "internal"
    elif fault == "identity":
        data["observed"]["source_system"] = "other"
    elif fault == "model":
        data["declared"]["model_name"] = "OtherOrder"
    elif fault == "digest":
        data["observed"]["file_sha256"] = None
    elif fault == "size":
        data["observed"]["file_size_bytes"] = None
    elif fault == "filename":
        data["observed"]["file_name"] = "other.jsonl"
    else:
        data["comparison"]["row_count"] += 1

    with pytest.raises(ValidationError, match=expected_error):
        CatalogueDataset.model_validate(data)


@pytest.mark.parametrize(
    ("fault", "expected_error"),
    [
        ("qualified", "duplicate catalogue dataset identities"),
        ("unqualified", "duplicate unqualified catalogue dataset names"),
        ("ordering", "catalogue datasets must be sorted by identity"),
    ],
)
def test_catalogue_payload_rejects_invalid_dataset_collection(
    catalogue_inputs: tuple[Path, Path, Path],
    fault: str,
    expected_error: str,
) -> None:
    payload = _build(catalogue_inputs).payload
    first = payload.datasets[0]

    second_data = first.model_dump()
    if fault != "qualified":
        for component in ("definition", "declared", "observed", "comparison"):
            second_data[component]["source_system"] = "archive"

            if fault == "ordering":
                second_data[component]["dataset_name"] = "archived_orders"

        if fault == "ordering":
            second_data["observed"]["file_name"] = "archived_orders.jsonl"

    second = CatalogueDataset.model_validate(second_data)

    data = payload.model_dump()
    data["datasets"] = (first.model_dump(), second.model_dump())

    with pytest.raises(ValidationError, match=expected_error):
        CataloguePayload.model_validate(data)


def test_catalogue_publication_rejects_conflicting_content(
    catalogue_inputs: tuple[Path, Path, Path],
    tmp_path: Path,
) -> None:
    original = _build(catalogue_inputs)
    output_root = tmp_path / "discovery"
    destination = publish_catalogue(original, output_root)

    source = catalogue_inputs[2] / "data" / "orders.jsonl"
    source.write_text(
        '{"order_id":"A","amount":"29.99"}\n',
        encoding="utf-8",
    )
    different = _build(catalogue_inputs)
    assert different.catalogue_id != original.catalogue_id

    # A different, valid catalogue occupies the original content-addressed path.
    conflicting_content = different.model_dump_json().encode("utf-8")
    destination.write_bytes(conflicting_content)

    with pytest.raises(ValueError, match="catalogue content-address collision"):
        publish_catalogue(original, output_root)

    assert destination.read_bytes() == conflicting_content


def test_report_preserves_structural_findings(
    catalogue_inputs: tuple[Path, Path, Path],
) -> None:
    source = catalogue_inputs[2] / "data" / "orders.jsonl"
    source.write_text(
        '{"order_id":"A","amount":19.99}\n',
        encoding="utf-8",
    )

    report = render_catalogue_report(_build(catalogue_inputs))

    assert "INCOMPATIBLE_PHYSICAL_TYPE" in report
    assert "INCOMPATIBLE" in report
    assert "| oms.orders | amount | INCOMPATIBLE_PHYSICAL_TYPE | ERROR | 1 |" in report
