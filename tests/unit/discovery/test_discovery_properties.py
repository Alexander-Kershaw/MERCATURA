"""Generated contracts for the source registry and metadata identity."""

import json

import pytest
from hypothesis import example, given, settings
from hypothesis import strategies as st
from pydantic import BaseModel, ValidationError

from mercatura.discovery.fingerprint import canonical_json_bytes, fingerprint_model
from mercatura.discovery.model import DatasetDefinition, SourceRegistry


def _definition(identifier: int) -> DatasetDefinition:
    return DatasetDefinition(
        dataset_name=f"dataset_{identifier}",
        source_system="example",
        model_name="ExampleRecord",
        grain="One source record",
        visibility="source" if identifier % 2 == 0 else "internal",
    )


@given(identifier=st.integers(min_value=0, max_value=1_000_000))
@settings(max_examples=100)
def test_metadata_identity_survives_round_trip_but_changes_with_content(identifier: int) -> None:
    definition = _definition(identifier)
    # A JSON document's key insertion order must not affect its metadata identity.
    reordered = DatasetDefinition.model_validate(
        dict(reversed(list(definition.model_dump(mode="json").items())))
    )
    restored = DatasetDefinition.model_validate_json(definition.model_dump_json())
    assert restored == reordered == definition
    assert canonical_json_bytes(restored) == canonical_json_bytes(reordered)
    assert fingerprint_model(restored) == fingerprint_model(definition)
    assert fingerprint_model(reordered) == fingerprint_model(definition)

    changed = DatasetDefinition.model_validate(
        {**definition.model_dump(), "grain": "One changed source record"}
    )
    assert canonical_json_bytes(changed) != canonical_json_bytes(definition)
    assert fingerprint_model(changed) != fingerprint_model(definition)


@given(
    identifiers=st.lists(st.integers(0, 1000), min_size=1, max_size=12, unique=True),
)
@settings(max_examples=100)
def test_registry_partitions_datasets_and_rejects_duplicate_names(identifiers: list[int]) -> None:
    datasets = tuple(_definition(identifier) for identifier in identifiers)
    registry = SourceRegistry(schema_version=1, datasets=datasets)

    assert registry.source_datasets == tuple(
        dataset for dataset in datasets if dataset.visibility == "source"
    )
    assert registry.internal_datasets == tuple(
        dataset for dataset in datasets if dataset.visibility == "internal"
    )
    assert len(registry.source_datasets) + len(registry.internal_datasets) == len(datasets)
    assert SourceRegistry.model_validate_json(registry.model_dump_json()) == registry

    duplicate = datasets[0]
    with pytest.raises(ValidationError, match="duplicate dataset_name"):
        SourceRegistry(schema_version=1, datasets=(*datasets, duplicate))


class _MetadataMap(BaseModel):
    fields: dict[str, int]


@given(
    fields=st.dictionaries(
        st.text(alphabet="abcdefé", min_size=1, max_size=6),
        st.integers(-100, 100),
        min_size=2,
        max_size=10,
    )
)
@example(fields={"z": 1, "a": 2, "é": 3})
@settings(max_examples=100)
def test_nested_metadata_mapping_order_does_not_affect_fingerprint(fields: dict[str, int]) -> None:
    # Unlike model attributes, nested dictionaries preserve insertion order
    # in model_dump(). This tests the canonical serializer itself.
    forward = _MetadataMap(fields=fields)
    backward = _MetadataMap(fields=dict(reversed(list(fields.items()))))
    assert list(forward.fields) != list(backward.fields)

    encoded = canonical_json_bytes(forward)
    assert json.loads(encoded) == {"fields": fields}
    assert encoded == canonical_json_bytes(backward)
    assert fingerprint_model(forward) == fingerprint_model(backward)
