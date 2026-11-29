from dataclasses import MISSING, fields, is_dataclass
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from types import NoneType, UnionType
from typing import (
    Annotated,
    Any,
    Literal,
    Union,
    get_args,
    get_origin,
    get_type_hints,
)

from mercatura.discovery.model import (
    DatasetDefinition,
    SourceRegistry,
)
from mercatura.discovery.resolver import (
    resolve_source_models,
)
from mercatura.discovery.schema import (
    DeclaredField,
    DeclaredSchema,
    DefaultKind,
    LiteralValue,
    TypeDescriptor,
    TypeKind,
)

"""
========================================================================================================

DECLARED SCHEMA INSPECTOR

========================================================================================================

The main underlying principal in this implementation is recursive descent. 

The describe_type(annotation) function does this. When this function encounters a simple type
it returns immediately, and when it encounters a compound type, the functions calls itself for each
contained type, for example:

      describle_type(dict[str, Decimal | None])

This invocation contains a simple and compounded type, the flow is as follows:

- dict[str, Decimal | None] is split into str and Decimal | None, each of which get their own
  describe_type invocations.

- This results in a divergent syntactic tree structure, the with desribe_type(str) and 
  describe_type(Decimal | None)

- describe_type(str) is simple, they type is string, but describe_type(Decimal | None) is still 
  a compound, so describe_type gets invoked again for the component types

- Now there is describe_type(Decimal) amd describe_type(NoneType) which extracts the
  Decimal and NoneType and completes the tree

This flow describes recursive descent over a type structure and it is particularly useful 
when a schema can contain arbitrary nested structures.


========================================================================================================
"""

SCALAR_TYPES: dict[type[object], TypeKind] = {
    str: "string",
    int: "integer",
    float: "float",
    bool: "boolean",
    Decimal: "decimal",
    date: "date",
    datetime: "datetime",
    NoneType: "null",
}


def describe_type(
    annotation: object,
) -> TypeDescriptor:

    origin = get_origin(annotation)

    args: tuple[object, ...] = get_args(annotation)

    if origin is Annotated:
        return describe_type(annotation=args[0])

    if isinstance(annotation, type):
        scalar_kind = SCALAR_TYPES.get(annotation)

        if scalar_kind is not None:
            return TypeDescriptor(
                kind=scalar_kind,
            )

    if origin is Union or origin is UnionType:
        return TypeDescriptor(
            kind="union",
            arguments=tuple(describe_type(argument) for argument in args),
        )

    if origin is Literal:
        values: list[LiteralValue] = []

        for value in args:
            if value is None or isinstance(
                value,
                (str, int, bool),
            ):
                values.append(value)

            else:
                raise TypeError(f"unsupported literal value: {value!r}")

        return TypeDescriptor(
            kind="literal",
            literal_values=tuple(values),
        )

    if origin is list:
        if len(args) != 1:
            raise TypeError(f"invalid list annotation: {annotation!r}")

        return TypeDescriptor(
            kind="list",
            arguments=(describe_type(annotation=args[0]),),
        )

    if origin is tuple:
        if len(args) == 2 and args[1] is Ellipsis:
            return TypeDescriptor(
                kind="tuple",
                arguments=(describe_type(annotation=args[0]),),
                variadic=True,
            )

        if not args:
            raise TypeError(f"unsupported empty or untyped tuple: {annotation!r}")

        return TypeDescriptor(
            kind="tuple",
            arguments=tuple(describe_type(annotation=argument) for argument in args),
        )

    if origin is dict:
        if len(args) != 2:
            raise TypeError(f"invalid dictionary annotation: {annotation!r}")

        return TypeDescriptor(
            kind="dictionary",
            arguments=tuple(describe_type(annotation=argument) for argument in args),
        )

    raise TypeError(f"unsupported source annotation: {annotation!r}")


def inspect_declared_schema(
    definition: DatasetDefinition,
    model: type[object],
) -> DeclaredSchema:

    if not is_dataclass(obj=model):
        raise TypeError(f"{model.__name__} is not a dataclass")

    if model.__name__ != definition.model_name:
        raise ValueError(
            f"registered model name mismatch: "
            f"expected {definition.model_name}, "
            f"received {model.__name__}"
        )

    hints: dict[str, Any] = get_type_hints(
        obj=model,
        include_extras=True,
    )

    declared_fields: list[DeclaredField] = []

    for source_field in fields(class_or_instance=model):
        if source_field.name not in hints:
            raise ValueError(f"missing type annotation: {model.__name__}.{source_field.name}")

        annotation: object = hints[source_field.name]

        try:
            descriptor: TypeDescriptor = describe_type(annotation)

        except TypeError as exc:
            raise TypeError(f"cannot describe {model.__name__}.{source_field.name}: {exc}") from exc

        default_kind: DefaultKind

        if source_field.default_factory is not MISSING:
            default_kind = "factory"

        elif source_field.default is not MISSING:
            default_kind = "value"

        else:
            default_kind = "none"

        declared_fields.append(
            DeclaredField(
                name=source_field.name,
                data_type=descriptor,
                nullable=descriptor.nullable,
                default_kind=default_kind,
            )
        )

    return DeclaredSchema(
        dataset_name=definition.dataset_name,
        source_system=definition.source_system,
        model_name=definition.model_name,
        model_module=model.__module__,
        fields=tuple(declared_fields),
    )


def discover_declared_schemas(
    registry: SourceRegistry,
    source_root: Path,
) -> tuple[DeclaredSchema, ...]:

    definitions: tuple[DatasetDefinition, ...] = registry.source_datasets

    models: dict[str, type[object]] = resolve_source_models(
        source_root,
        model_names=(definition.model_name for definition in definitions),
    )

    return tuple(
        inspect_declared_schema(
            definition,
            model=models[definition.model_name],
        )
        for definition in definitions
    )
