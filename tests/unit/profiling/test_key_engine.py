import json
import unittest
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from sys import getsizeof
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
from mercatura.discovery.observed_schema import ObservedTypeCount
from mercatura.discovery.schema import TypeDescriptor
from mercatura.profiling.key_engine import (
    KeyScanLimits,
    KeyScanResourceLimitError,
    _GroupBudget,
    _resolve_key_kind,
    _scan_single_column_keys,
    _SingleColumnState,
    plan_single_column_keys,
    profile_single_column_keys,
)
from mercatura.profiling.key_schema import (
    KeyColumn,
    KeyCounts,
    KeyDiscoveryPolicy,
    KeyDiscoveryProfile,
)
from mercatura.profiling.model import DatasetProfile, FieldPresenceProfile, ProfilingPolicy


@dataclass(frozen=True)
class KeyRecord:
    code: str
    number: int | None
    complete: int
    optional: str | None
    never_present: str
    flag: bool
    status: Literal["OPEN", "CLOSED"]
    mixed: str | int
    amount: Decimal
    nested: list[str]


_RECORDS: tuple[dict[str, object], ...] = (
    {"code": " x", "number": 1, "complete": 1, "optional": "a", "extra": 1},
    {"code": "x", "number": True, "complete": 2, "optional": "b"},
    {"code": "x", "number": 1.0, "complete": 3},
    {"code": "X", "number": "1", "complete": 4},
    {"code": "é", "number": 2**80, "complete": 5},
    {"code": "e\u0301", "number": 2**80 + 1, "complete": 6},
    {"code": "", "number": 1, "complete": 7},
    {"code": None, "number": None, "complete": 8},
    {"code": 42, "complete": 9},
    {"complete": 10},
)


def _catalogue(
    estate: Path,
    records: tuple[dict[str, object], ...],
) -> tuple[DiscoveryCatalogue, Path]:
    source = estate / "data" / "records.jsonl"
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_text(
        "".join(json.dumps(record, ensure_ascii=False) + "\n" for record in records),
        encoding="utf-8",
    )
    definition = DatasetDefinition(
        dataset_name="records",
        source_system="example",
        model_name="KeyRecord",
        grain="One example record",
        visibility="source",
    )
    declared = inspect_declared_schema(definition, KeyRecord)
    observed = inspect_jsonl(definition, source)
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
        source,
    )


def _presence(catalogue: DiscoveryCatalogue) -> DatasetProfile:
    dataset = catalogue.payload.datasets[0]
    observed = {item.name: item for item in dataset.observed.fields}
    rows = dataset.observed.row_count
    fields: list[FieldPresenceProfile] = []
    for name in sorted(set(observed) | {item.name for item in dataset.declared.fields}):
        item = observed.get(name)
        present = item.present_count if item is not None else 0
        nulls = item.null_count if item is not None else 0
        fields.append(
            FieldPresenceProfile(
                name=name,
                row_count=rows,
                present_count=present,
                missing_count=rows - present,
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
        row_count=rows,
        fields=tuple(fields),
    )


def _assert_profile(profile: KeyDiscoveryProfile) -> None:
    by_name = {evidence.column_names[0]: evidence.counts for evidence in profile.assessments}
    assert tuple(by_name) == ("code", "complete", "never_present", "number", "optional")
    assert by_name["code"] == KeyCounts(
        row_count=10,
        missing_row_count=1,
        null_row_count=1,
        physical_mismatch_row_count=1,
        eligible_row_count=7,
        distinct_tuple_count=6,
        duplicate_group_count=1,
    )
    assert by_name["number"] == KeyCounts(
        row_count=10,
        missing_row_count=2,
        null_row_count=1,
        physical_mismatch_row_count=3,
        eligible_row_count=4,
        distinct_tuple_count=3,
        duplicate_group_count=1,
    )
    assert by_name["code"].status == "DUPLICATE"
    assert by_name["number"].status == "DUPLICATE"
    assert by_name["complete"].status == "OBSERVED_UNIQUE"
    assert by_name["complete"].distinct_tuple_count == 10
    assert by_name["optional"].status == "INCOMPLETE"
    assert by_name["optional"].distinctness_rate == 1
    assert by_name["never_present"].status == "INCOMPLETE"
    assert by_name["never_present"].eligible_row_count == 0


class TestKeyPlanner(unittest.TestCase):
    def test_nullable_domains_and_unsupported_types(self) -> None:
        nested = TypeDescriptor(
            kind="union",
            arguments=(
                TypeDescriptor(kind="null"),
                TypeDescriptor(
                    kind="union",
                    arguments=(
                        TypeDescriptor(kind="literal", literal_values=(None,)),
                        TypeDescriptor(kind="integer"),
                    ),
                ),
            ),
        )
        self.assertEqual(_resolve_key_kind(nested), "integer")
        self.assertEqual(_resolve_key_kind(TypeDescriptor(kind="string")), "string")
        for descriptor in (
            TypeDescriptor(kind="null"),
            TypeDescriptor(kind="literal", literal_values=("OPEN",)),
            TypeDescriptor(kind="literal", literal_values=(None,)),
            TypeDescriptor(kind="boolean"),
            TypeDescriptor(kind="decimal"),
            TypeDescriptor(kind="date"),
            TypeDescriptor(kind="datetime"),
            TypeDescriptor(kind="float"),
            TypeDescriptor(kind="list"),
            TypeDescriptor(kind="dictionary"),
            TypeDescriptor(kind="tuple"),
            TypeDescriptor(kind="union"),
            TypeDescriptor(
                kind="union",
                arguments=(TypeDescriptor(kind="integer"), TypeDescriptor(kind="string")),
            ),
        ):
            with self.subTest(descriptor=descriptor):
                self.assertIsNone(_resolve_key_kind(descriptor))


class TestGroupState(unittest.TestCase):
    def test_duplicate_group_count_saturates_on_second_occurrence(self) -> None:
        state = _SingleColumnState(KeyColumn(name="code", kind="string"))
        budget = _GroupBudget(KeyScanLimits(max_distinct_values=2))
        for value in ("a", "a", "a", "b", "b"):
            state.observe(value, budget)
        counts = state.finish(rows=5, present=5, nulls=0).counts
        self.assertEqual(counts.distinct_tuple_count, 2)
        self.assertEqual(counts.duplicate_group_count, 2)
        self.assertEqual(counts.duplicate_row_count, 5)
        self.assertEqual(counts.duplicate_excess_count, 3)
        self.assertEqual(budget.entries, 2)

    def test_budget_is_shared_across_fields_and_charged_only_for_new_entries(self) -> None:
        value = "same"
        limits = KeyScanLimits(max_distinct_values=2, max_key_object_bytes=2 * getsizeof(value))
        budget = _GroupBudget(limits)
        first = _SingleColumnState(KeyColumn(name="a", kind="string"))
        second = _SingleColumnState(KeyColumn(name="b", kind="string"))
        first.observe(value, budget)
        first.observe(value, budget)
        second.observe(value, budget)
        self.assertEqual(budget.entries, 2)
        self.assertEqual(budget.key_object_bytes, 2 * getsizeof(value))
        with self.assertRaisesRegex(KeyScanResourceLimitError, "distinct key entry"):
            second.observe("different", budget)

    def test_key_object_byte_boundary(self) -> None:
        value = "large" * 100
        budget = _GroupBudget(KeyScanLimits(max_key_object_bytes=getsizeof(value) - 1))
        state = _SingleColumnState(KeyColumn(name="a", kind="string"))
        with self.assertRaisesRegex(KeyScanResourceLimitError, "key object byte"):
            state.observe(value, budget)
        self.assertEqual(state.groups, {})
        self.assertEqual(budget.entries, 0)
        self.assertEqual(budget.key_object_bytes, 0)

    def test_limits_are_positive_integers(self) -> None:
        for limit in (0, -1, True):
            with self.subTest(limit=limit), self.assertRaises(ValueError):
                KeyScanLimits(max_distinct_values=limit)
            with self.subTest(limit=limit), self.assertRaises(ValueError):
                KeyScanLimits(max_key_object_bytes=limit)


class TestKeyScan(unittest.TestCase):
    def setUp(self) -> None:
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.estate = Path(temporary.name) / "sim_key"
        self.catalogue, self.path = _catalogue(self.estate, _RECORDS)
        self.dataset = self.catalogue.payload.datasets[0]
        self.presence = _presence(self.catalogue)
        self.plan = plan_single_column_keys(self.dataset)

    def _scan(self, limits: KeyScanLimits | None = None) -> KeyDiscoveryProfile:
        return KeyDiscoveryProfile(
            policy=KeyDiscoveryPolicy(),
            presence=self.presence,
            assessments=_scan_single_column_keys(
                self.dataset, self.path, self.presence, self.plan, limits or KeyScanLimits()
            ),
        )

    def test_plan_is_complete_canonical_and_explicit_about_skips(self) -> None:
        self.assertEqual(
            tuple((item.name, item.kind) for item in self.plan.columns),
            (
                ("code", "string"),
                ("complete", "integer"),
                ("never_present", "string"),
                ("number", "integer"),
                ("optional", "string"),
            ),
        )
        self.assertEqual(
            {item.name: item.reason for item in self.plan.skipped},
            {
                "amount": "UNSUPPORTED_DECLARATION",
                "extra": "UNDECLARED",
                "flag": "UNSUPPORTED_DECLARATION",
                "mixed": "UNSUPPORTED_DECLARATION",
                "nested": "UNSUPPORTED_DECLARATION",
                "status": "UNSUPPORTED_DECLARATION",
            },
        )
        self.assertEqual(
            plan_single_column_keys(self.dataset, policy=KeyDiscoveryPolicy(max_assessments=5)),
            self.plan,
        )
        with self.assertRaisesRegex(KeyScanResourceLimitError, "assessment budget"):
            plan_single_column_keys(self.dataset, policy=KeyDiscoveryPolicy(max_assessments=4))

    def test_exact_evidence_and_serialisation(self) -> None:
        profile = self._scan()
        _assert_profile(profile)
        restored = KeyDiscoveryProfile.model_validate_json(profile.model_dump_json())
        self.assertEqual(restored, profile)
        self.assertNotIn('"groups"', profile.model_dump_json())

    def test_row_permutation_changes_snapshot_not_evidence(self) -> None:
        baseline = self._scan()
        catalogue, source = _catalogue(self.estate, tuple(reversed(_RECORDS)))
        presence = _presence(catalogue)
        self.assertNotEqual(presence.source_sha256, self.presence.source_sha256)
        evidence = _scan_single_column_keys(
            catalogue.payload.datasets[0], source, presence, self.plan, KeyScanLimits()
        )
        self.assertEqual(evidence, baseline.assessments)

    def test_empty_snapshot_is_not_unique(self) -> None:
        catalogue, source = _catalogue(self.estate, ())
        dataset = catalogue.payload.datasets[0]
        evidence = _scan_single_column_keys(
            dataset, source, _presence(catalogue), plan_single_column_keys(dataset), KeyScanLimits()
        )
        self.assertEqual(len(evidence), 5)
        for item in evidence:
            self.assertEqual(item.counts.status, "EMPTY_POPULATION")
            self.assertIsNone(item.counts.distinctness_rate)

    def test_same_size_value_change_rejected(self) -> None:
        original = self.path.read_bytes()
        changed = original.replace(b'" x"', b'" y"')
        self.assertNotEqual(changed, original)
        self.assertEqual(len(changed), len(original))
        self.path.write_bytes(changed)
        with self.assertRaisesRegex(ValueError, "fingerprint mismatch"):
            self._scan()

    def test_appended_row_rejected(self) -> None:
        self.path.write_bytes(self.path.read_bytes() + b"{}\n")
        with self.assertRaisesRegex(ValueError, "fingerprint mismatch"):
            self._scan()

    def test_unknown_field_rejected_even_if_not_a_candidate(self) -> None:
        self.path.write_bytes(self.path.read_bytes() + b'{"unknown": true}\n')
        with self.assertRaisesRegex(ValueError, "outside the catalogue"):
            self._scan()

    def test_malformed_json_rejected(self) -> None:
        for data in (
            b'{"code": "a", "code": "b"}\n',
            b'{"number": NaN}\n',
            b'{"code": "\xff"}\n',
            b"\n",
        ):
            with self.subTest(data=data), self.assertRaises(ObservedSchemaError):
                self.path.write_bytes(data)
                self._scan()

    def test_record_and_group_limits_abort_without_profile(self) -> None:
        with patch("mercatura.profiling.key_engine.MAX_JSONL_RECORD_BYTES", 8):
            with self.assertRaisesRegex(KeyScanResourceLimitError, "record exceeds"):
                self._scan()
        with self.assertRaisesRegex(KeyScanResourceLimitError, "distinct key entry"):
            self._scan(KeyScanLimits(max_distinct_values=1))
        with self.assertRaisesRegex(KeyScanResourceLimitError, "key object byte"):
            self._scan(KeyScanLimits(max_key_object_bytes=1))

    def test_inconsistent_presence_rejected(self) -> None:
        for update, error in (
            ({"fields": self.presence.fields[:-1]}, "field coverage"),
            ({"row_count": self.presence.row_count + 1}, "snapshot differs"),
            ({"source_sha256": "0" * 64}, "snapshot differs"),
            ({"dataset_name": "different"}, "snapshot differs"),
        ):
            with self.subTest(update=update), self.assertRaisesRegex(ValueError, error):
                _scan_single_column_keys(
                    self.dataset,
                    self.path,
                    self.presence.model_copy(update=update),
                    self.plan,
                    KeyScanLimits(),
                )

        fields = tuple(
            item.model_copy(update={"null_count": item.null_count + 1})
            if item.name == "code"
            else item
            for item in self.presence.fields
        )
        with self.assertRaisesRegex(ValueError, "presence counts differ"):
            _scan_single_column_keys(
                self.dataset,
                self.path,
                self.presence.model_copy(update={"fields": fields}),
                self.plan,
                KeyScanLimits(),
            )

    def test_independent_scan_reconciliation(self) -> None:
        observed = self.dataset.observed
        row_count = self.presence.row_count + 1
        fields = tuple(
            item.model_copy(update={"missing_count": item.missing_count + 1})
            for item in self.presence.fields
        )
        false_dataset = self.dataset.model_copy(
            update={"observed": observed.model_copy(update={"row_count": row_count})}
        )
        false_presence = self.presence.model_copy(update={"row_count": row_count, "fields": fields})
        with self.assertRaisesRegex(ValueError, "scan row count"):
            _scan_single_column_keys(
                false_dataset, self.path, false_presence, self.plan, KeyScanLimits()
            )

        changed_observed = tuple(
            item.model_copy(update={"null_count": item.null_count + 1})
            if item.name == "code"
            else item
            for item in observed.fields
        )
        changed_presence = tuple(
            item.model_copy(update={"null_count": item.null_count + 1})
            if item.name == "code"
            else item
            for item in self.presence.fields
        )
        false_dataset = self.dataset.model_copy(
            update={"observed": observed.model_copy(update={"fields": changed_observed})}
        )
        false_presence = self.presence.model_copy(update={"fields": changed_presence})
        with self.assertRaisesRegex(ValueError, "scan field counts"):
            _scan_single_column_keys(
                false_dataset, self.path, false_presence, self.plan, KeyScanLimits()
            )

    def test_reject_conflicting_catalogue_type_evidence(self) -> None:
        observed = self.dataset.observed
        fields = tuple(
            item.model_copy(update={"type_counts": (ObservedTypeCount(kind="string", count=1),)})
            if item.name == "code"
            else item
            for item in observed.fields
        )
        false_dataset = self.dataset.model_copy(
            update={"observed": observed.model_copy(update={"fields": fields})}
        )
        with self.assertRaisesRegex(ValueError, "physical eligibility"):
            _scan_single_column_keys(
                false_dataset, self.path, self.presence, self.plan, KeyScanLimits()
            )


class TestKeyEngineIntegration(unittest.TestCase):
    def setUp(self) -> None:
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.estate = Path(temporary.name) / "sim_key"
        self.catalogue, self.path = _catalogue(self.estate, _RECORDS)

    def test_real_presence_backend_and_exact_key_scan(self) -> None:
        policy = KeyDiscoveryPolicy(presence_policy=ProfilingPolicy(threads=1))
        result = profile_single_column_keys(
            self.catalogue,
            estate_directory=self.estate,
            qualified_name="example.records",
            policy=policy,
        )
        _assert_profile(result)
        self.assertEqual(result.policy, policy)
        self.assertEqual(result.presence.engine, "duckdb")
        self.assertEqual(result.presence.catalogue_id, self.catalogue.catalogue_id)

    def test_reject_source_changed_between_presence_and_key_scan(self) -> None:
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
            self.path.write_bytes(self.path.read_bytes().replace(b'" x"', b'" y"'))
            return result

        with patch("mercatura.profiling.engine.profile_dataset", changed_after_presence):
            with self.assertRaisesRegex(ValueError, "fingerprint mismatch"):
                profile_single_column_keys(
                    self.catalogue,
                    estate_directory=self.estate,
                    qualified_name="example.records",
                )

    def test_reject_wrong_catalogue_identity_from_presence_backend(self) -> None:
        presence = _presence(self.catalogue).model_copy(update={"catalogue_id": "0" * 64})
        with patch("mercatura.profiling.engine.profile_dataset", return_value=presence):
            with self.assertRaisesRegex(ValueError, "catalogue identity mismatch"):
                profile_single_column_keys(
                    self.catalogue,
                    estate_directory=self.estate,
                    qualified_name="example.records",
                )

    def test_empty_snapshot_and_exact_plan_budget(self) -> None:
        catalogue, _ = _catalogue(self.estate, ())
        result = profile_single_column_keys(
            catalogue,
            estate_directory=self.estate,
            qualified_name="example.records",
            policy=KeyDiscoveryPolicy(max_assessments=5),
        )
        self.assertEqual(len(result.assessments), 5)
        self.assertTrue(
            all(item.counts.status == "EMPTY_POPULATION" for item in result.assessments)
        )
        with self.assertRaisesRegex(KeyScanResourceLimitError, "assessment budget"):
            profile_single_column_keys(
                catalogue,
                estate_directory=self.estate,
                qualified_name="example.records",
                policy=KeyDiscoveryPolicy(max_assessments=4),
            )
