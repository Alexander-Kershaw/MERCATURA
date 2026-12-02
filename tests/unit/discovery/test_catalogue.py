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
