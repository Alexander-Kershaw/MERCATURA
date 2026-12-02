from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

"""
=================================================================================================

OBSERVED METADATA SCHEMA MODEL

=================================================================================================

In this model, instead of discovering data fields, types, and value constraints and such 
from the operational source system dataclasses, I am discovering them directly from the 
extrated source data artifacts (JSONL files).

This implementation slice is built up of a number of class constructions:

- ObserverTypeCount serves as an object containing the counts of the JSON types present
  in a source JSON file (JSON types listed under JsonKind). This is just recording the
  counts of distinct JSON types in the file.

- ObservedField, is another class that records the actual data fields observed in the JSON
  files, recording the name, count of the field, the missingness count, the null count, and
  wraps in the type count using ObserverTypeCount.

  It also has a number of properties that act as core functionalities of the class, such 
  as count functions, collecting tuples of observed types, and a hetrogenous data boolean.

- ObservedSchema records the schema observed in the JSON files, collecting the source
  system, dataset name, file names, row counts, and the fields existing in the datasets.
  This also has a number of properties for extracting the qualified name of the dataset,
  and uses the ObservedField class for constructing a tuple detailing the fields in a
  source file.

-------------------------------------------------------------------------------------------------

In this case, the fundamental observations are not single data types, but instead a 
distribution of a number of different types, which also allows for a richer discovery
observation. For instance, an observerd field may contain:

      {
        "name": "order_total",
        "present_count": 1000,
        "missing_count": 0,
        "null_count": 0,
        "type_counts": [
          {
            "kind": "string",
            "count": 998
          },
          {
            "kind": "number",
            "count": 2
          }
        ]
      }

Which is richer evidence that just reporting the name of a field and its type.

-------------------------------------------------------------------------------------------------

EXTENSION NOTES:

To avoid having to rescan entire sources every time source discovery / source
onboarding is used, identities to source discover metadata is being used to avoid complete
rescans by use of unique content identities of inspected files.

Inside ObserverdSchema, the following attributes have been added:

- file_sha256: A cryptographic content hash of the file, providing identity
- file_size_bytes: The size of a file (also for testing content matches)

=================================================================================================
"""

# JSON data type representations
JsonKind = Literal[
    "string",
    "integer",
    "number",
    "boolean",
    "null",
    "array",
    "object",
]


class ObservedTypeCount(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    kind: JsonKind
    count: int = Field(gt=0)


class ObservedField(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str
    present_count: int = Field(ge=0)
    missing_count: int = Field(ge=0)
    null_count: int = Field(ge=0)
    type_counts: tuple[ObservedTypeCount, ...]

    @property
    def non_null_count(self) -> int:
        return self.present_count - self.null_count

    @property
    def observed_types(self) -> tuple[JsonKind, ...]:
        return tuple(item.kind for item in self.type_counts)

    @property
    def non_null_types(self) -> tuple[JsonKind, ...]:
        return tuple(item.kind for item in self.type_counts if item.kind != "null")

    @property
    def heterogeneous(self) -> bool:
        return len(self.non_null_types) > 1


class ObservedSchema(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    dataset_name: str
    source_system: str
    file_name: str
    file_sha256: str | None = Field(
        default=None,
        pattern=r"^[0-9a-f]{64}$",
    )
    file_size_bytes: int | None = Field(
        default=None,
        ge=0,
    )
    row_count: int = Field(ge=0)
    fields: tuple[ObservedField, ...]

    @property
    def qualified_name(self) -> str:
        return f"{self.source_system}.{self.dataset_name}"

    @property
    def field_count(self) -> int:
        return len(self.fields)

    @property
    def heterogeneous_field_count(self) -> int:
        return sum(field.heterogeneous for field in self.fields)

    @property
    def missing_field_count(self) -> int:
        return sum(field.missing_count > 0 for field in self.fields)

    def get_field(self, name: str) -> ObservedField:
        for field in self.fields:
            if field.name == name:
                return field

        raise KeyError("unknown observed field: {self.qualified_name}.{name}")
