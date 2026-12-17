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


def test_duplicate_requested_fields_are_rejected(
    tmp_path: Path,
) -> None:
    path = tmp_path / "records.jsonl"

    _write_jsonl(path, [{"amount": 10}])

    with duckdb.connect(":memory:") as connection:
        with pytest.raises(
            ValueError,
            match="duplicate requested profiling fields",
        ):
            measure_presence(
                connection,
                path,
                ("amount", "amount"),
            )


def test_missing_source_file_is_rejected(
    tmp_path: Path,
) -> None:
    path = tmp_path / "missing.jsonl"

    with duckdb.connect(":memory:") as connection:
        with pytest.raises(FileNotFoundError):
            measure_presence(
                connection,
                path,
                ("amount",),
            )


@pytest.mark.parametrize("character", ["*", "?", "[", "]"])
def test_glob_characters_in_source_path_are_rejected(
    tmp_path: Path,
    character: str,
) -> None:
    path = tmp_path / f"records{character}.jsonl"

    _write_jsonl(path, [{"amount": 10}])

    with duckdb.connect(":memory:") as connection:
        with pytest.raises(
            ValueError,
            match="glob characters are not supported",
        ):
            measure_presence(
                connection,
                path,
                ("amount",),
            )


def test_source_size_mismatch_is_rejected(
    example_catalogue: tuple[DiscoveryCatalogue, Path],
) -> None:
    catalogue, estate = example_catalogue
    path = estate / "data" / "records.jsonl"

    path.write_bytes(path.read_bytes() + b"\n")

    with pytest.raises(
        ValueError,
        match="source file size mismatch",
    ):
        profile_dataset(
            catalogue,
            estate_directory=estate,
            qualified_name="example.records",
        )


def test_incorrect_estate_directory_is_rejected(
    example_catalogue: tuple[DiscoveryCatalogue, Path],
) -> None:
    catalogue, estate = example_catalogue

    incorrect_estate = estate.parent / "incorrect_simulation"
    incorrect_estate.mkdir()

    with pytest.raises(
        ValueError,
        match="estate directory does not match catalogue simulation",
    ):
        profile_dataset(
            catalogue,
            estate_directory=incorrect_estate,
            qualified_name="example.records",
        )


@pytest.mark.parametrize(
    ("fault", "expected_error"),
    [
        (
            "row_count",
            "profiling row count differs from discovery",
        ),
        (
            "field_presence",
            "profiling presence evidence differs from discovery",
        ),
    ],
)
def test_inconsistent_discovery_evidence_is_rejected(
    example_catalogue: tuple[DiscoveryCatalogue, Path],
    fault: str,
    expected_error: str,
) -> None:
    catalogue, estate = example_catalogue

    dataset = catalogue.payload.get_dataset("example.records")
    observed_data = dataset.observed.model_dump()

    if fault == "row_count":
        # Simulate discovery incorrectly recording an extra row
        # in which every observed field was absent.
        observed_data["row_count"] += 1

        for field in observed_data["fields"]:
            field["missing_count"] += 1

    else:
        # Simulate discovery incorrectly recording the
        # non-null reference value as absent.
        for field in observed_data["fields"]:
            if field["name"] == "reference":
                field["present_count"] = 1
                field["missing_count"] = 2

                field["type_counts"] = tuple(
                    entry for entry in field["type_counts"] if entry["kind"] == "null"
                )

    observed = type(dataset.observed).model_validate(observed_data)

    inconsistent_dataset = CatalogueDataset(
        definition=dataset.definition,
        manifest_row_count=observed.row_count,
        declared=dataset.declared,
        observed=observed,
        comparison=compare_schemas(
            dataset.declared,
            observed,
        ),
    )

    payload = CataloguePayload(
        simulation_id=catalogue.payload.simulation_id,
        generator_version=catalogue.payload.generator_version,
        registry_sha256=catalogue.payload.registry_sha256,
        manifest_sha256=catalogue.payload.manifest_sha256,
        datasets=(inconsistent_dataset,),
    )

    inconsistent_catalogue = DiscoveryCatalogue(
        catalogue_id=fingerprint_model(payload),
        created_at=catalogue.created_at,
        payload=payload,
    )

    with pytest.raises(
        ValueError,
        match=expected_error,
    ):
        profile_dataset(
            inconsistent_catalogue,
            estate_directory=estate,
            qualified_name="example.records",
        )


def test_non_empty_null_and_missing_rates() -> None:
    profile = FieldPresenceProfile(
        name="reference",
        row_count=3,
        present_count=2,
        missing_count=1,
        null_count=1,
    )

    assert profile.null_rate == pytest.approx(1 / 3)
    assert profile.missing_rate == pytest.approx(1 / 3)


@pytest.mark.parametrize(
    ("fault", "expected_error"),
    [
        (
            "duplicate_fields",
            "duplicate profiling field names",
        ),
        (
            "row_count",
            "profile row count mismatch",
        ),
    ],
)
def test_invalid_dataset_profile_is_rejected(
    example_catalogue: tuple[DiscoveryCatalogue, Path],
    fault: str,
    expected_error: str,
) -> None:
    catalogue, estate = example_catalogue

    profile = profile_dataset(
        catalogue,
        estate_directory=estate,
        qualified_name="example.records",
    )

    payload = profile.model_dump()

    if fault == "duplicate_fields":
        payload["fields"] = (
            profile.fields[0],
            profile.fields[0],
        )
    else:
        payload["row_count"] = profile.row_count + 1

    with pytest.raises(
        ValidationError,
        match=expected_error,
    ):
        DatasetProfile.model_validate(payload)


def test_unknown_profiling_field_is_rejected(
    example_catalogue: tuple[DiscoveryCatalogue, Path],
) -> None:
    catalogue, estate = example_catalogue

    profile = profile_dataset(
        catalogue,
        estate_directory=estate,
        qualified_name="example.records",
    )

    with pytest.raises(
        KeyError,
        match="unknown profiling field",
    ):
        profile.get_field("nonexistent_field")
