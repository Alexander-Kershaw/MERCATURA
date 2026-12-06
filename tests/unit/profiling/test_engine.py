import json
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import duckdb
import pytest
from pydantic import ValidationError

from mercatura.discovery.catalogue_schema import (
    CatalogueDataset,
    CataloguePayload,
    DiscoveryCatalogue,
)
from mercatura.discovery.comparison import compare_schemas
from mercatura.discovery.declared import inspect_declared_schema
from mercatura.discovery.fingerprint import fingerprint_model
from mercatura.discovery.model import DatasetDefinition
from mercatura.discovery.observed import inspect_jsonl
from mercatura.profiling.engine import (
    json_pointer,
    measure_presence,
    profile_dataset,
)
from mercatura.profiling.model import (
    DatasetProfile,
    FieldPresenceProfile,
    ProfilingPolicy,
)


@dataclass(frozen=True)
class ExampleRecord:
    record_id: str
    reference: str | None
    description: str | None = None


def _write_jsonl(
    path: Path,
    records: list[dict[str, object]],
) -> None:
    path.write_text(
        "".join(
            json.dumps(
                record,
                ensure_ascii=False,
            )
            + "\n"
            for record in records
        ),
        encoding="utf-8",
    )


@pytest.fixture
def example_catalogue(
    tmp_path: Path,
) -> tuple[DiscoveryCatalogue, Path]:
    estate = tmp_path / "sim_profile_test"
    data_directory = estate / "data"

    data_directory.mkdir(
        parents=True,
    )

    path = data_directory / "records.jsonl"

    _write_jsonl(
        path,
        [
            {
                "record_id": "A",
                "reference": "ABC",
            },
            {
                "record_id": "B",
                "reference": None,
            },
            {
                "record_id": "C",
                "additional_field": True,
            },
        ],
    )

    definition = DatasetDefinition(
        dataset_name="records",
        source_system="example",
        model_name="ExampleRecord",
        grain="One example record",
        visibility="source",
    )

    declared = inspect_declared_schema(
        definition,
        ExampleRecord,
    )

    observed = inspect_jsonl(
        definition,
        path,
    )

    comparison = compare_schemas(
        declared,
        observed,
    )

    dataset = CatalogueDataset(
        definition=definition,
        manifest_row_count=3,
        declared=declared,
        observed=observed,
        comparison=comparison,
    )

    payload = CataloguePayload(
        simulation_id="sim_profile_test",
        generator_version="test",
        registry_sha256="0" * 64,
        manifest_sha256="0" * 64,
        datasets=(dataset,),
    )

    catalogue = DiscoveryCatalogue(
        catalogue_id=fingerprint_model(payload),
        created_at=datetime.now(UTC),
        payload=payload,
    )

    return catalogue, estate


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("amount", "/amount"),
        ("a/b", "/a~1b"),
        ("a~b", "/a~0b"),
        ("a.b", "/a.b"),
        ("", "/"),
    ],
)
def test_json_pointer(
    name: str,
    expected: str,
) -> None:
    assert json_pointer(name) == expected


def test_missing_and_null_are_distinct(
    tmp_path: Path,
) -> None:
    path = tmp_path / "example.jsonl"

    _write_jsonl(
        path,
        [
            {"id": 1, "reference": None},
            {"id": 2},
            {"id": 3, "reference": "ABC"},
        ],
    )

    with duckdb.connect(":memory:") as connection:
        row_count, fields = measure_presence(
            connection,
            path,
            ("reference",),
        )

    profile = fields[0]

    assert row_count == 3

    assert profile.present_count == 2
    assert profile.missing_count == 1
    assert profile.null_count == 1
    assert profile.non_null_count == 1

    assert profile.presence_rate == pytest.approx(2 / 3)

    assert profile.completeness_rate == pytest.approx(1 / 3)


def test_special_json_property_names(
    tmp_path: Path,
) -> None:
    path = tmp_path / "example.jsonl"

    _write_jsonl(
        path,
        [
            {
                "a/b": "value",
                "a~b": None,
                "a.b": 10,
                "": True,
            }
        ],
    )

    with duckdb.connect(":memory:") as connection:
        row_count, fields = measure_presence(
            connection,
            path,
            ("a/b", "a~b", "a.b", ""),
        )

    assert row_count == 1

    assert all(field.present_count == 1 for field in fields)

    profiles = {field.name: field for field in fields}

    assert profiles["a~b"].null_count == 1


def test_empty_source(
    tmp_path: Path,
) -> None:
    path = tmp_path / "empty.jsonl"

    path.touch()

    with duckdb.connect(":memory:") as connection:
        row_count, fields = measure_presence(
            connection,
            path,
            ("amount",),
        )

    profile = fields[0]

    assert row_count == 0

    assert profile.present_count == 0
    assert profile.missing_count == 0
    assert profile.null_count == 0

    assert profile.presence_rate is None
    assert profile.completeness_rate is None
    assert profile.null_rate is None
    assert profile.missing_rate is None


def test_non_null_is_not_value_validity(
    tmp_path: Path,
) -> None:
    path = tmp_path / "example.jsonl"

    _write_jsonl(
        path,
        [
            {"amount": ""},
            {"amount": "not-a-decimal"},
            {"amount": "19.99"},
        ],
    )

    with duckdb.connect(":memory:") as connection:
        _, fields = measure_presence(
            connection,
            path,
            ("amount",),
        )

    profile = fields[0]

    assert profile.non_null_count == 3
    assert profile.completeness_rate == 1.0


def test_invalid_profile_counts() -> None:
    with pytest.raises(ValidationError):
        FieldPresenceProfile(
            name="amount",
            row_count=100,
            present_count=80,
            missing_count=10,
            null_count=0,
        )


def test_null_count_cannot_exceed_presence() -> None:
    with pytest.raises(ValidationError):
        FieldPresenceProfile(
            name="reference",
            row_count=10,
            present_count=5,
            missing_count=5,
            null_count=6,
        )


def test_invalid_thread_policy() -> None:
    with pytest.raises(ValidationError):
        ProfilingPolicy(
            threads=0,
        )


def test_catalogue_driven_profiling(
    example_catalogue: tuple[DiscoveryCatalogue, Path],
) -> None:
    catalogue, estate = example_catalogue

    profile = profile_dataset(
        catalogue,
        estate_directory=estate,
        qualified_name="example.records",
    )

    assert profile.catalogue_id == catalogue.catalogue_id

    assert profile.qualified_name == "example.records"
    assert profile.row_count == 3

    assert profile.engine == "duckdb"

    assert profile.field_count == 4

    reference = profile.get_field("reference")

    assert reference.present_count == 2
    assert reference.null_count == 1
    assert reference.missing_count == 1


def test_entirely_missing_declared_field(
    example_catalogue: tuple[DiscoveryCatalogue, Path],
) -> None:
    catalogue, estate = example_catalogue

    profile = profile_dataset(
        catalogue,
        estate_directory=estate,
        qualified_name="example.records",
    )

    description = profile.get_field("description")

    assert description.present_count == 0
    assert description.missing_count == 3
    assert description.null_count == 0


def test_undeclared_observed_field_is_profiled(
    example_catalogue: tuple[DiscoveryCatalogue, Path],
) -> None:
    catalogue, estate = example_catalogue

    profile = profile_dataset(
        catalogue,
        estate_directory=estate,
        qualified_name="example.records",
    )

    additional = profile.get_field("additional_field")

    assert additional.present_count == 1
    assert additional.missing_count == 2


def test_modified_source_is_rejected(
    example_catalogue: tuple[DiscoveryCatalogue, Path],
) -> None:
    catalogue, estate = example_catalogue

    path = estate / "data" / "records.jsonl"

    original = path.read_bytes()

    modified = original.replace(
        b'"ABC"',
        b'"XYZ"',
    )

    assert modified != original
    assert len(modified) == len(original)

    path.write_bytes(modified)

    with pytest.raises(
        ValueError,
        match="source file fingerprint mismatch",
    ):
        profile_dataset(
            catalogue,
            estate_directory=estate,
            qualified_name="example.records",
        )


def test_profile_serialization_round_trip(
    example_catalogue: tuple[DiscoveryCatalogue, Path],
) -> None:
    catalogue, estate = example_catalogue

    original: DatasetProfile = profile_dataset(
        catalogue,
        estate_directory=estate,
        qualified_name="example.records",
    )

    restored = type(original).model_validate_json(original.model_dump_json())

    assert restored == original
