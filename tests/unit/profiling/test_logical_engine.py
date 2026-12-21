import json
import random
import unittest
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal
from unittest.mock import patch

from mercatura.discovery.catalogue_schema import (
    CatalogueDataset,
    CataloguePayload,
    DiscoveryCatalogue,
)
from mercatura.discovery.comparison import compare_schemas
from mercatura.discovery.declared import inspect_declared_schema
from mercatura.discovery.fingerprint import fingerprint_model
from mercatura.discovery.model import DatasetDefinition
from mercatura.discovery.observed import ObservedSchemaError, inspect_jsonl
from mercatura.discovery.schema import TypeDescriptor
from mercatura.profiling.logical import (
    LogicalScanResourceLimitError,
    _resolve,
    _scan_logical_fields,
    profile_logical_dataset,
)
from mercatura.profiling.logical_schema import (
    DateLogicalEvidence,
    DecimalLogicalEvidence,
    DecimalShape,
    LiteralLogicalEvidence,
    LogicalFieldProfile,
    LogicalPolicy,
    LogicalProfile,
    TimestampLogicalEvidence,
)
from mercatura.profiling.model import DatasetProfile, FieldPresenceProfile, ProfilingPolicy


@dataclass(frozen=True)
class LogicalRecord:
    amount: Decimal | None
    day: date
    created: datetime | None
    status: Literal["OPEN", "CLOSED", None]
    flag: Literal[True, 1, False, 0]
    ignored: int
    ambiguous: Decimal | str
    nested: list[Decimal]
    never_present: Decimal
    null_only: None
    literal_null_only: Literal[None]


def _catalogue(
    estate: Path,
    records: tuple[dict[str, object], ...],
) -> tuple[DiscoveryCatalogue, Path]:
    source_path = estate / "data" / "records.jsonl"
    source_path.parent.mkdir(parents=True, exist_ok=True)
    source_path.write_text(
        "".join(json.dumps(record, ensure_ascii=False) + "\n" for record in records),
        encoding="utf-8",
    )
    definition = DatasetDefinition(
        dataset_name="records",
        source_system="example",
        model_name="LogicalRecord",
        grain="One logical record",
        visibility="source",
    )
    declared = inspect_declared_schema(definition, LogicalRecord)
    observed = inspect_jsonl(definition, source_path)
    dataset = CatalogueDataset(
        definition=definition,
        manifest_row_count=len(records),
        declared=declared,
        observed=observed,
        comparison=compare_schemas(declared, observed),
    )
    payload = CataloguePayload(
        simulation_id=estate.name,
        generator_version="test",
        registry_sha256="a" * 64,
        manifest_sha256="b" * 64,
        datasets=(dataset,),
    )
    return (
        DiscoveryCatalogue(
            catalogue_id=fingerprint_model(payload),
            created_at=datetime.now(UTC),
            payload=payload,
        ),
        source_path,
    )


def _catalogue_presence(catalogue: DiscoveryCatalogue) -> DatasetProfile:
    dataset = catalogue.payload.datasets[0]
    observed = {field.name: field for field in dataset.observed.fields}
    names = sorted(set(observed) | {field.name for field in dataset.declared.fields})
    row_count = dataset.observed.row_count
    fields = []
    for name in names:
        observation = observed.get(name)
        present = observation.present_count if observation is not None else 0
        nulls = observation.null_count if observation is not None else 0
        fields.append(
            FieldPresenceProfile(
                name=name,
                row_count=row_count,
                present_count=present,
                missing_count=row_count - present,
                null_count=nulls,
            )
        )
    digest = dataset.observed.file_sha256
    assert digest is not None
    return DatasetProfile(
        catalogue_id=catalogue.catalogue_id,
        simulation_id=catalogue.payload.simulation_id,
        dataset_name=dataset.definition.dataset_name,
        source_system=dataset.definition.source_system,
        source_sha256=digest,
        engine_version="test-presence",
        policy=ProfilingPolicy(),
        row_count=row_count,
        fields=tuple(fields),
    )


_RECORDS: tuple[dict[str, object], ...] = (
    {
        "amount": "12.345",
        "day": "2024-02-29",
        "created": "2026-01-01T12:30:00.10Z",
        "status": "OPEN",
        "flag": True,
        "ignored": 1,
        "ambiguous": "12.30",
        "nested": ["12.30"],
        "null_only": None,
        "literal_null_only": None,
        "unexpected/a~b": 1,
    },
    {
        "amount": "1e-7",
        "day": "2026-02-29",
        "created": "2026-01-01T12:30:00",
        "status": "open",
        "flag": 1,
    },
    {
        "amount": None,
        "day": "2026-2-1",
        "created": "2026-01-01T12:30:00.1234567Z",
        "status": None,
        "flag": 1.0,
    },
    {
        "day": None,
        "created": "2026-02-30T00:00:00Z",
        "status": 42,
        "flag": "1",
    },
    {
        "amount": 12.3,
        "day": {},
        "created": None,
        "flag": False,
    },
)


def _assert_profile(profile: LogicalProfile) -> None:
    assert profile.row_count == 5
    assert profile.field_count == 12
    assert [field.name for field in profile.fields] == sorted(
        field.name for field in profile.fields
    )
    amount = profile.get_field("amount").evidence
    assert isinstance(amount, DecimalLogicalEvidence)
    assert amount.counts.non_null_count == 3
    assert amount.counts.valid_count == 2
    assert amount.counts.physical_mismatch_count == 1
    assert amount.shape == DecimalShape(max_integer_digits=2, max_scale=7)
    assert profile.presence.get_field("amount").missing_count == 1
    assert profile.presence.get_field("amount").null_count == 1

    day = profile.get_field("day").evidence
    assert isinstance(day, DateLogicalEvidence)
    assert day.counts.valid_count == 1
    assert day.counts.invalid_syntax_count == 1
    assert day.counts.invalid_value_count == 1
    assert day.counts.physical_mismatch_count == 1

    created = profile.get_field("created").evidence
    assert isinstance(created, TimestampLogicalEvidence)
    assert created.counts.valid_count == 2
    assert created.counts.invalid_value_count == 1
    assert created.counts.unsupported_precision_count == 1
    assert created.naive_count == 1
    assert created.offset_aware_count == 1
    assert created.max_fractional_digits == 2

    status = profile.get_field("status").evidence
    assert isinstance(status, LiteralLogicalEvidence)
    assert status.allowed_values == ("OPEN", "CLOSED")
    assert status.counts.valid_count == 1
    assert status.counts.invalid_value_count == 1
    assert status.counts.physical_mismatch_count == 1

    flag = profile.get_field("flag").evidence
    assert isinstance(flag, LiteralLogicalEvidence)
    assert flag.counts.valid_count == 3
    assert flag.counts.physical_mismatch_count == 2
    assert [(type(value), value) for value in flag.allowed_values] == [
        (bool, True),
        (int, 1),
        (bool, False),
        (int, 0),
    ]

    absent = profile.get_field("never_present").evidence
    assert isinstance(absent, DecimalLogicalEvidence)
    assert absent.shape is None
    assert absent.counts.non_null_count == 0
    assert profile.get_field("ambiguous").skip_reason == "UNSUPPORTED_DECLARATION"
    for name in ("ignored", "nested", "null_only", "literal_null_only"):
        assert profile.get_field(name).skip_reason == "NOT_APPLICABLE"
    assert profile.get_field("unexpected/a~b").skip_reason == "UNDECLARED"


class TestLogicalResolver(unittest.TestCase):
    def test_nested_nullable_union_resolves_single_domain(self) -> None:
        declared = TypeDescriptor(
            kind="union",
            arguments=(
                TypeDescriptor(kind="null"),
                TypeDescriptor(
                    kind="union",
                    arguments=(
                        TypeDescriptor(kind="literal", literal_values=(None,)),
                        TypeDescriptor(kind="decimal"),
                    ),
                ),
            ),
        )
        result = _resolve(declared)
        assert not isinstance(result, str)
        result.observe("0.001")
        evidence = result.finish()
        assert isinstance(evidence, DecimalLogicalEvidence)
        self.assertEqual(evidence.shape, DecimalShape(max_integer_digits=0, max_scale=3))

    def test_non_applicable_and_unsupported_descriptors(self) -> None:
        for kind in (
            "integer",
            "boolean",
            "string",
            "float",
            "null",
            "list",
            "tuple",
            "dictionary",
        ):
            with self.subTest(kind=kind):
                self.assertEqual(
                    _resolve(TypeDescriptor.model_validate({"kind": kind})), "NOT_APPLICABLE"
                )
        for descriptor in (
            TypeDescriptor(kind="literal"),
            TypeDescriptor(kind="union"),
            TypeDescriptor(
                kind="union",
                arguments=(TypeDescriptor(kind="decimal"), TypeDescriptor(kind="date")),
            ),
        ):
            with self.subTest(descriptor=descriptor):
                self.assertEqual(_resolve(descriptor), "UNSUPPORTED_DECLARATION")


class TestLogicalScan(unittest.TestCase):
    def setUp(self) -> None:
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.estate = Path(temporary.name) / "sim_logical"
        self.catalogue, self.path = _catalogue(self.estate, _RECORDS)
        self.dataset = self.catalogue.payload.datasets[0]
        self.presence = _catalogue_presence(self.catalogue)

    def _scan(self) -> tuple[LogicalFieldProfile, ...]:
        return _scan_logical_fields(self.dataset, self.path, self.presence)

    def test_scan_measures_all_domains_and_explicit_skips(self) -> None:
        profile = LogicalProfile(
            policy=LogicalPolicy(),
            presence=self.presence,
            fields=self._scan(),
        )
        _assert_profile(profile)
        restored = LogicalProfile.model_validate_json(profile.model_dump_json())
        _assert_profile(restored)

    def test_row_permutation_preserves_evidence_not_snapshot_identity(self) -> None:
        baseline = self._scan()
        generator = random.Random(61722)
        records = list(_RECORDS)
        changed = False
        for _ in range(20):
            generator.shuffle(records)
            catalogue, path = _catalogue(self.estate, tuple(records))
            presence = _catalogue_presence(catalogue)
            changed |= presence.source_sha256 != self.presence.source_sha256
            self.assertEqual(
                _scan_logical_fields(catalogue.payload.datasets[0], path, presence),
                baseline,
            )

        self.assertTrue(changed)

    def test_empty_snapshot_measures_empty_evidence(self) -> None:
        catalogue, path = _catalogue(self.estate, ())
        presence = _catalogue_presence(catalogue)
        profile = LogicalProfile(
            policy=LogicalPolicy(),
            presence=presence,
            fields=_scan_logical_fields(catalogue.payload.datasets[0], path, presence),
        )
        self.assertEqual(profile.row_count, 0)
        amount = profile.get_field("amount").evidence
        assert isinstance(amount, DecimalLogicalEvidence)
        self.assertIsNone(amount.shape)
        self.assertIsNone(amount.counts.valid_rate)
        created = profile.get_field("created").evidence
        assert isinstance(created, TimestampLogicalEvidence)
        self.assertIsNone(created.max_fractional_digits)

    def test_reject_same_size_change_even_when_counts_are_unchanged(self) -> None:
        original = self.path.read_bytes()
        altered = original.replace(b"12.345", b"92.345")
        self.assertEqual(len(original), len(altered))
        self.path.write_bytes(altered)
        with self.assertRaisesRegex(ValueError, "fingerprint mismatch"):
            self._scan()

    def test_reject_changed_size_and_source_digest(self) -> None:
        self.path.write_bytes(self.path.read_bytes() + b"{}\n")
        with self.assertRaisesRegex(ValueError, "fingerprint mismatch"):
            self._scan()

    def test_reject_unexpected_field_after_presence_pass(self) -> None:
        self.path.write_bytes(self.path.read_bytes() + b'{"new_column": 1}\n')
        with self.assertRaisesRegex(ValueError, "outside the catalogue"):
            self._scan()

    def test_reject_noncanonical_json_and_duplicate_keys(self) -> None:
        for malformed in (b'{"amount": "1", "amount": "2"}\n', b'{"amount": NaN}\n'):
            with self.subTest(malformed=malformed):
                self.path.write_bytes(malformed)
                with self.assertRaises(ObservedSchemaError):
                    self._scan()

    def test_record_budget_aborts_before_decoding(self) -> None:
        with patch("mercatura.profiling.logical.MAX_JSONL_RECORD_BYTES", 8):
            with self.assertRaisesRegex(LogicalScanResourceLimitError, "record exceeds"):
                self._scan()

    def test_reject_presence_coverage_and_row_count_mismatch(self) -> None:
        missing = self.presence.model_copy(update={"fields": self.presence.fields[:-1]})
        with self.assertRaisesRegex(ValueError, "field coverage"):
            _scan_logical_fields(self.dataset, self.path, missing)

        bad_rows = self.presence.model_copy(update={"row_count": 6})
        with self.assertRaisesRegex(ValueError, "presence row count"):
            _scan_logical_fields(self.dataset, self.path, bad_rows)

    def test_reject_presence_counts_different_from_catalogue(self) -> None:
        original = self.presence.get_field("amount")
        for update in (
            {"present_count": original.present_count - 1},
            {"null_count": original.null_count - 1},
        ):
            with self.subTest(update=update):
                changed = original.model_copy(update=update)
                presence = self.presence.model_copy(
                    update={
                        "fields": tuple(
                            changed if item.name == "amount" else item
                            for item in self.presence.fields
                        )
                    }
                )
                with self.assertRaisesRegex(ValueError, "presence counts differ from catalogue"):
                    _scan_logical_fields(self.dataset, self.path, presence)

    def test_reconcile_actual_rows_and_counts_even_with_forged_metadata(self) -> None:
        observed = self.dataset.observed
        false_rows = observed.model_copy(update={"row_count": observed.row_count + 1})
        false_dataset = self.dataset.model_copy(update={"observed": false_rows})
        false_presence = self.presence.model_copy(update={"row_count": self.presence.row_count + 1})
        with self.assertRaisesRegex(ValueError, "scan row count"):
            _scan_logical_fields(false_dataset, self.path, false_presence)

        for count_name in ("present_count", "null_count"):
            observed_fields = tuple(
                item.model_copy(update={count_name: getattr(item, count_name) - 1})
                if item.name == "amount"
                else item
                for item in observed.fields
            )
            presence_fields = tuple(
                item.model_copy(update={count_name: getattr(item, count_name) - 1})
                if item.name == "amount"
                else item
                for item in self.presence.fields
            )
            false_dataset = self.dataset.model_copy(
                update={"observed": observed.model_copy(update={"fields": observed_fields})}
            )
            false_presence = self.presence.model_copy(update={"fields": presence_fields})
            with (
                self.subTest(count_name=count_name),
                self.assertRaisesRegex(ValueError, "scan field counts"),
            ):
                _scan_logical_fields(false_dataset, self.path, false_presence)


class TestLogicalEngineIntegration(unittest.TestCase):
    def setUp(self) -> None:
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.estate = Path(temporary.name) / "sim_logical"
        self.catalogue, self.path = _catalogue(self.estate, _RECORDS)

    def test_actual_presence_backend_and_logical_engine(self) -> None:
        profile = profile_logical_dataset(
            self.catalogue,
            estate_directory=self.estate,
            qualified_name="example.records",
        )
        _assert_profile(profile)
        self.assertEqual(profile.presence.engine, "duckdb")
        self.assertEqual(profile.presence.catalogue_id, self.catalogue.catalogue_id)

    def test_policy_and_empty_snapshot(self) -> None:
        catalogue, _ = _catalogue(self.estate, ())
        policy = LogicalPolicy(presence_policy=ProfilingPolicy(threads=1))
        profile = profile_logical_dataset(
            catalogue,
            estate_directory=self.estate,
            qualified_name="example.records",
            policy=policy,
        )
        self.assertEqual(profile.row_count, 0)
        self.assertEqual(profile.policy, policy)
        self.assertEqual(profile.presence.policy, policy.presence_policy)

    def test_changed_file_between_presence_and_logical_scan(self) -> None:
        from mercatura.profiling.engine import profile_dataset

        def changed_after_presence(
            catalogue: DiscoveryCatalogue,
            *,
            estate_directory: Path,
            qualified_name: str,
            policy: ProfilingPolicy | None = None,
        ) -> DatasetProfile:
            result = profile_dataset(
                catalogue,
                estate_directory=estate_directory,
                qualified_name=qualified_name,
                policy=policy,
            )
            self.path.write_bytes(self.path.read_bytes().replace(b"12.345", b"92.345"))
            return result

        with patch("mercatura.profiling.engine.profile_dataset", changed_after_presence):
            with self.assertRaisesRegex(ValueError, "fingerprint mismatch"):
                profile_logical_dataset(
                    self.catalogue,
                    estate_directory=self.estate,
                    qualified_name="example.records",
                )
