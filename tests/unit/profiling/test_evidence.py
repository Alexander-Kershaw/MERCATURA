import json
import unittest
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from math import log2
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal

from pydantic import ValidationError

from mercatura.discovery.catalogue_schema import (
    CatalogueDataset,
    CataloguePayload,
    DiscoveryCatalogue,
)
from mercatura.discovery.comparison import compare_schemas
from mercatura.discovery.declared import inspect_declared_schema
from mercatura.discovery.fingerprint import fingerprint_model
from mercatura.discovery.model import DatasetDefinition
from mercatura.discovery.observed import inspect_jsonl
from mercatura.profiling.dependency_discovery import (
    execute_functional_dependency_plan,
    plan_functional_dependencies,
)
from mercatura.profiling.descriptive_schema import (
    DescriptiveFieldProfile,
    DescriptivePolicy,
    DescriptiveProfile,
    NumericProfile,
    NumericSummary,
    ScalarFrequencyProfile,
)
from mercatura.profiling.evidence import (
    ProfilingEvidence,
    ProfilingEvidencePayload,
    consolidate_profiling_evidence,
)
from mercatura.profiling.grain import GrainProfile, interpret_dataset_grain
from mercatura.profiling.key_engine import (
    KeyScanLimits,
    _scan_single_column_keys,
    plan_single_column_keys,
)
from mercatura.profiling.key_schema import KeyDiscoveryPolicy, KeyDiscoveryProfile
from mercatura.profiling.key_search import KeySearchProfile, _complete_search, _measure_composite
from mercatura.profiling.logical import _scan_logical_fields
from mercatura.profiling.logical_schema import LogicalPolicy, LogicalProfile
from mercatura.profiling.model import DatasetProfile, FieldPresenceProfile
from mercatura.profiling.relationship_discovery import (
    execute_relationship_plan,
    plan_relationship_candidates,
)
from mercatura.profiling.structural import interpret_estate_structure


@dataclass(frozen=True)
class Record:
    row_id: str
    group: str
    amount: Decimal | None
    status: Literal["OPEN", "CLOSED"]
    quantity: int
    nested: list[str]
    absent: str | None


Row = dict[str, object]
_ROWS: tuple[Row, ...] = (
    {
        "row_id": "1",
        "group": "A",
        "amount": "12.30",
        "status": "OPEN",
        "quantity": 2,
        "nested": ["a"],
    },
    {
        "row_id": "2",
        "group": "A",
        "amount": 42,
        "status": "CLOSED",
        "quantity": 2,
        "nested": [],
    },
    {
        "row_id": "3",
        "group": "B",
        "amount": None,
        "status": "OPEN",
        "quantity": 2,
        "nested": [],
        "absent": None,
        "extra": "x",
    },
)


def _catalogue(estate: Path, populations: dict[str, tuple[Row, ...]]) -> DiscoveryCatalogue:
    datasets: list[CatalogueDataset] = []
    for name, rows in sorted(populations.items()):
        path = estate / "data" / f"{name}.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
        definition = DatasetDefinition(
            dataset_name=name,
            source_system="example",
            model_name="Record",
            grain="One record",
            visibility="source",
        )
        declared = inspect_declared_schema(definition, Record)
        observed = inspect_jsonl(definition, path)
        datasets.append(
            CatalogueDataset(
                definition=definition,
                manifest_row_count=len(rows),
                declared=declared,
                observed=observed,
                comparison=compare_schemas(declared, observed),
            )
        )

    payload = CataloguePayload(
        simulation_id=estate.name,
        generator_version="test",
        registry_sha256="a" * 64,
        manifest_sha256="b" * 64,
        datasets=tuple(datasets),
    )
    return DiscoveryCatalogue(
        catalogue_id=fingerprint_model(payload),
        created_at=datetime.now(UTC),
        payload=payload,
    )


def _presence(catalogue: DiscoveryCatalogue, dataset: CatalogueDataset) -> DatasetProfile:
    observed = {item.name: item for item in dataset.observed.fields}
    names = set(observed) | {item.name for item in dataset.declared.fields}
    fields: list[FieldPresenceProfile] = []
    for name in sorted(names):
        item = observed.get(name)
        present = item.present_count if item is not None else 0
        fields.append(
            FieldPresenceProfile(
                name=name,
                row_count=dataset.observed.row_count,
                present_count=present,
                missing_count=dataset.observed.row_count - present,
                null_count=item.null_count if item is not None else 0,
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
        engine_version="test",
        policy=KeyDiscoveryPolicy().presence_policy,
        row_count=dataset.observed.row_count,
        fields=tuple(fields),
    )


def _descriptive(presence: DatasetProfile, rows: tuple[Row, ...]) -> DescriptiveProfile:
    fields: list[DescriptiveFieldProfile] = []
    for field in presence.fields:
        values = [row[field.name] for row in rows if row.get(field.name) is not None]
        if any(isinstance(value, (dict, list)) for value in values):
            fields.append(
                DescriptiveFieldProfile(name=field.name, scalar_skip_reason="NON_SCALAR_OBSERVED")
            )
            continue

        frequencies = Counter((type(value), str(value)) for value in values)
        n = len(values)
        scalar = ScalarFrequencyProfile(
            non_null_count=n,
            distinct_count=len(frequencies),
            singleton_count=sum(count == 1 for count in frequencies.values()),
            max_frequency=max(frequencies.values(), default=0),
            entropy_bits=(
                max(0.0, -sum((count / n) * log2(count / n) for count in frequencies.values()))
                if n
                else None
            ),
            concentration=sum((count / n) ** 2 for count in frequencies.values()) if n else None,
        )
        numeric: NumericProfile | None = None
        if field.name == "quantity":
            summary = (
                NumericSummary(
                    minimum=2,
                    maximum=2,
                    mean=2,
                    variance_pop=0,
                    stddev_pop=0,
                    q1=Decimal(2),
                    median=Decimal(2),
                    q3=Decimal(2),
                    p95=Decimal(2),
                    skewness_pop=None,
                    excess_kurtosis_pop=None,
                    lower_outlier_count=0,
                    upper_outlier_count=0,
                )
                if n
                else None
            )
            numeric = NumericProfile(count=n, summary=summary)

        fields.append(DescriptiveFieldProfile(name=field.name, scalar=scalar, numeric=numeric))

    return DescriptiveProfile(
        policy=DescriptivePolicy(numeric_fields=("quantity",)),
        presence=presence,
        fields=tuple(fields),
    )


def _keys(dataset: CatalogueDataset, path: Path, presence: DatasetProfile) -> KeySearchProfile:
    policy = KeyDiscoveryPolicy(max_key_width=2)
    plan = plan_single_column_keys(dataset, policy=policy)
    limits = KeyScanLimits()
    singletons = KeyDiscoveryProfile(
        policy=policy,
        presence=presence,
        assessments=_scan_single_column_keys(dataset, path, presence, plan, limits),
    )
    search = _complete_search(
        singletons,
        plan,
        lambda columns: _measure_composite(dataset, path, presence, columns, limits),
    )
    return search


class TestProfilingEvidence(unittest.TestCase):
    def setUp(self) -> None:
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        estate = Path(temporary.name) / "sim_evidence"
        populations: dict[str, tuple[Row, ...]] = {"records": _ROWS, "empty": ()}
        self.catalogue = _catalogue(estate, populations)
        grains: list[GrainProfile] = []
        keys: list[KeySearchProfile] = []
        descriptive: list[DescriptiveProfile] = []
        logical: list[LogicalProfile] = []
        for dataset in self.catalogue.payload.datasets:
            presence = _presence(self.catalogue, dataset)
            path = estate / "data" / dataset.observed.file_name
            search = _keys(dataset, path, presence)
            keys.append(search)
            grains.append(
                interpret_dataset_grain(
                    self.catalogue, qualified_name=dataset.qualified_name, key_search=search
                )
            )
            descriptive.append(_descriptive(presence, populations[dataset.definition.dataset_name]))
            logical.append(
                LogicalProfile(
                    policy=LogicalPolicy(),
                    presence=presence,
                    fields=_scan_logical_fields(dataset, path, presence),
                )
            )

        self.descriptive = tuple(descriptive)
        self.logical = tuple(logical)
        relationship_plan = plan_relationship_candidates(
            self.catalogue,
            source_datasets=tuple(item.qualified_name for item in self.descriptive),
            target_profiles=tuple(keys),
        )
        self.structural = interpret_estate_structure(
            self.catalogue,
            grains=tuple(grains),
            relationships=execute_relationship_plan(
                self.catalogue, estate_directory=estate, plan=relationship_plan
            ),
            dependencies=tuple(
                execute_functional_dependency_plan(
                    self.catalogue,
                    estate_directory=estate,
                    plan=plan_functional_dependencies(
                        self.catalogue, qualified_name=key.profile.qualified_name, key_profile=key
                    ),
                )
                for key in keys
            ),
        )
        self.report = self._consolidate()

    def _consolidate(self) -> ProfilingEvidence:
        return consolidate_profiling_evidence(
            self.catalogue,
            descriptive_profiles=self.descriptive,
            logical_profiles=self.logical,
            structural=self.structural,
        )

    def test_round_trip_and_canonical_order(self) -> None:
        restored = ProfilingEvidence.model_validate_json(self.report.model_dump_json())
        self.assertEqual(restored, self.report)
        self.assertEqual(
            self.report,
            consolidate_profiling_evidence(
                self.catalogue,
                descriptive_profiles=self.descriptive[::-1],
                logical_profiles=self.logical[::-1],
                structural=self.structural,
            ),
        )
        self.assertEqual(self.report.evidence_id, fingerprint_model(self.report.payload))

    def test_empty_measured_is_not_skipped(self) -> None:
        empty = self.report.payload.get_dataset("example.empty")
        amount = empty.logical.get_field("amount").evidence
        assert amount is not None
        self.assertEqual(amount.counts.non_null_count, 0)
        self.assertIsNone(amount.counts.valid_rate)
        self.assertEqual(empty.logical.get_field("group").skip_reason, "NOT_APPLICABLE")
        numeric = empty.descriptive.get_field("quantity").numeric
        assert numeric is not None
        self.assertIsNone(numeric.summary)
        with self.assertRaises(KeyError):
            self.report.payload.get_dataset("example.unknown")

    def test_missing_duplicate_and_extra_inputs_rejected(self) -> None:
        for profiles in (self.descriptive[:1], self.descriptive[:1] * 2, self.descriptive * 2):
            with (
                self.subTest(count=len(profiles)),
                self.assertRaisesRegex(ValueError, "exactly once"),
            ):
                consolidate_profiling_evidence(
                    self.catalogue,
                    descriptive_profiles=profiles,
                    logical_profiles=self.logical,
                    structural=self.structural,
                )

    def test_payload_order_must_be_canonical(self) -> None:
        doc = self.report.payload.model_dump(mode="json")
        doc["datasets"].reverse()
        with self.assertRaisesRegex(ValidationError, "canonical order"):
            ProfilingEvidencePayload.model_validate(doc)

    def test_stale_profile_rejected(self) -> None:
        doc = self.report.payload.model_dump(mode="json")
        doc["datasets"][1]["logical"]["presence"]["source_sha256"] = "c" * 64
        with self.assertRaisesRegex(ValidationError, "snapshot differs"):
            ProfilingEvidencePayload.model_validate(doc)

    def test_presence_mismatch_rejected(self) -> None:
        doc = self.report.payload.model_dump(mode="json")
        presence = doc["datasets"][1]["descriptive"]["presence"]
        field = next(item for item in presence["fields"] if item["name"] == "absent")
        field.update(present_count=0, missing_count=3, null_count=0)
        with self.assertRaisesRegex(ValidationError, "presence counts differ"):
            ProfilingEvidencePayload.model_validate(doc)

    def test_missing_field_scope_rejected(self) -> None:
        doc = self.report.payload.model_dump(mode="json")
        profile = doc["datasets"][1]["logical"]
        profile["fields"] = [item for item in profile["fields"] if item["name"] != "extra"]
        profile["presence"]["fields"] = [
            item for item in profile["presence"]["fields"] if item["name"] != "extra"
        ]
        with self.assertRaisesRegex(ValidationError, "presence field scope"):
            ProfilingEvidencePayload.model_validate(doc)

    def test_wrong_logical_applicability_rejected(self) -> None:
        doc = self.report.payload.model_dump(mode="json")
        fields = doc["datasets"][1]["logical"]["fields"]
        field = next(item for item in fields if item["name"] == "amount")
        field.update(evidence=None, skip_reason="NOT_APPLICABLE")
        with self.assertRaisesRegex(ValidationError, "logical skip reason"):
            ProfilingEvidencePayload.model_validate(doc)

    def test_literal_vocabulary_must_match_declaration(self) -> None:
        doc = self.report.payload.model_dump(mode="json")
        fields = doc["datasets"][1]["logical"]["fields"]
        field = next(item for item in fields if item["name"] == "status")
        field["evidence"]["allowed_values"] = ["OPEN", "OTHER"]
        with self.assertRaisesRegex(ValidationError, "literal vocabulary"):
            ProfilingEvidencePayload.model_validate(doc)

    def test_logical_physical_mismatch_reconciles(self) -> None:
        doc = self.report.payload.model_dump(mode="json")
        fields = doc["datasets"][1]["logical"]["fields"]
        field = next(item for item in fields if item["name"] == "amount")
        field["evidence"]["counts"].update(valid_count=2, physical_mismatch_count=0)
        with self.assertRaisesRegex(ValidationError, "physical mismatches"):
            ProfilingEvidencePayload.model_validate(doc)

    def test_scalar_skip_must_match_observed_types(self) -> None:
        doc = self.report.payload.model_dump(mode="json")
        fields = doc["datasets"][1]["descriptive"]["fields"]
        field = next(item for item in fields if item["name"] == "group")
        field.update(scalar=None, scalar_skip_reason="NON_SCALAR_OBSERVED")
        with self.assertRaisesRegex(ValidationError, "scalar scope"):
            ProfilingEvidencePayload.model_validate(doc)

    def test_numeric_policy_must_match_declaration(self) -> None:
        doc = self.report.payload.model_dump(mode="json")
        profile = doc["datasets"][1]["descriptive"]
        quantity = next(item for item in profile["fields"] if item["name"] == "quantity")
        group = next(item for item in profile["fields"] if item["name"] == "group")
        group["numeric"], quantity["numeric"] = quantity["numeric"], None
        profile["policy"]["numeric_fields"] = ["group"]
        with self.assertRaisesRegex(ValidationError, "declared integer"):
            ProfilingEvidencePayload.model_validate(doc)

    def test_string_frequency_cannot_contradict_key_evidence(self) -> None:
        doc = self.report.payload.model_dump(mode="json")
        fields = doc["datasets"][1]["descriptive"]["fields"]
        field = next(item for item in fields if item["name"] == "group")
        field["scalar"].update(
            distinct_count=3,
            singleton_count=3,
            max_frequency=1,
            entropy_bits=log2(3),
            concentration=1 / 3,
        )
        with self.assertRaisesRegex(ValidationError, "singleton key"):
            ProfilingEvidencePayload.model_validate(doc)

    def test_fingerprint_rejects_changed_envelope(self) -> None:
        doc = self.report.model_dump(mode="json")
        doc["evidence_id"] = "f" * 64
        with self.assertRaisesRegex(ValidationError, "fingerprint mismatch"):
            ProfilingEvidence.model_validate(doc)

    def test_wrong_logical_kind_rejected(self) -> None:
        doc = self.report.payload.model_dump(mode="json")
        fields = doc["datasets"][1]["logical"]["fields"]
        field = next(item for item in fields if item["name"] == "amount")
        field["evidence"]["kind"] = "date"
        del field["evidence"]["shape"]
        with self.assertRaisesRegex(ValidationError, "logical evidence kind"):
            ProfilingEvidencePayload.model_validate(doc)

    def test_execution_metadata_may_differ(self) -> None:
        doc = self.report.payload.model_dump(mode="json")
        profile = doc["datasets"][1]["logical"]
        profile["policy"]["presence_policy"]["threads"] = 1
        profile["presence"]["policy"]["threads"] = 1
        profile["presence"]["engine_version"] = "different-engine-version"
        restored = ProfilingEvidencePayload.model_validate(doc)
        self.assertEqual(
            restored.datasets[1].logical.presence.get_field("amount"),
            self.report.payload.datasets[1].logical.presence.get_field("amount"),
        )
