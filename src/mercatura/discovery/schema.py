from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict

"""
===============================================================================================

SCHEMA METADATA MODEL

===============================================================================================

I am leveraging programmatic introspection, to allow the examination of the source system 
models without knowing its fields in advance. This is key to my source discovery engine, that
will leverage abstract syntax trees (ASTs) to discovery the source data schema. 

This difficulty in schema discovery is not finding the field names, it is the interpretation
of the fields types correctly. Considering:

      str
      Decimal
      str | None
      Literal["CONFIRMED", "CANCELLED"]
      tuple[str, ...]
      list[int]
      dict[str, Decimal]

These all represent different structures, and these can be decomposed into annotation, 
origin, and arguments, for example:

    dict[str, Decimal] is an annotation, with dict origin, and str, Decimal arguments.

-----------------------------------------------------------------------------------------------

There is also recusrive representation of type, considering: list[dict[str, Decimal | None]]

This can be represented as a tree:


              list
                |
              dict
       _________|____________
        |                   |
      string              union
                    ________|_________
                    |                |
                  decimal           null 

This is useful for automated data contract generation. A structured tree allows for deeper 
programmatic reasoning about nested types, which I can then autonomously translate into ODCS
definitions, and other representations.
===============================================================================================
"""

TypeKind = Literal[
    "string",
    "integer",
    "float",
    "boolean",
    "decimal",
    "date",
    "datetime",
    "null",
    "literal",
    "union",
    "list",
    "tuple",
    "dictionary",
]


LiteralValue = str | int | bool | None


DefaultKind = Literal[
    "none",
    "value",
    "factory",
]


class TypeDescriptor(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    kind: TypeKind
    arguments: tuple[TypeDescriptor, ...] = ()
    literal_values: tuple[LiteralValue, ...] = ()
    variadic: bool = False

    @property
    def nullable(self) -> bool:
        if self.kind == "null":
            return True

        if self.kind == "union":
            return any(argument.nullable for argument in self.arguments)

        if self.kind == "literal":
            return None in self.literal_values

        return False


class DeclaredField(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    name: str
    data_type: TypeDescriptor
    nullable: bool
    default_kind: DefaultKind


class DeclaredSchema(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    dataset_name: str
    source_system: str
    model_name: str
    model_module: str
    fields: tuple[DeclaredField, ...]

    @property
    def qualified_name(self) -> str:
        return f"{self.source_system}.{self.dataset_name}"

    @property
    def field_count(self) -> int:
        return len(self.fields)

    @property
    def nullable_field_count(self) -> int:
        return sum(field.nullable for field in self.fields)

    def get_field(self, name: str) -> DeclaredField:
        for field in self.fields:
            if field.name == name:
                return field

        raise KeyError(f"unknown field: {self.qualified_name}.{name}")
