"""Contract tests derived from the initial discovery mutation campaign."""

from datetime import date
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from pydantic import BaseModel

from mercatura.discovery.comparison import compare_estate_schemas, compare_schemas
from mercatura.discovery.comparison_schema import SchemaFinding
from mercatura.discovery.fingerprint import canonical_json_bytes, fingerprint_model, sha256_file
from mercatura.discovery.observed_schema import ObservedField, ObservedSchema, ObservedTypeCount
from mercatura.discovery.schema import DeclaredField, DeclaredSchema, TypeDescriptor, TypeKind


class _Metadata(BaseModel):
    z: str
    date: date
    amount: Decimal
    details: dict[str, int]


class _FloatMetadata(BaseModel):
    value: float


def _declared(name: str, *fields: DeclaredField) -> DeclaredSchema:
    return DeclaredSchema(
        dataset_name=name,
        source_system="example",
        model_name="ExampleRecord",
        model_module="example",
        fields=fields,
    )


def _observed(name: str, row_count: int, *fields: ObservedField) -> ObservedSchema:
    return ObservedSchema(
        dataset_name=name,
        source_system="example",
        file_name=f"{name}.jsonl",
        row_count=row_count,
        fields=fields,
    )


def _field(name: str, kind: TypeKind = "string", *, nullable: bool = False) -> DeclaredField:
    descriptor = TypeDescriptor(kind=kind)
    if nullable and kind != "null":
        descriptor = TypeDescriptor(
            kind="union", arguments=(descriptor, TypeDescriptor(kind="null"))
        )
    return DeclaredField(
        name=name,
        data_type=descriptor,
        nullable=nullable or kind == "null",
        default_kind="none",
    )


class TestFingerprintContracts(TestCase):
    def test_metadata_identity_matches_exact_canonical_utf8_bytes(self) -> None:
        model = _Metadata(
            z="café",
            date=date(2026, 12, 17),
            amount=Decimal("12.30"),
            details={"z": 2, "a": 1},
        )
        # Independent golden bytes: JSON-mode conversion, sorted keys at
        # both levels, no formatting whitespace, UTF-8 rather than escapes.
        expected = (
            '{"amount":"12.30","date":"2026-12-17","details":{"a":1,"z":2},"z":"café"}'
        ).encode()

        self.assertEqual(canonical_json_bytes(model), expected)
        self.assertEqual(fingerprint_model(model), sha256(expected).hexdigest())

    def test_nonfinite_metadata_is_not_canonical_json(self) -> None:
        for value in (float("nan"), float("inf"), float("-inf")):
            with self.subTest(value=value):
                model = _FloatMetadata(value=value)
                with self.assertRaises(ValueError):
                    canonical_json_bytes(model)

    def test_file_digest_matches_independent_raw_binary_reference(self) -> None:
        # Include mixed newlines and non-UTF-8 data: raw bytes, not text.
        content = b'{"value":1}\r\n{"value":2}\n\x00\xff'
        with TemporaryDirectory() as directory:
            path = Path(directory) / "records.bin"
            path.write_bytes(content)
            self.assertEqual(sha256_file(path), sha256(content).hexdigest())


class TestSchemaComparisonContracts(TestCase):
    def test_empty_dataset_finding_has_zero_affected_rows(self) -> None:
        comparison = compare_schemas(
            _declared("empty", _field("value")),
            _observed("empty", 0),
        )

        self.assertEqual(comparison.row_count, 0)
        self.assertEqual(comparison.status, "INCONCLUSIVE")
        self.assertEqual(
            comparison.findings,
            (SchemaFinding(code="EMPTY_DATASET", affected_rows=0),),
        )

    def test_comparison_retains_all_findings_and_their_type_evidence(self) -> None:
        # The first declared field is entirely absent. Comparison must
        # continue to later fields and retain all relevant evidence.
        declared = _declared(
            "records",
            _field("a_absent"),
            _field("b_partial", nullable=True),
            _field("c_required"),
            _field("d_all_null", nullable=True),
            _field("e_null_only", "null"),
        )
        observed = _observed(
            "records",
            3,
            ObservedField(
                name="b_partial",
                present_count=2,
                missing_count=1,
                null_count=0,
                type_counts=(ObservedTypeCount(kind="string", count=2),),
            ),
            ObservedField(
                name="c_required",
                present_count=3,
                missing_count=0,
                null_count=1,
                type_counts=(
                    ObservedTypeCount(kind="string", count=2),
                    ObservedTypeCount(kind="null", count=1),
                ),
            ),
            *(
                ObservedField(
                    name=name,
                    present_count=3,
                    missing_count=0,
                    null_count=3,
                    type_counts=(ObservedTypeCount(kind="null", count=3),),
                )
                for name in ("d_all_null", "e_null_only")
            ),
        )

        comparison = compare_schemas(declared, observed)

        self.assertEqual(comparison.status, "INCOMPATIBLE")
        self.assertEqual(comparison.error_count, 3)
        self.assertEqual(comparison.informational_count, 1)
        self.assertEqual(
            comparison.findings,
            (
                SchemaFinding(
                    code="MISSING_DECLARED_FIELD",
                    field_name="a_absent",
                    affected_rows=3,
                    expected_types=("string",),
                ),
                SchemaFinding(
                    code="PARTIALLY_MISSING_FIELD",
                    field_name="b_partial",
                    affected_rows=1,
                    expected_types=("null", "string"),
                    observed_types=("string",),
                ),
                SchemaFinding(
                    code="UNEXPECTED_NULL",
                    field_name="c_required",
                    affected_rows=1,
                    expected_types=("string",),
                    observed_types=("null", "string"),
                ),
                SchemaFinding(
                    code="NO_NON_NULL_EVIDENCE",
                    field_name="d_all_null",
                    affected_rows=3,
                    expected_types=("null", "string"),
                    observed_types=("null",),
                ),
            ),
        )

    def test_null_only_declared_field_has_sufficient_evidence(self) -> None:
        comparison = compare_schemas(
            _declared("records", _field("value", "null")),
            _observed(
                "records",
                1,
                ObservedField(
                    name="value",
                    present_count=1,
                    missing_count=0,
                    null_count=1,
                    type_counts=(ObservedTypeCount(kind="null", count=1),),
                ),
            ),
        )

        self.assertEqual(comparison.status, "COMPATIBLE")
        self.assertEqual(comparison.findings, ())

    def test_invalid_evidence_diagnostic_identifies_dataset_and_field(self) -> None:
        declared = _declared("records", _field("amount"))
        observed = _observed(
            "records",
            1,
            ObservedField(
                name="amount",
                present_count=1,
                missing_count=0,
                null_count=0,
                type_counts=(ObservedTypeCount(kind="string", count=2),),
            ),
        )

        with self.assertRaises(ValueError) as error:
            compare_schemas(declared, observed)
        self.assertIn("type counts do not reconcile", str(error.exception))
        self.assertIn("example.records.amount", str(error.exception))

    def test_estate_mismatch_reports_both_sorted_identity_lists(self) -> None:
        declared = (_declared("zeta"), _declared("alpha"), _declared("shared"))
        observed = (
            _observed("omega", 0),
            _observed("shared", 0),
            _observed("beta", 0),
        )

        # The two groups are an operator-facing diagnostic: both must be
        # complete, separated unambiguously and sorted for repeatability.
        with self.assertRaises(ValueError) as error:
            compare_estate_schemas(declared, observed)
        self.assertEqual(
            str(error.exception),
            "missing observed schemas: example.alpha, example.zeta; "
            "observed schemas without declarations: example.beta, example.omega",
        )
