import json
import unittest
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory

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
    FunctionalDependencyDiscoveryPolicy,
    FunctionalDependencyDiscoveryResult,
    execute_functional_dependency_plan,
    plan_functional_dependencies,
)
from mercatura.profiling.dependency_engine import profile_functional_dependency
from mercatura.profiling.dependency_schema import FunctionalDependencyRequest
from mercatura.profiling.grain import interpret_dataset_grain
from mercatura.profiling.key_engine import (
    KeyScanLimits,
    _scan_single_column_keys,
    plan_single_column_keys,
)
from mercatura.profiling.key_schema import KeyCounts, KeyDiscoveryPolicy, KeyDiscoveryProfile
from mercatura.profiling.key_search import KeySearchProfile, _complete_search, _measure_composite
from mercatura.profiling.model import DatasetProfile, FieldPresenceProfile
from mercatura.profiling.relationship_discovery import (
    RelationshipDiscoveryPolicy,
    execute_relationship_plan,
    plan_relationship_candidates,
)
from mercatura.profiling.relationship_schema import (
    ColumnPair,
    RelationshipMapping,
    RelationshipProfile,
    RelationshipSnapshot,
)
from mercatura.profiling.structural import (
    RelationshipContext,
    StructuralProfile,
    _reconcile_source_key,
    bidirectional_singleton_dependencies,
    dependency_disposition,
    interpret_estate_structure,
    prefer_wider_dependency_result,
    validate_structural_profile,
)


@dataclass(frozen=True)
class Record:
    row_id: str
    id: str | None
    code: str
    label: str
    quantity: int
    constant: str


Row = dict[str, object]
_POPULATIONS: dict[str, tuple[Row, ...]] = {
    "parents": (
        {"row_id": "p1", "id": "1", "code": "A", "label": "X", "quantity": 0, "constant": "Z"},
        {"row_id": "p2", "id": "2", "code": "A", "label": "X", "quantity": 1, "constant": "Z"},
        {"row_id": "p3", "id": "3", "code": "B", "label": "Y", "quantity": 0, "constant": "Z"},
    ),
    "children": (
        {"row_id": "c1", "id": "1", "code": "A", "label": "X", "quantity": 0, "constant": "Z"},
        {"row_id": "c2", "id": "1", "code": "A", "label": "X", "quantity": 1, "constant": "Z"},
        {"row_id": "c3", "id": "2", "code": "A", "label": "X", "quantity": 0, "constant": "Z"},
        {"row_id": "c4", "id": None, "code": "B", "label": "Y", "quantity": 0, "constant": "Z"},
    ),
}


def _catalogue(
    estate: Path, populations: dict[str, tuple[Row, ...]] | None = None
) -> DiscoveryCatalogue:
    if populations is None:
        populations = _POPULATIONS

    datasets: list[CatalogueDataset] = []
    for name, rows in sorted(populations.items()):
        path = estate / "data" / f"{name}.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
        definition = DatasetDefinition(
            dataset_name=name,
            source_system="example",
            model_name="Record",
            grain=f"One {name} record",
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


def _keys(
    catalogue: DiscoveryCatalogue, estate: Path, dataset: CatalogueDataset
) -> KeySearchProfile:
    policy = KeyDiscoveryPolicy(max_key_width=2)
    observed = {item.name: item for item in dataset.observed.fields}
    fields: list[FieldPresenceProfile] = []
    for name in sorted(set(observed) | {item.name for item in dataset.declared.fields}):
        item = observed.get(name)
        present = item.present_count if item is not None else 0
        nulls = item.null_count if item is not None else 0
        fields.append(
            FieldPresenceProfile(
                name=name,
                row_count=dataset.observed.row_count,
                present_count=present,
                missing_count=dataset.observed.row_count - present,
                null_count=nulls,
            )
        )

    digest = dataset.observed.file_sha256
    assert digest is not None
    presence = DatasetProfile(
        catalogue_id=catalogue.catalogue_id,
        simulation_id=catalogue.payload.simulation_id,
        dataset_name=dataset.definition.dataset_name,
        source_system=dataset.definition.source_system,
        source_sha256=digest,
        engine_version="test-presence",
        policy=policy.presence_policy,
        row_count=dataset.observed.row_count,
        fields=tuple(fields),
    )
    plan = plan_single_column_keys(dataset, policy=policy)
    path = estate / "data" / dataset.observed.file_name
    limits = KeyScanLimits()
    singletons = KeyDiscoveryProfile(
        policy=policy,
        presence=presence,
        assessments=_scan_single_column_keys(dataset, path, presence, plan, limits),
    )
    return _complete_search(
        singletons,
        plan,
        lambda columns: _measure_composite(dataset, path, presence, columns, limits),
    )


def _mapping(
    *, rows: int, eligible: int, distinct: int, duplicates: int, matched: int, matched_keys: int
) -> RelationshipProfile:
    return RelationshipProfile(
        mapping=RelationshipMapping(
            source_dataset="example.children",
            target_dataset="example.parents",
            pairs=(ColumnPair(source="id", target="id"),),
        ),
        component_kinds=("string",),
        source_snapshot=RelationshipSnapshot(
            catalogue_id="a" * 64,
            simulation_id="example",
            qualified_name="example.children",
            source_sha256="b" * 64,
            file_size_bytes=100,
            row_count=rows,
        ),
        target_snapshot=RelationshipSnapshot(
            catalogue_id="a" * 64,
            simulation_id="example",
            qualified_name="example.parents",
            source_sha256="c" * 64,
            file_size_bytes=100,
            row_count=3,
        ),
        source_counts=KeyCounts(
            row_count=rows,
            missing_row_count=0,
            null_row_count=rows - eligible,
            physical_mismatch_row_count=0,
            eligible_row_count=eligible,
            distinct_tuple_count=distinct,
            duplicate_group_count=duplicates,
        ),
        target_counts=KeyCounts(
            row_count=3,
            missing_row_count=0,
            null_row_count=0,
            physical_mismatch_row_count=0,
            eligible_row_count=3,
            distinct_tuple_count=3,
            duplicate_group_count=0,
        ),
        matched_source_rows=matched,
        matched_distinct_tuples=matched_keys,
    )


class TestRelationshipContext(unittest.TestCase):
    def test_separate_coverage_multiplicity_and_target_participation(self) -> None:
        cases = (
            ((2, 0, 0, 0, 0, 0), "NO_ELIGIBLE_SOURCE", "NO_MATCHES", "NO_TARGET_MATCHED"),
            ((2, 2, 2, 0, 0, 0), "DISJOINT_ELIGIBLE_SOURCE", "NO_MATCHES", "NO_TARGET_MATCHED"),
            (
                (4, 4, 3, 1, 1, 1),
                "PARTIAL_ELIGIBLE_COVERAGE",
                "SINGLE_SOURCE_PER_MATCHED_TARGET",
                "PARTIAL_TARGET_MATCHED",
            ),
            (
                (4, 4, 3, 1, 2, 1),
                "PARTIAL_ELIGIBLE_COVERAGE",
                "REPEATED_MATCHED_SOURCE",
                "PARTIAL_TARGET_MATCHED",
            ),
            (
                (3, 2, 1, 1, 2, 1),
                "FULL_ELIGIBLE_ONLY",
                "REPEATED_MATCHED_SOURCE",
                "PARTIAL_TARGET_MATCHED",
            ),
            (
                (3, 3, 3, 0, 3, 3),
                "FULL_SOURCE_POPULATION",
                "SINGLE_SOURCE_PER_MATCHED_TARGET",
                "ALL_TARGET_MATCHED",
            ),
        )
        for counts, coverage, multiplicity, participation in cases:
            rows, eligible, distinct, duplicates, matched, matched_keys = counts
            with self.subTest(counts=counts):
                context = RelationshipContext(
                    measurement=_mapping(
                        rows=rows,
                        eligible=eligible,
                        distinct=distinct,
                        duplicates=duplicates,
                        matched=matched,
                        matched_keys=matched_keys,
                    )
                )
                self.assertEqual(context.source_coverage, coverage)
                self.assertEqual(context.matched_multiplicity, multiplicity)
                self.assertEqual(context.target_participation, participation)

    def test_nonunique_target_not_a_supported_interpretation(self) -> None:
        item = _mapping(rows=2, eligible=2, distinct=2, duplicates=0, matched=2, matched_keys=2)
        doc = item.model_dump(mode="json")
        doc["target_counts"]["distinct_tuple_count"] = 2
        doc["target_counts"]["duplicate_group_count"] = 1
        with self.assertRaisesRegex(ValidationError, "observed unique target"):
            RelationshipContext(measurement=RelationshipProfile.model_validate(doc))


class TestStructuralProfile(unittest.TestCase):
    def setUp(self) -> None:
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.estate = Path(temporary.name) / "sim_structure"
        self.catalogue = _catalogue(self.estate)
        self.keys = tuple(
            _keys(self.catalogue, self.estate, dataset)
            for dataset in self.catalogue.payload.datasets
        )
        self.names = tuple(item.profile.qualified_name for item in self.keys)
        self.grains = tuple(
            interpret_dataset_grain(self.catalogue, qualified_name=name, key_search=key)
            for name, key in zip(self.names, self.keys, strict=True)
        )
        plan = plan_relationship_candidates(
            self.catalogue,
            source_datasets=self.names,
            target_profiles=self.keys,
            policy=RelationshipDiscoveryPolicy(),
        )
        self.relationships = execute_relationship_plan(
            self.catalogue, estate_directory=self.estate, plan=plan
        )
        self.dependencies = tuple(self._dependencies(key, 1) for key in self.keys)

    def _dependencies(
        self, key: KeySearchProfile, width: int
    ) -> FunctionalDependencyDiscoveryResult:
        plan = plan_functional_dependencies(
            self.catalogue,
            qualified_name=key.profile.qualified_name,
            key_profile=key,
            policy=FunctionalDependencyDiscoveryPolicy(max_determinant_width=width),
        )
        return execute_functional_dependency_plan(
            self.catalogue, estate_directory=self.estate, plan=plan
        )

    def _profile(self) -> StructuralProfile:
        return interpret_estate_structure(
            self.catalogue,
            grains=self.grains,
            relationships=self.relationships,
            dependencies=self.dependencies,
        )

    def test_reconcile_and_roundtrip(self) -> None:
        report = self._profile()
        restored = StructuralProfile.model_validate_json(report.model_dump_json())
        validate_structural_profile(self.catalogue, restored)
        self.assertEqual(report, restored)
        self.assertEqual(report.relationship_contexts, restored.relationship_contexts)
        self.assertEqual(
            report,
            interpret_estate_structure(
                self.catalogue,
                grains=self.grains[::-1],
                relationships=self.relationships,
                dependencies=self.dependencies[::-1],
            ),
        )
        matches = [
            context
            for context in report.relationship_contexts
            if context.measurement.mapping.source_dataset == "example.children"
            and context.measurement.mapping.target_dataset == "example.parents"
            and context.measurement.mapping.pairs == (ColumnPair(source="id", target="id"),)
        ]
        self.assertEqual(len(matches), 1)
        self.assertEqual(matches[0].source_coverage, "FULL_ELIGIBLE_ONLY")
        self.assertEqual(matches[0].matched_multiplicity, "REPEATED_MATCHED_SOURCE")

    def test_mutual_determination_is_not_unique_key(self) -> None:
        self.assertIn(("code", "label"), bidirectional_singleton_dependencies(self.dependencies[0]))
        self.assertNotIn(
            ("code",), tuple(item.column_names for item in self.grains[0].minimal_keys)
        )
        statuses = {dependency_disposition(item) for item in self.dependencies[0].measurements}
        self.assertIn("COMPLETE_NONVACUOUS_HOLD", statuses)
        self.assertIn("VIOLATED", statuses)
        self.assertIn("INCOMPLETE", statuses)

    def test_wider_dependency_selection_preserves_overlap(self) -> None:
        wider = self._dependencies(self.keys[0], 2)
        self.assertEqual(prefer_wider_dependency_result(self.dependencies[0], wider), wider)
        with self.assertRaisesRegex(ValueError, "same scope"):
            prefer_wider_dependency_result(self.dependencies[1], wider)
        with self.assertRaisesRegex(ValueError, "wider policy"):
            prefer_wider_dependency_result(self.dependencies[0], self.dependencies[0])

    def test_overlapping_dependency_counts_cannot_change(self) -> None:
        wider = self._dependencies(self.keys[0], 2)
        doc = wider.model_dump(mode="json")
        measurement = next(
            item
            for item in doc["measurements"]
            if item["request"]["determinant_columns"] == ["code"]
            and item["request"]["dependent_column"] == "label"
        )
        measurement["counts"]["distinct_combined_tuple_count"] = 3
        measurement["counts"]["violating_group_count"] = 1
        measurement["counts"]["violating_row_count"] = 3
        altered = FunctionalDependencyDiscoveryResult.model_validate(doc)
        with self.assertRaisesRegex(ValueError, "overlapping dependency evidence differs"):
            prefer_wider_dependency_result(self.dependencies[0], altered)

    def test_complete_dependency_reconciles_combined_key_counts(self) -> None:
        doc = self._profile().model_dump(mode="json")
        measurement = next(
            item
            for item in doc["dependencies"][0]["measurements"]
            if item["request"]["determinant_columns"] == ["code"]
            and item["request"]["dependent_column"] == "label"
        )
        measurement["counts"]["distinct_combined_tuple_count"] = 3
        measurement["counts"]["violating_group_count"] = 1
        measurement["counts"]["violating_row_count"] = 3
        with self.assertRaisesRegex(ValidationError, "combined tuple differs"):
            StructuralProfile.model_validate(doc)

    def test_complete_dependency_reconciles_determinant_counts(self) -> None:
        doc = self._profile().model_dump(mode="json")
        measurement = next(
            item
            for item in doc["dependencies"][0]["measurements"]
            if item["request"]["determinant_columns"] == ["code"]
            and item["request"]["dependent_column"] == "label"
        )
        measurement["counts"]["distinct_determinant_count"] = 1
        measurement["counts"]["distinct_combined_tuple_count"] = 1
        with self.assertRaisesRegex(ValidationError, "determinant differs"):
            StructuralProfile.model_validate(doc)

    def test_vacuous_complete_hold_is_not_informative(self) -> None:
        item = profile_functional_dependency(
            self.catalogue,
            estate_directory=self.estate,
            request=FunctionalDependencyRequest(
                qualified_name="example.children",
                determinant_columns=("row_id",),
                dependent_column="code",
            ),
        )
        self.assertEqual(dependency_disposition(item), "COMPLETE_VACUOUS_HOLD")

    def test_relationship_counts_cannot_contradict_key_measurement(self) -> None:
        counts = KeyCounts(
            row_count=4,
            missing_row_count=0,
            null_row_count=0,
            physical_mismatch_row_count=0,
            eligible_row_count=4,
            distinct_tuple_count=4,
            duplicate_group_count=0,
        )
        with self.assertRaisesRegex(ValueError, "measured key evidence"):
            _reconcile_source_key(self.keys[0], ("code",), counts)

        with self.assertRaisesRegex(ValueError, "key pruning evidence"):
            _reconcile_source_key(self.keys[0], ("id", "row_id"), counts)

        nonunique = KeyCounts(
            row_count=4,
            missing_row_count=0,
            null_row_count=0,
            physical_mismatch_row_count=0,
            eligible_row_count=4,
            distinct_tuple_count=2,
            duplicate_group_count=1,
        )
        with self.assertRaisesRegex(ValueError, "key pruning evidence"):
            _reconcile_source_key(self.keys[0], ("code", "row_id"), nonunique)

    def test_cardinality_pruning_reconciliation(self) -> None:
        search = self.keys[0]
        names = ("code", "constant")
        self.assertIn(
            (names, "CARDINALITY_UPPER_BOUND"),
            {(item.column_names, item.reason) for item in search.pruned},
        )
        counts = KeyCounts(
            row_count=4,
            missing_row_count=0,
            null_row_count=0,
            physical_mismatch_row_count=0,
            eligible_row_count=4,
            distinct_tuple_count=2,
            duplicate_group_count=1,
        )
        _reconcile_source_key(search, names, counts)
        _reconcile_source_key(search, ("code", "constant", "label"), counts)
        unique = KeyCounts(
            row_count=4,
            missing_row_count=0,
            null_row_count=0,
            physical_mismatch_row_count=0,
            eligible_row_count=4,
            distinct_tuple_count=4,
            duplicate_group_count=0,
        )
        with self.assertRaisesRegex(ValueError, "key pruning evidence"):
            _reconcile_source_key(search, names, unique)

    def test_empty_population_pruning_and_dependency_dispositions(self) -> None:
        with TemporaryDirectory() as temporary:
            estate = Path(temporary) / "sim_empty"
            catalogue = _catalogue(estate, {"children": ()})
            key = _keys(catalogue, estate, catalogue.payload.datasets[0])
            counts = key.profile.assessments[0].counts
            _reconcile_source_key(key, ("code", "id"), counts)
            empty = profile_functional_dependency(
                catalogue,
                estate_directory=estate,
                request=FunctionalDependencyRequest(
                    qualified_name="example.children",
                    determinant_columns=("id",),
                    dependent_column="code",
                ),
            )
            self.assertEqual(dependency_disposition(empty), "EMPTY_POPULATION")

            rows: tuple[Row, ...] = ({"row_id": "one", "id": None, "code": "A"},)
            catalogue = _catalogue(estate, {"children": rows})
            no_eligible = profile_functional_dependency(
                catalogue,
                estate_directory=estate,
                request=empty.request,
            )
            self.assertEqual(dependency_disposition(no_eligible), "NO_ELIGIBLE_ROWS")

    def test_partial_estate_scope_is_not_a_complete_structural_profile(self) -> None:
        plan = plan_relationship_candidates(
            self.catalogue,
            source_datasets=self.names[:1],
            target_profiles=self.keys[:1],
        )
        relationships = execute_relationship_plan(
            self.catalogue, estate_directory=self.estate, plan=plan
        )
        with self.assertRaisesRegex(ValueError, "complete catalogue"):
            interpret_estate_structure(
                self.catalogue,
                grains=self.grains[:1],
                relationships=relationships,
                dependencies=self.dependencies[:1],
            )

    def test_same_snapshot_different_key_evidence_is_rejected(self) -> None:
        doc = self._profile().model_dump(mode="json")
        doc["grains"][0]["key_search"]["profile"]["presence"]["engine_version"] = "other"
        with self.assertRaisesRegex(ValidationError, "same key search"):
            StructuralProfile.model_validate(doc)

    def test_changed_relationship_scope_rejected_by_catalogue(self) -> None:
        doc = self._profile().model_dump(mode="json")
        doc["relationships"]["plan"]["sources"][0]["declared_fields"].append("zz_unobserved")
        altered = StructuralProfile.model_validate(doc)
        with self.assertRaisesRegex(ValueError, "relationship plan differs"):
            validate_structural_profile(self.catalogue, altered)

    def test_missing_dataset_evidence_is_rejected(self) -> None:
        with self.assertRaisesRegex(ValidationError, "same dataset scope"):
            interpret_estate_structure(
                self.catalogue,
                grains=self.grains,
                relationships=self.relationships,
                dependencies=self.dependencies[:1],
            )
        with self.assertRaisesRegex(ValidationError, "unique and canonical"):
            StructuralProfile(
                grains=(self.grains[0], self.grains[0]),
                relationships=self.relationships,
                dependencies=self.dependencies,
            )

    def test_changed_key_search_snapshot_rejected(self) -> None:
        doc = self._profile().model_dump(mode="json")
        doc["grains"][0]["key_search"]["profile"]["presence"]["source_sha256"] = "d" * 64
        with self.assertRaisesRegex(ValidationError, "snapshots differ"):
            StructuralProfile.model_validate(doc)

    def test_changed_grain_definition_rejected_by_catalogue(self) -> None:
        doc = self._profile().model_dump(mode="json")
        doc["grains"][0]["definition"]["grain"] = "Different business meaning"
        altered = StructuralProfile.model_validate(doc)
        with self.assertRaisesRegex(ValueError, "definition"):
            validate_structural_profile(self.catalogue, altered)


if __name__ == "__main__":
    unittest.main()
