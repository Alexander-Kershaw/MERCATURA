from decimal import Decimal
from pathlib import Path

import pytest

from mercatura.discovery.model import (
    DatasetDefinition,
    SourceRegistry,
)
from mercatura.discovery.observed import (
    ObservedSchemaError,
    classify_json_value,
    discover_observed_schemas,
    inspect_jsonl,
)
from mercatura.discovery.observed_schema import (
    ObservedField,
    ObservedSchema,
)


def _definition(
    dataset_name: str = "orders",
    visibility: str = "source",
) -> DatasetDefinition:
    return DatasetDefinition.model_validate(
        {
            "dataset_name": dataset_name,
            "source_system": "oms",
            "model_name": "Order",
            "grain": "One customer order",
            "visibility": visibility,
        }
    )


def _write_jsonl(
    path: Path,
    content: str,
) -> Path:
    path.write_text(
        data=content,
        encoding="utf-8",
    )

    return path


@pytest.mark.parametrize(
    argnames=("value", "expected"),
    argvalues=[
        ("19.99", "string"),
        ("東京", "string"),
        (42, "integer"),
        (1.5, "number"),
        (Decimal(value="19.99"), "number"),
        (True, "boolean"),
        (False, "boolean"),
        (None, "null"),
        (["A", "B"], "array"),
        ({"market": "GB"}, "object"),
    ],
)
def test_classify_json_value(
    value: object,
    expected: str,
) -> None:
    assert classify_json_value(value) == expected


def test_full_file_scan(
    tmp_path: Path,
) -> None:
    path: Path = _write_jsonl(
        path=tmp_path / "orders.jsonl",
        content=(
            '{"order_id":"A","amount":"19.99"}\n'
            '{"order_id":"B","amount":"25.00"}\n'
            '{"order_id":"C","amount":"30.00"}\n'
        ),
    )

    schema: ObservedSchema = inspect_jsonl(
        _definition(),
        path,
    )

    assert schema.row_count == 3
    assert schema.field_count == 2
    assert schema.qualified_name == "oms.orders"

    amount: ObservedField = schema.get_field(name="amount")

    assert amount.present_count == 3
    assert amount.missing_count == 0
    assert amount.null_count == 0
    assert amount.observed_types == ("string",)


def test_missing_and_null_are_distinct(
    tmp_path: Path,
) -> None:
    path: Path = _write_jsonl(
        path=tmp_path / "orders.jsonl",
        content=('{"reference":null}\n{}\n{"reference":"ABC"}\n'),
    )

    schema: ObservedSchema = inspect_jsonl(
        _definition(),
        path,
    )

    reference: ObservedField = schema.get_field(name="reference")

    assert reference.present_count == 2
    assert reference.missing_count == 1
    assert reference.null_count == 1
    assert reference.non_null_count == 1

    assert reference.observed_types == (
        "null",
        "string",
    )


def test_mixed_physical_types(
    tmp_path: Path,
) -> None:
    path: Path = _write_jsonl(
        path=tmp_path / "orders.jsonl",
        content=('{"amount":"19.99"}\n{"amount":"25.00"}\n{"amount":30.50}\n'),
    )

    schema: ObservedSchema = inspect_jsonl(
        _definition(),
        path,
    )

    amount: ObservedField = schema.get_field(name="amount")

    assert amount.heterogeneous is True

    counts: dict[str, int] = {entry.kind: entry.count for entry in amount.type_counts}

    assert counts == {
        "string": 2,
        "number": 1,
    }


def test_null_is_not_heterogeneous(
    tmp_path: Path,
) -> None:
    path: Path = _write_jsonl(
        path=tmp_path / "orders.jsonl",
        content=('{"reference":"ABC"}\n{"reference":null}\n'),
    )

    schema: ObservedSchema = inspect_jsonl(
        _definition(),
        path,
    )

    assert schema.get_field(name="reference").heterogeneous is False


def test_field_introduced_late(
    tmp_path: Path,
) -> None:
    path: Path = _write_jsonl(
        path=tmp_path / "orders.jsonl",
        content=('{"order_id":"A"}\n{"order_id":"B"}\n{"order_id":"C","new_field":true}\n'),
    )

    schema: ObservedSchema = inspect_jsonl(
        _definition(),
        path,
    )

    field: ObservedField = schema.get_field(name="new_field")

    assert field.present_count == 1
    assert field.missing_count == 2
    assert field.observed_types == ("boolean",)


def test_numeric_token_categories(
    tmp_path: Path,
) -> None:
    path: Path = _write_jsonl(
        path=tmp_path / "orders.jsonl",
        content=('{"value":10}\n{"value":10.0}\n{"value":1e1}\n'),
    )

    schema: ObservedSchema = inspect_jsonl(
        _definition(),
        path,
    )

    counts: dict[str, int] = {
        entry.kind: entry.count for entry in schema.get_field(name="value").type_counts
    }

    assert counts == {
        "integer": 1,
        "number": 2,
    }


def test_unicode_records(
    tmp_path: Path,
) -> None:
    path: Path = _write_jsonl(
        path=tmp_path / "orders.jsonl",
        content=('{"name":"東京"}\n{"name":"北京"}\n{"name":"Москва"}\n{"name":"서울"}\n'),
    )

    schema: ObservedSchema = inspect_jsonl(
        _definition(),
        path,
    )

    assert schema.row_count == 4

    assert schema.get_field(name="name").observed_types == ("string",)


def test_empty_file(
    tmp_path: Path,
) -> None:
    path: Path = _write_jsonl(
        path=tmp_path / "orders.jsonl",
        content="",
    )

    schema: ObservedSchema = inspect_jsonl(
        _definition(),
        path,
    )

    assert schema.row_count == 0
    assert schema.fields == ()


def test_invalid_json(
    tmp_path: Path,
) -> None:
    path: Path = _write_jsonl(
        path=tmp_path / "orders.jsonl",
        content=('{"order_id":"A"}\n{"order_id":\n'),
    )

    with pytest.raises(
        expected_exception=ObservedSchemaError,
        match="orders.jsonl:2: invalid JSON",  # noqa: RUF043
    ):
        inspect_jsonl(
            _definition(),
            path,
        )


def test_blank_record_is_rejected(
    tmp_path: Path,
) -> None:
    path: Path = _write_jsonl(
        path=tmp_path / "orders.jsonl",
        content='{"order_id":"A"}\n\n',
    )

    with pytest.raises(
        expected_exception=ObservedSchemaError,
        match="blank JSONL record",
    ):
        inspect_jsonl(
            _definition(),
            path,
        )


@pytest.mark.parametrize(
    argnames="content",
    argvalues=[
        '{"amount":10,"amount":20}\n',
        '{"nested":{"x":1,"x":2}}\n',
        '{"amount":NaN}\n',
        '{"amount":Infinity}\n',
        '{"amount":-Infinity}\n',
    ],
)
def test_ambiguous_or_nonstandard_json(
    tmp_path: Path,
    content: str,
) -> None:
    path: Path = _write_jsonl(
        tmp_path / "orders.jsonl",
        content,
    )

    with pytest.raises(
        expected_exception=ObservedSchemaError,
        match="invalid JSON record",
    ):
        inspect_jsonl(
            _definition(),
            path,
        )


@pytest.mark.parametrize(
    argnames="content",
    argvalues=[
        '["A","B"]\n',
        '"A"\n',
        "null\n",
        "42\n",
    ],
)
def test_non_object_record(
    tmp_path: Path,
    content: str,
) -> None:
    path: Path = _write_jsonl(
        tmp_path / "orders.jsonl",
        content,
    )

    with pytest.raises(
        expected_exception=ObservedSchemaError,
        match="expected a JSON object",
    ):
        inspect_jsonl(
            _definition(),
            path,
        )


def test_invalid_utf8(
    tmp_path: Path,
) -> None:
    path: Path = tmp_path / "orders.jsonl"

    path.write_bytes(data=b'{"name":"\xff"}\n')

    with pytest.raises(
        expected_exception=ObservedSchemaError,
        match="invalid UTF-8",
    ):
        inspect_jsonl(
            _definition(),
            path,
        )


def test_missing_file(
    tmp_path: Path,
) -> None:
    with pytest.raises(expected_exception=FileNotFoundError):
        inspect_jsonl(
            _definition(),
            tmp_path / "missing.jsonl",
        )


def test_field_order_is_deterministic(
    tmp_path: Path,
) -> None:
    path: Path = _write_jsonl(
        path=tmp_path / "orders.jsonl",
        content='{"z":1,"b":2,"a":3}\n',
    )

    schema: ObservedSchema = inspect_jsonl(
        _definition(),
        path,
    )

    assert tuple(field.name for field in schema.fields) == ("a", "b", "z")


def test_structural_accounting(
    tmp_path: Path,
) -> None:
    path: Path = _write_jsonl(
        path=tmp_path / "orders.jsonl",
        content=('{"a":1,"b":null}\n{"a":"one"}\n{"b":true,"c":[]}\n'),
    )

    schema: ObservedSchema = inspect_jsonl(
        _definition(),
        path,
    )

    for field in schema.fields:
        assert field.present_count + field.missing_count == schema.row_count

        assert field.null_count + field.non_null_count == field.present_count

        assert sum(entry.count for entry in field.type_counts) == field.present_count


def test_serialization_round_trip(
    tmp_path: Path,
) -> None:
    path: Path = _write_jsonl(
        path=tmp_path / "orders.jsonl",
        content='{"order_id":"A","amount":"19.99"}\n',
    )

    original: ObservedSchema = inspect_jsonl(
        _definition(),
        path,
    )

    restored: ObservedSchema = ObservedSchema.model_validate_json(
        json_data=original.model_dump_json()
    )

    assert restored == original


def test_internal_dataset_is_rejected(
    tmp_path: Path,
) -> None:
    definition: DatasetDefinition = _definition(
        dataset_name="demand_profiles",
        visibility="internal",
    )

    with pytest.raises(
        expected_exception=ValueError,
        match="internal simulator dataset",
    ):
        inspect_jsonl(
            definition,
            tmp_path / "demand_profiles.jsonl",
        )


def test_registry_discovery(
    tmp_path: Path,
) -> None:
    registry = SourceRegistry(
        schema_version=1,
        datasets=(
            _definition(dataset_name="orders"),
            _definition(dataset_name="order_items"),
            _definition(
                dataset_name="demand_profiles",
                visibility="internal",
            ),
        ),
    )

    _write_jsonl(
        path=tmp_path / "orders.jsonl",
        content='{"order_id":"A"}\n',
    )

    _write_jsonl(
        path=tmp_path / "order_items.jsonl",
        content='{"order_item_id":"B"}\n',
    )

    schemas: tuple[ObservedSchema, ...] = discover_observed_schemas(
        registry,
        data_directory=tmp_path,
    )

    assert tuple(schema.dataset_name for schema in schemas) == (
        "orders",
        "order_items",
    )
