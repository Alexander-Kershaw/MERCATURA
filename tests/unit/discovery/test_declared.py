from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID

import pytest

from mercatura.discovery.declared import (
    describe_type,
    discover_declared_schemas,
    inspect_declared_schema,
)
from mercatura.discovery.model import DatasetDefinition, RegistryIdentifier, SourceRegistry
from mercatura.discovery.registry import load_source_registry
from mercatura.discovery.schema import DeclaredField, DeclaredSchema, TypeDescriptor


@dataclass(frozen=True)
class ExampleTransaction:
    transaction_id: str
    amount: Decimal
    currency: Literal["GBP", "EUR"]
    transaction_date: date
    reference: str | None
    notes: str | None = None
    status: str = "CONFIRMED"
    tags: tuple[str, ...] = field(
        default_factory=tuple,
    )


def _definition() -> DatasetDefinition:
    return DatasetDefinition(
        dataset_name="example_transactions",
        source_system="example",
        model_name="ExampleTransaction",
        grain="One example transaction",
        visibility="source",
    )


@pytest.mark.parametrize(
    argnames=("annotation", "expected_kind"),
    argvalues=[
        (str, "string"),
        (int, "integer"),
        (float, "float"),
        (bool, "boolean"),
        (Decimal, "decimal"),
        (date, "date"),
        (datetime, "datetime"),
        (type(None), "null"),
    ],
)
def test_scalar_types(
    annotation: object,
    expected_kind: str,
) -> None:
    descriptor: TypeDescriptor = describe_type(annotation)

    assert descriptor.kind == expected_kind


def test_nullable_union() -> None:
    descriptor: TypeDescriptor = describe_type(annotation=str | None)

    assert descriptor.kind == "union"

    assert tuple(argument.kind for argument in descriptor.arguments) == ("string", "null")

    assert descriptor.nullable is True


def test_optional_annotation() -> None:
    descriptor: TypeDescriptor = describe_type(annotation=Decimal | None)

    assert descriptor.kind == "union"
    assert descriptor.nullable is True


def test_non_nullable_union() -> None:
    descriptor: TypeDescriptor = describe_type(annotation=str | int)

    assert descriptor.kind == "union"
    assert descriptor.nullable is False


def test_literal_values() -> None:
    descriptor: TypeDescriptor = describe_type(annotation=Literal["CONFIRMED", "CANCELLED"])

    assert descriptor.kind == "literal"

    assert descriptor.literal_values == (
        "CONFIRMED",
        "CANCELLED",
    )

    assert descriptor.nullable is False


def test_nullable_literal() -> None:
    descriptor: TypeDescriptor = describe_type(annotation=Literal["UNKNOWN", None])

    assert descriptor.nullable is True


def test_annotated_type() -> None:
    descriptor: TypeDescriptor = describe_type(annotation=Annotated[str, "example metadata"])

    assert descriptor.kind == "string"


def test_list_type() -> None:
    descriptor: TypeDescriptor = describe_type(annotation=list[int])

    assert descriptor.kind == "list"
    assert descriptor.arguments[0].kind == "integer"


def test_list_with_nullable_elements() -> None:
    descriptor: TypeDescriptor = describe_type(annotation=list[str | None])

    assert descriptor.nullable is False

    assert descriptor.arguments[0].nullable is True


def test_nullable_list() -> None:
    descriptor: TypeDescriptor = describe_type(annotation=list[str] | None)

    assert descriptor.nullable is True

    assert descriptor.arguments[0].kind == "list"

    assert descriptor.arguments[0].arguments[0].nullable is False


def test_variadic_tuple() -> None:
    descriptor: TypeDescriptor = describe_type(annotation=tuple[str, ...])

    assert descriptor.kind == "tuple"
    assert descriptor.variadic is True
    assert descriptor.arguments[0].kind == "string"


def test_fixed_tuple() -> None:
    descriptor: TypeDescriptor = describe_type(annotation=tuple[str, int])

    assert descriptor.kind == "tuple"
    assert descriptor.variadic is False

    assert tuple(argument.kind for argument in descriptor.arguments) == ("string", "integer")


def test_dictionary_type() -> None:
    descriptor: TypeDescriptor = describe_type(annotation=dict[str, Decimal])

    assert descriptor.kind == "dictionary"

    assert tuple(argument.kind for argument in descriptor.arguments) == ("string", "decimal")


def test_nested_type() -> None:
    descriptor: TypeDescriptor = describe_type(annotation=list[dict[str, Decimal | None]])

    assert descriptor.kind == "list"

    dictionary: TypeDescriptor = descriptor.arguments[0]

    assert dictionary.kind == "dictionary"

    value: TypeDescriptor = dictionary.arguments[1]

    assert value.kind == "union"
    assert value.nullable is True


def test_unsupported_annotation_is_rejected() -> None:
    with pytest.raises(
        expected_exception=TypeError,
        match="unsupported source annotation",
    ):
        describe_type(annotation=UUID)


def test_inspect_dataclass() -> None:
    schema: DeclaredSchema = inspect_declared_schema(
        definition=_definition(),
        model=ExampleTransaction,
    )

    assert schema.dataset_name == "example_transactions"

    assert schema.qualified_name == ("example.example_transactions")

    assert schema.model_name == "ExampleTransaction"

    assert schema.field_count == 8


def test_dataclass_field_order_is_preserved() -> None:
    schema: DeclaredSchema = inspect_declared_schema(
        definition=_definition(),
        model=ExampleTransaction,
    )

    assert tuple(field.name for field in schema.fields) == (
        "transaction_id",
        "amount",
        "currency",
        "transaction_date",
        "reference",
        "notes",
        "status",
        "tags",
    )


def test_declared_decimal_field() -> None:
    schema: DeclaredSchema = inspect_declared_schema(
        definition=_definition(),
        model=ExampleTransaction,
    )

    amount: DeclaredField = schema.get_field(name="amount")

    assert amount.data_type.kind == "decimal"
    assert amount.nullable is False


def test_declared_controlled_vocabulary() -> None:
    schema: DeclaredSchema = inspect_declared_schema(
        definition=_definition(),
        model=ExampleTransaction,
    )

    currency: DeclaredField = schema.get_field(name="currency")

    assert currency.data_type.kind == "literal"

    assert currency.data_type.literal_values == (
        "GBP",
        "EUR",
    )


def test_nullable_field_without_default() -> None:
    schema: DeclaredSchema = inspect_declared_schema(
        definition=_definition(),
        model=ExampleTransaction,
    )

    reference: DeclaredField = schema.get_field(name="reference")

    assert reference.nullable is True
    assert reference.default_kind == "none"


def test_nullable_field_with_default() -> None:
    schema: DeclaredSchema = inspect_declared_schema(
        definition=_definition(),
        model=ExampleTransaction,
    )

    notes: DeclaredField = schema.get_field(name="notes")

    assert notes.nullable is True
    assert notes.default_kind == "value"


def test_non_nullable_field_with_default() -> None:
    schema: DeclaredSchema = inspect_declared_schema(
        definition=_definition(),
        model=ExampleTransaction,
    )

    status: DeclaredField = schema.get_field(name="status")

    assert status.nullable is False
    assert status.default_kind == "value"


def test_default_factory_discovery() -> None:
    schema: DeclaredSchema = inspect_declared_schema(
        definition=_definition(),
        model=ExampleTransaction,
    )

    tags: DeclaredField = schema.get_field(name="tags")

    assert tags.default_kind == "factory"

    assert tags.data_type.kind == "tuple"


def test_nullable_field_count() -> None:
    schema: DeclaredSchema = inspect_declared_schema(
        definition=_definition(),
        model=ExampleTransaction,
    )

    assert schema.nullable_field_count == 2


def test_unknown_field_is_rejected() -> None:
    schema: DeclaredSchema = inspect_declared_schema(
        definition=_definition(),
        model=ExampleTransaction,
    )

    with pytest.raises(
        expected_exception=KeyError,
        match="unknown field",
    ):
        schema.get_field(name="missing")


def test_non_dataclass_is_rejected() -> None:
    with pytest.raises(
        expected_exception=TypeError,
        match="is not a dataclass",
    ):
        inspect_declared_schema(
            definition=_definition(),
            model=str,
        )


def test_model_name_mismatch() -> None:
    definition = DatasetDefinition(
        dataset_name="example_transactions",
        source_system="example",
        model_name="DifferentModel",
        grain="One example transaction",
        visibility="source",
    )

    with pytest.raises(
        expected_exception=ValueError,
        match="registered model name mismatch",
    ):
        inspect_declared_schema(
            definition,
            ExampleTransaction,
        )


def test_schema_serialization_round_trip() -> None:
    original: DeclaredSchema = inspect_declared_schema(
        definition=_definition(),
        model=ExampleTransaction,
    )

    restored: DeclaredSchema = DeclaredSchema.model_validate_json(
        json_data=original.model_dump_json()
    )

    assert restored == original


def test_canonical_declared_schemas() -> None:
    repository_root: Path = Path(__file__).resolve().parents[3]

    registry: SourceRegistry = load_source_registry(
        path=repository_root / "configs" / "discovery" / "source_registry.json"
    )

    schemas: tuple[DeclaredSchema, ...] = discover_declared_schemas(
        registry,
        source_root=repository_root / "src" / "mercatura" / "source",
    )

    assert len(schemas) == 30

    by_name: dict[str, DeclaredSchema] = {schema.dataset_name: schema for schema in schemas}

    expected_names: set[RegistryIdentifier] = {
        definition.dataset_name for definition in registry.source_datasets
    }

    assert set(by_name) == expected_names

    assert "demand_profiles" not in by_name

    assert all(schema.field_count > 0 for schema in schemas)

    orders: DeclaredSchema = by_name["orders"]

    assert orders.get_field(name="order_total").data_type.kind == "decimal"

    payments: DeclaredSchema = by_name["payment_attempts"]

    assert set(payments.get_field(name="payment_status").data_type.literal_values) == {
        "DECLINED",
        "CAPTURED",
        "VOIDED",
    }
