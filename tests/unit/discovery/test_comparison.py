from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Literal

import pytest

from mercatura.discovery.comparison import (
    compare_estate_schemas,
    compare_schemas,
    expected_json_types,
)
from mercatura.discovery.comparison_schema import (
    DatasetComparison,
)
from mercatura.discovery.declared import (
    describe_type,
    inspect_declared_schema,
)
from mercatura.discovery.model import DatasetDefinition
from mercatura.discovery.observed import inspect_jsonl
from mercatura.discovery.observed_schema import ObservedSchema
from mercatura.discovery.schema import DeclaredSchema, TypeDescriptor


@dataclass(frozen=True)
class ExampleTransaction:
    transaction_id: str
    amount: Decimal
    reference: str | None
    status: Literal["OPEN", "CLOSED"]
    tags: tuple[str, ...] = ()


def _definition() -> DatasetDefinition:
    return DatasetDefinition(
        dataset_name="transactions",
        source_system="example",
        model_name="ExampleTransaction",
        grain="One example transaction",
        visibility="source",
    )


def _row() -> dict[str, object]:
    return {
        "transaction_id": "TXN-001",
        "amount": "19.99",
        "reference": "REF-001",
        "status": "OPEN",
        "tags": ["example"],
    }


def _schemas(
    tmp_path: Path,
    rows: list[dict[str, object]],
) -> tuple[DeclaredSchema, ObservedSchema]:
    definition = _definition()

    path = tmp_path / "transactions.jsonl"

    path.write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows),
        encoding="utf-8",
    )

    declared = inspect_declared_schema(
        definition,
        ExampleTransaction,
    )

    observed = inspect_jsonl(
        definition,
        path,
    )

    return declared, observed


def _compare(
    tmp_path: Path,
    rows: list[dict[str, object]],
) -> DatasetComparison:
    declared, observed = _schemas(
        tmp_path,
        rows,
    )

    return compare_schemas(
        declared,
        observed,
    )


@pytest.mark.parametrize(
    ("annotation", "expected"),
    [
        (str, ("string",)),
        (int, ("integer",)),
        (float, ("number",)),
        (bool, ("boolean",)),
        (Decimal, ("string",)),
        (date, ("string",)),
        (datetime, ("string",)),
        (type(None), ("null",)),
        (list[int], ("array",)),
        (tuple[str, ...], ("array",)),
        (dict[str, Decimal], ("object",)),
    ],
)
def test_serialization_type_mapping(
    annotation: object,
    expected: tuple[str, ...],
) -> None:
    descriptor = describe_type(annotation)

    assert expected_json_types(descriptor) == expected


def test_nullable_type_mapping() -> None:
    descriptor = describe_type(Decimal | None)

    assert expected_json_types(descriptor) == (
        "null",
        "string",
    )


def test_union_type_mapping() -> None:
    descriptor = describe_type(Decimal | int | None)

    assert expected_json_types(descriptor) == (
        "integer",
        "null",
        "string",
    )


def test_union_physical_types_are_deduplicated() -> None:
    descriptor = describe_type(Decimal | date | str)

    assert expected_json_types(descriptor) == ("string",)


def test_literal_type_mapping() -> None:
    descriptor = describe_type(Literal["OPEN", "CLOSED"])

    assert expected_json_types(descriptor) == ("string",)


def test_nullable_literal_mapping() -> None:
    descriptor = describe_type(Literal["UNKNOWN", None])

    assert expected_json_types(descriptor) == (
        "null",
        "string",
    )


def test_compatible_schema(
    tmp_path: Path,
) -> None:
    comparison = _compare(
        tmp_path,
        [_row()],
    )

    assert comparison.status == "COMPATIBLE"
    assert comparison.findings == ()
    assert comparison.error_count == 0

    assert comparison.declared_field_count == 5
    assert comparison.observed_field_count == 5


def test_missing_declared_field(
    tmp_path: Path,
) -> None:
    row = _row()
    row.pop("amount")

    comparison = _compare(
        tmp_path,
        [row],
    )

    assert comparison.status == "INCOMPATIBLE"
    assert comparison.error_count == 1

    finding = comparison.findings[0]

    assert finding.code == "MISSING_DECLARED_FIELD"
    assert finding.field_name == "amount"
    assert finding.affected_rows == 1
    assert finding.expected_types == ("string",)


def test_partially_missing_nullable_field(
    tmp_path: Path,
) -> None:
    first = _row()
    second = _row()

    second.pop("reference")

    comparison = _compare(
        tmp_path,
        [first, second],
    )

    assert comparison.status == "INCOMPATIBLE"

    finding = comparison.findings[0]

    assert finding.code == "PARTIALLY_MISSING_FIELD"
    assert finding.field_name == "reference"
    assert finding.affected_rows == 1


def test_field_default_does_not_permit_omission(
    tmp_path: Path,
) -> None:
    row = _row()
    row.pop("tags")

    comparison = _compare(
        tmp_path,
        [row],
    )

    assert comparison.status == "INCOMPATIBLE"

    assert comparison.findings[0].code == "MISSING_DECLARED_FIELD"

    assert comparison.findings[0].field_name == "tags"


def test_unexpected_field(
    tmp_path: Path,
) -> None:
    row = _row()
    row["new_field"] = True

    comparison = _compare(
        tmp_path,
        [row],
    )

    assert comparison.status == "INCOMPATIBLE"

    finding = comparison.findings[0]

    assert finding.code == "UNDECLARED_FIELD"
    assert finding.field_name == "new_field"
    assert finding.observed_types == ("boolean",)


def test_equal_field_counts_do_not_prove_coverage(
    tmp_path: Path,
) -> None:
    row = _row()

    row["replacement_id"] = row.pop("transaction_id")

    comparison = _compare(
        tmp_path,
        [row],
    )

    assert comparison.declared_field_count == comparison.observed_field_count

    assert comparison.status == "INCOMPATIBLE"

    assert {finding.code for finding in comparison.findings} == {
        "MISSING_DECLARED_FIELD",
        "UNDECLARED_FIELD",
    }


def test_unexpected_null(
    tmp_path: Path,
) -> None:
    row = _row()
    row["amount"] = None

    comparison = _compare(
        tmp_path,
        [row],
    )

    assert comparison.status == "INCOMPATIBLE"
    assert comparison.error_count == 1

    finding = comparison.findings[0]

    assert finding.code == "UNEXPECTED_NULL"
    assert finding.field_name == "amount"
    assert finding.affected_rows == 1


def test_permitted_null_with_non_null_evidence(
    tmp_path: Path,
) -> None:
    first = _row()
    second = _row()

    second["reference"] = None

    comparison = _compare(
        tmp_path,
        [first, second],
    )

    assert comparison.status == "COMPATIBLE"
    assert comparison.findings == ()


def test_all_null_nullable_field(
    tmp_path: Path,
) -> None:
    row = _row()
    row["reference"] = None

    comparison = _compare(
        tmp_path,
        [row],
    )

    assert comparison.status == "INCONCLUSIVE"
    assert comparison.error_count == 0
    assert comparison.informational_count == 1

    finding = comparison.findings[0]

    assert finding.code == "NO_NON_NULL_EVIDENCE"
    assert finding.field_name == "reference"
    assert finding.level == "INFO"


def test_incompatible_physical_type(
    tmp_path: Path,
) -> None:
    row = _row()
    row["amount"] = 19.99

    comparison = _compare(
        tmp_path,
        [row],
    )

    assert comparison.status == "INCOMPATIBLE"

    finding = comparison.findings[0]

    assert finding.code == "INCOMPATIBLE_PHYSICAL_TYPE"

    assert finding.field_name == "amount"
    assert finding.expected_types == ("string",)
    assert finding.observed_types == ("number",)


def test_mixed_type_violation_count(
    tmp_path: Path,
) -> None:
    first = _row()
    second = _row()
    third = _row()

    second["amount"] = 19.99
    third["amount"] = 20

    comparison = _compare(
        tmp_path,
        [first, second, third],
    )

    finding = comparison.findings[0]

    assert finding.code == "INCOMPATIBLE_PHYSICAL_TYPE"

    assert finding.affected_rows == 2

    assert finding.observed_types == (
        "integer",
        "number",
        "string",
    )


def test_error_takes_precedence_over_insufficient_evidence(
    tmp_path: Path,
) -> None:
    row = _row()

    row["amount"] = 19.99
    row["reference"] = None

    comparison = _compare(
        tmp_path,
        [row],
    )

    assert comparison.status == "INCOMPATIBLE"
    assert comparison.error_count == 1
    assert comparison.informational_count == 1


def test_empty_dataset(
    tmp_path: Path,
) -> None:
    comparison = _compare(
        tmp_path,
        [],
    )

    assert comparison.status == "INCONCLUSIVE"
    assert comparison.row_count == 0
    assert comparison.error_count == 0

    assert comparison.findings[0].code == ("EMPTY_DATASET")


def test_logical_value_validation_is_outside_scope(
    tmp_path: Path,
) -> None:
    row = _row()

    row["amount"] = "not-a-decimal"
    row["status"] = "UNSUPPORTED_STATUS"

    comparison = _compare(
        tmp_path,
        [row],
    )

    assert comparison.status == "COMPATIBLE"


def test_nested_value_validation_is_outside_scope(
    tmp_path: Path,
) -> None:
    row = _row()
    row["tags"] = [1, 2, 3]

    comparison = _compare(
        tmp_path,
        [row],
    )

    assert comparison.status == "COMPATIBLE"


def test_dataset_identity_mismatch(
    tmp_path: Path,
) -> None:
    declared, observed = _schemas(
        tmp_path,
        [_row()],
    )

    observed = observed.model_copy(update={"dataset_name": "other_dataset"})

    with pytest.raises(
        ValueError,
        match="schema dataset identity mismatch",
    ):
        compare_schemas(
            declared,
            observed,
        )


def test_inconsistent_observation_metadata(
    tmp_path: Path,
) -> None:
    declared, observed = _schemas(
        tmp_path,
        [_row()],
    )

    observed = observed.model_copy(update={"row_count": 100})

    with pytest.raises(
        ValueError,
        match="presence counts do not reconcile",
    ):
        compare_schemas(
            declared,
            observed,
        )


def test_estate_matches_datasets_by_identity(
    tmp_path: Path,
) -> None:
    declared, observed = _schemas(
        tmp_path,
        [_row()],
    )

    second_declared = declared.model_copy(update={"dataset_name": "second"})

    second_observed = observed.model_copy(
        update={
            "dataset_name": "second",
            "file_name": "second.jsonl",
        }
    )

    comparisons = compare_estate_schemas(
        (declared, second_declared),
        (second_observed, observed),
    )

    assert tuple(result.dataset_name for result in comparisons) == (
        "second",
        "transactions",
    )

    assert all(result.status == "COMPATIBLE" for result in comparisons)


def test_estate_missing_observation(
    tmp_path: Path,
) -> None:
    declared, _ = _schemas(
        tmp_path,
        [_row()],
    )

    with pytest.raises(
        ValueError,
        match="missing observed schemas",
    ):
        compare_estate_schemas(
            (declared,),
            (),
        )


def test_estate_undeclared_dataset(
    tmp_path: Path,
) -> None:
    _, observed = _schemas(
        tmp_path,
        [_row()],
    )

    with pytest.raises(
        ValueError,
        match="observed schemas without declarations",
    ):
        compare_estate_schemas(
            (),
            (observed,),
        )


def test_estate_duplicate_dataset_identity(
    tmp_path: Path,
) -> None:
    declared, observed = _schemas(
        tmp_path,
        [_row()],
    )

    with pytest.raises(
        ValueError,
        match="duplicate declared dataset identities",
    ):
        compare_estate_schemas(
            (declared, declared),
            (observed,),
        )


def test_comparison_serialization_round_trip(
    tmp_path: Path,
) -> None:
    row = _row()
    row["amount"] = 19.99

    original = _compare(
        tmp_path,
        [row],
    )

    restored = DatasetComparison.model_validate_json(original.model_dump_json())

    assert restored == original
    assert restored.status == "INCOMPATIBLE"


@pytest.mark.parametrize(
    ("kind", "expected_error"),
    [
        ("literal", "literal descriptor contains no values"),
        ("union", "union descriptor contains no arguments"),
    ],
)
def test_empty_type_descriptors_are_rejected(
    kind: Literal["literal", "union"],
    expected_error: str,
) -> None:
    descriptor = TypeDescriptor(kind=kind)

    with pytest.raises(ValueError, match=expected_error):
        expected_json_types(descriptor)


@pytest.mark.parametrize(
    ("fault", "expected_error"),
    [
        ("duplicate_fields", "duplicate observed field names"),
        ("duplicate_types", "duplicate observed type counts"),
        ("no_occurrences", "observed field has no occurrences"),
        ("type_counts", "type counts do not reconcile"),
        ("null_counts", "null counts do not reconcile"),
    ],
)
def test_malformed_observed_evidence_is_rejected(
    tmp_path: Path,
    fault: str,
    expected_error: str,
) -> None:
    declared, observed = _schemas(tmp_path, [_row()])
    data = observed.model_dump()

    if fault == "duplicate_fields":
        data["fields"] = (*data["fields"], data["fields"][0])
    else:
        field = next(item for item in data["fields"] if item["name"] == "reference")

        if fault == "duplicate_types":
            field["type_counts"] = (
                field["type_counts"][0],
                field["type_counts"][0],
            )
        elif fault == "no_occurrences":
            field["present_count"] = 0
            field["missing_count"] = 1
            field["type_counts"] = ()
        elif fault == "type_counts":
            field["type_counts"][0]["count"] = 2
        else:
            field["null_count"] = 1

    invalid_observed = ObservedSchema.model_validate(data)

    with pytest.raises(ValueError, match=expected_error):
        compare_schemas(declared, invalid_observed)


@pytest.mark.parametrize(
    ("fault", "expected_error"),
    [
        ("duplicate_fields", "duplicate declared field names"),
        ("nullability", "inconsistent declared nullability"),
    ],
)
def test_malformed_declared_evidence_is_rejected(
    tmp_path: Path,
    fault: str,
    expected_error: str,
) -> None:
    declared, observed = _schemas(tmp_path, [_row()])
    data = declared.model_dump()

    if fault == "duplicate_fields":
        data["fields"] = (*data["fields"], data["fields"][0])
    else:
        field = next(item for item in data["fields"] if item["name"] == "amount")
        field["nullable"] = True

    invalid_declared = DeclaredSchema.model_validate(data)

    with pytest.raises(ValueError, match=expected_error):
        compare_schemas(invalid_declared, observed)


def test_estate_rejects_duplicate_observation_identities(
    tmp_path: Path,
) -> None:
    declared, observed = _schemas(tmp_path, [_row()])

    with pytest.raises(ValueError, match="duplicate observed dataset identities"):
        compare_estate_schemas(
            (declared,),
            (observed, observed),
        )
