from __future__ import annotations

from mercatura.discovery.comparison_schema import (
    DatasetComparison,
    SchemaFinding,
)
from mercatura.discovery.observed import (
    classify_json_value,
)
from mercatura.discovery.observed_schema import (
    JsonKind,
    ObservedField,
    ObservedSchema,
)
from mercatura.discovery.schema import (
    DeclaredField,
    DeclaredSchema,
    TypeDescriptor,
    TypeKind,
)

JSONL_SERIALIZATION_TYPES: dict[TypeKind, JsonKind] = {
    "string": "string",
    "integer": "integer",
    "float": "number",
    "boolean": "boolean",
    "decimal": "string",
    "date": "string",
    "datetime": "string",
    "null": "null",
    "list": "array",
    "tuple": "array",
    "dictionary": "object",
}


def expected_json_types(
    descriptor: TypeDescriptor,
) -> tuple[JsonKind, ...]:

    physical_type = JSONL_SERIALIZATION_TYPES.get(descriptor.kind)

    if physical_type is not None:
        return (physical_type,)

    if descriptor.kind == "literal":
        if not descriptor.literal_values:
            raise ValueError("literal descriptor contains no values")

        return tuple(sorted({classify_json_value(value) for value in descriptor.literal_values}))

    if descriptor.kind == "union":
        if not descriptor.arguments:
            raise ValueError("union descriptor contains no arguments")

        return tuple(
            sorted(
                {
                    physical_kind
                    for argument in descriptor.arguments
                    for physical_kind in expected_json_types(argument)
                }
            )
        )

    raise ValueError(f"unsupported descriptor kind: {descriptor.kind}")


def _validate_observed_evidence(
    observed: ObservedSchema,
) -> None:

    field_names: set[str] = {field.name for field in observed.fields}

    if len(field_names) != len(observed.fields):
        raise ValueError(f"duplicate observed field names: {observed.qualified_name}")

    for field in observed.fields:
        location: str = f"{observed.qualified_name}.{field.name}"

        counts: dict[str, int] = {entry.kind: entry.count for entry in field.type_counts}

        if len(counts) != len(field.type_counts):
            raise ValueError(f"duplicate observed type counts: {location}")

        if field.present_count <= 0:
            raise ValueError(f"observed field has no occurrences: {location}")

        if field.present_count + field.missing_count != observed.row_count:
            raise ValueError(f"presence counts do not reconcile: {location}")

        if sum(counts.values()) != field.present_count:
            raise ValueError(f"type counts do not reconcile: {location}")

        if counts.get("null", 0) != field.null_count:
            raise ValueError(f"null counts do not reconcile: {location}")


def compare_schemas(
    declared: DeclaredSchema,
    observed: ObservedSchema,
) -> DatasetComparison:

    if (
        declared.dataset_name != observed.dataset_name
        or declared.source_system != observed.source_system
    ):
        raise ValueError(
            "schema dataset identity mismatch: "
            f"{declared.qualified_name} versus "
            f"{observed.qualified_name}"
        )

    declared_fields: dict[str, DeclaredField] = {field.name: field for field in declared.fields}

    if len(declared_fields) != len(declared.fields):
        raise ValueError(f"duplicate declared field names: {declared.qualified_name}")

    _validate_observed_evidence(observed)

    observed_fields: dict[str, ObservedField] = {field.name: field for field in observed.fields}

    findings: list[SchemaFinding] = []

    if observed.row_count == 0:
        findings.append(
            SchemaFinding(
                code="EMPTY_DATASET",
                affected_rows=0,
            )
        )

        return DatasetComparison(
            dataset_name=declared.dataset_name,
            source_system=declared.source_system,
            row_count=observed.row_count,
            declared_field_count=declared.field_count,
            observed_field_count=observed.field_count,
            findings=tuple(findings),
        )

    for name in sorted(declared_fields):
        declared_field: DeclaredField = declared_fields[name]

        expected_types = expected_json_types(descriptor=declared_field.data_type)

        if declared_field.nullable != ("null" in expected_types):
            raise ValueError(f"inconsistent declared nullability: {declared.qualified_name}.{name}")

        observed_field: ObservedField | None = observed_fields.get(name)

        if observed_field is None:
            findings.append(
                SchemaFinding(
                    code="MISSING_DECLARED_FIELD",
                    field_name=name,
                    affected_rows=observed.row_count,
                    expected_types=expected_types,
                )
            )

            continue

        observed_types = tuple(sorted(observed_field.observed_types))

        if observed_field.missing_count > 0:
            findings.append(
                SchemaFinding(
                    code="PARTIALLY_MISSING_FIELD",
                    field_name=name,
                    affected_rows=observed_field.missing_count,
                    expected_types=expected_types,
                    observed_types=observed_types,
                )
            )

        if not declared_field.nullable and observed_field.null_count > 0:
            findings.append(
                SchemaFinding(
                    code="UNEXPECTED_NULL",
                    field_name=name,
                    affected_rows=observed_field.null_count,
                    expected_types=expected_types,
                    observed_types=observed_types,
                )
            )

        incompatible_count: int = sum(
            entry.count
            for entry in observed_field.type_counts
            if entry.kind != "null" and entry.kind not in expected_types
        )

        if incompatible_count > 0:
            findings.append(
                SchemaFinding(
                    code="INCOMPATIBLE_PHYSICAL_TYPE",
                    field_name=name,
                    affected_rows=incompatible_count,
                    expected_types=expected_types,
                    observed_types=observed_types,
                )
            )

        expects_non_null: bool = any(kind != "null" for kind in expected_types)

        if declared_field.nullable and expects_non_null and observed_field.non_null_count == 0:
            findings.append(
                SchemaFinding(
                    code="NO_NON_NULL_EVIDENCE",
                    field_name=name,
                    affected_rows=observed_field.null_count,
                    expected_types=expected_types,
                    observed_types=observed_types,
                )
            )

    unexpected_names: set[str] = set(observed_fields) - set(declared_fields)

    for name in sorted(unexpected_names):
        observed_field = observed_fields[name]

        findings.append(
            SchemaFinding(
                code="UNDECLARED_FIELD",
                field_name=name,
                affected_rows=observed_field.present_count,
                observed_types=tuple(sorted(observed_field.observed_types)),
            )
        )

    return DatasetComparison(
        dataset_name=declared.dataset_name,
        source_system=declared.source_system,
        row_count=observed.row_count,
        declared_field_count=declared.field_count,
        observed_field_count=observed.field_count,
        findings=tuple(findings),
    )


def compare_estate_schemas(
    declared_schemas: tuple[DeclaredSchema, ...],
    observed_schemas: tuple[ObservedSchema, ...],
) -> tuple[DatasetComparison, ...]:

    declared_by_name: dict[str, DeclaredSchema] = {
        schema.qualified_name: schema for schema in declared_schemas
    }

    observed_by_name: dict[str, ObservedSchema] = {
        schema.qualified_name: schema for schema in observed_schemas
    }

    if len(declared_by_name) != len(declared_schemas):
        raise ValueError("duplicate declared dataset identities")

    if len(observed_by_name) != len(observed_schemas):
        raise ValueError("duplicate observed dataset identities")

    missing_observations: list[str] = sorted(set(declared_by_name) - set(observed_by_name))

    undeclared_datasets: list[str] = sorted(set(observed_by_name) - set(declared_by_name))

    if missing_observations or undeclared_datasets:
        messages: list[str] = []

        if missing_observations:
            messages.append("missing observed schemas: " + ", ".join(missing_observations))

        if undeclared_datasets:
            messages.append(
                "observed schemas without declarations: " + ", ".join(undeclared_datasets)
            )

        raise ValueError("; ".join(messages))

    return tuple(
        compare_schemas(
            declared_by_name[name],
            observed_by_name[name],
        )
        for name in sorted(declared_by_name)
    )
