import json
import unittest
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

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
from mercatura.discovery.observed import ObservedSchemaError, inspect_jsonl
from mercatura.discovery.observed_schema import ObservedTypeCount
from mercatura.profiling.key_engine import KeyScanLimits, KeyScanResourceLimitError
from mercatura.profiling.key_schema import KeyColumn, KeyCounts
from mercatura.profiling.relationship_engine import (
    _RelationshipBudget,
    _scan_population,
    _snapshot,
    profile_relationship,
)
from mercatura.profiling.relationship_schema import (
    ColumnPair,
    RelationshipMapping,
    RelationshipProfile,
)


@dataclass(frozen=True)
class ParentRecord:
    code: str
    tenant: int
    parent_code: str | None
    ignored: bool


@dataclass(frozen=True)
class ChildRecord:
    left: int | None
    right: str | None
    ignored: bool
    nested: list[int]


_PARENT: tuple[dict[str, object], ...] = (
    {"tenant": 1, "code": "A", "parent_code": None},
    {"tenant": 2, "code": "B", "parent_code": "A"},
    {"tenant": 3, "code": "C", "parent_code": "B"},
)
_CHILD: tuple[dict[str, object], ...] = (
    {"left": 1, "right": "A"},
    {"left": 1, "right": "A"},
    {"left": 2, "right": "B"},
    {"left": 1, "right": "B"},
    {"left": 1, "right": "B"},
    {"left": None, "right": "A"},
    {"right": None},
    {"left": True, "right": "A"},
    {"left": "1", "right": None},
    {"left": 1, "right": 1},
)
_MAPPING = RelationshipMapping(
    source_dataset="example.child",
    target_dataset="example.parent",
    pairs=(
        ColumnPair(source="left", target="tenant"),
        ColumnPair(source="right", target="code"),
    ),
)


def _dataset(
    estate: Path,
    name: str,
    model: type[object],
    rows: tuple[dict[str, object], ...],
) -> CatalogueDataset:
    path = estate / "data" / f"{name}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    definition = DatasetDefinition(
        dataset_name=name,
        source_system="example",
        model_name=model.__name__,
        grain=f"One {name} record",
        visibility="source",
    )
    declared = inspect_declared_schema(definition, model)
    observed = inspect_jsonl(definition, path)
    return CatalogueDataset(
        definition=definition,
        manifest_row_count=len(rows),
        declared=declared,
        observed=observed,
        comparison=compare_schemas(declared, observed),
    )


def _catalogue(
    estate: Path,
    source_rows: tuple[dict[str, object], ...] = _CHILD,
    target_rows: tuple[dict[str, object], ...] = _PARENT,
) -> DiscoveryCatalogue:
    payload = CataloguePayload(
        simulation_id=estate.name,
        generator_version="test",
        registry_sha256="a" * 64,
        manifest_sha256="b" * 64,
        datasets=(
            _dataset(estate, "child", ChildRecord, source_rows),
            _dataset(estate, "parent", ParentRecord, target_rows),
        ),
    )
    return DiscoveryCatalogue(
        catalogue_id=fingerprint_model(payload),
        created_at=datetime.now(UTC),
        payload=payload,
    )


class TestRelationshipEngine(unittest.TestCase):
    def setUp(self) -> None:
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.estate = Path(temporary.name) / "sim_relationship"
        self.catalogue = _catalogue(self.estate)

    def _profile(self, mapping: RelationshipMapping = _MAPPING) -> RelationshipProfile:
        return profile_relationship(self.catalogue, estate_directory=self.estate, mapping=mapping)

    def test_composite_mapping_preserves_position_and_counts(self) -> None:
        result = self._profile()
        self.assertEqual(result.component_kinds, ("integer", "string"))
        self.assertEqual(
            result.source_counts,
            KeyCounts(
                row_count=10,
                missing_row_count=1,
                null_row_count=2,
                physical_mismatch_row_count=2,
                eligible_row_count=5,
                distinct_tuple_count=3,
                duplicate_group_count=2,
            ),
        )
        self.assertEqual(result.target_counts.status, "OBSERVED_UNIQUE")
        self.assertEqual(result.target_counts.distinct_tuple_count, 3)
        self.assertEqual(result.matched_source_rows, 3)
        self.assertEqual(result.matched_distinct_tuples, 2)
        self.assertEqual(result.unmatched_source_rows, 2)
        self.assertEqual(result.unmatched_distinct_tuples, 1)
        self.assertEqual(result.unreferenced_target_tuples, 1)
        self.assertEqual(result.row_coverage, 0.6)
        self.assertEqual(result.distinct_coverage, 2 / 3)
        self.assertEqual(result.target_coverage, 2 / 3)
        self.assertEqual(result.coverage_status, "UNMATCHED_SOURCE_VALUES")
        self.assertEqual(RelationshipProfile.model_validate_json(result.model_dump_json()), result)
        self.assertEqual(result.source_snapshot.catalogue_id, self.catalogue.catalogue_id)
        self.assertNotIn('"groups"', result.model_dump_json())

    def test_repeated_source_references_are_not_orphans(self) -> None:
        self.catalogue = _catalogue(self.estate, _CHILD[:3])
        result = self._profile()
        self.assertEqual(result.coverage_status, "FULL_ELIGIBLE_COVERAGE")
        self.assertEqual(result.source_counts.status, "DUPLICATE")
        self.assertEqual(result.matched_source_rows, 3)
        self.assertEqual(result.matched_distinct_tuples, 2)
        self.assertEqual(result.unreferenced_target_tuples, 1)

    def test_target_duplicates_are_independent_of_full_coverage(self) -> None:
        self.catalogue = _catalogue(self.estate, _CHILD[:3], _PARENT + _PARENT[:1])
        result = self._profile()
        self.assertEqual(result.target_counts.status, "DUPLICATE")
        self.assertEqual(result.target_counts.duplicate_group_count, 1)
        self.assertEqual(result.coverage_status, "FULL_ELIGIBLE_COVERAGE")
        self.assertEqual(result.matched_source_rows, 3)

    def test_target_incomplete_despite_full_source_coverage(self) -> None:
        self.catalogue = _catalogue(
            self.estate, _CHILD[:3], (*_PARENT, {"tenant": 4, "code": None})
        )

        result = self._profile()
        self.assertEqual(result.target_counts.status, "INCOMPLETE")
        self.assertEqual(result.coverage_status, "FULL_ELIGIBLE_COVERAGE")

    def test_empty_and_ineligible_populations_do_not_claim_full_coverage(self) -> None:
        populations: tuple[tuple[dict[str, object], ...], ...] = (
            (),
            ({"left": None, "right": "A"},),
            ({"right": "A"},),
        )
        for rows in populations:
            with self.subTest(rows=rows):
                self.catalogue = _catalogue(estate=self.estate, source_rows=rows)
                result = self._profile()
                self.assertEqual(result.coverage_status, "NO_ELIGIBLE_SOURCE")
                self.assertIsNone(result.row_coverage)
                self.assertIsNone(result.distinct_coverage)
                self.assertEqual(result.target_coverage, 0)

        self.catalogue = _catalogue(self.estate, _CHILD[:3], ())
        result = self._profile()
        self.assertEqual(result.target_counts.status, "EMPTY_POPULATION")
        self.assertEqual(result.unmatched_source_rows, 3)
        self.assertIsNone(result.target_coverage)

    def test_full_eligible_coverage_does_not_hide_ineligible_rows(self) -> None:
        self.catalogue = _catalogue(self.estate, _CHILD[:3] + _CHILD[5:])
        result = self._profile()
        self.assertEqual(result.coverage_status, "FULL_ELIGIBLE_COVERAGE")
        self.assertEqual(result.source_counts.missing_row_count, 1)
        self.assertEqual(result.source_counts.null_row_count, 2)
        self.assertEqual(result.source_counts.physical_mismatch_row_count, 2)

    def test_self_reference_and_nonidentity_mapping(self) -> None:
        mapping = RelationshipMapping(
            source_dataset="example.parent",
            target_dataset="example.parent",
            pairs=(ColumnPair(source="parent_code", target="code"),),
        )
        result = self._profile(mapping)
        self.assertEqual(result.source_snapshot, result.target_snapshot)
        self.assertEqual(result.source_counts.null_row_count, 1)
        self.assertEqual(result.matched_source_rows, 2)
        self.assertEqual(result.target_counts.status, "OBSERVED_UNIQUE")

    def test_invalid_mappings_are_rejected(self) -> None:
        for pairs in (
            (ColumnPair(source="right", target="code"), ColumnPair(source="left", target="tenant")),
            (ColumnPair(source="left", target="code"), ColumnPair(source="left", target="tenant")),
            (ColumnPair(source="left", target="code"), ColumnPair(source="right", target="code")),
        ):
            with self.subTest(pairs=pairs), self.assertRaises(ValidationError):
                RelationshipMapping(
                    source_dataset="example.child", target_dataset="example.parent", pairs=pairs
                )
        with self.assertRaisesRegex(ValidationError, "identity mapping"):
            RelationshipMapping(
                source_dataset="example.parent",
                target_dataset="example.parent",
                pairs=(ColumnPair(source="code", target="code"),),
            )

    def test_domains_must_be_declared_supported_and_equal(self) -> None:
        for source, target, message in (
            ("left", "code", "domains differ"),
            ("nested", "code", "unsupported"),
        ):
            with self.subTest(source=source), self.assertRaisesRegex(ValueError, message):
                self._profile(
                    RelationshipMapping(
                        source_dataset="example.child",
                        target_dataset="example.parent",
                        pairs=(ColumnPair(source=source, target=target),),
                    )
                )
        with self.assertRaises(KeyError):
            self._profile(
                RelationshipMapping(
                    source_dataset="example.child",
                    target_dataset="example.parent",
                    pairs=(ColumnPair(source="undeclared", target="code"),),
                )
            )

    def test_resource_limits_charge_target_and_source_jointly(self) -> None:
        for limits, error in (
            (KeyScanLimits(max_distinct_values=4), "distinct entry"),
            (KeyScanLimits(max_key_object_bytes=1), "key object byte"),
        ):
            with (
                self.subTest(error=error),
                self.assertRaisesRegex(KeyScanResourceLimitError, error),
            ):
                profile_relationship(
                    self.catalogue, estate_directory=self.estate, mapping=_MAPPING, limits=limits
                )
        with patch("mercatura.profiling.relationship_engine.MAX_JSONL_RECORD_BYTES", 8):
            with self.assertRaisesRegex(KeyScanResourceLimitError, "record exceeds"):
                self._profile()

    def test_wrong_estate_and_same_size_changes_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "estate directory"):
            profile_relationship(
                self.catalogue, estate_directory=self.estate.parent, mapping=_MAPPING
            )
        for dataset, before, after in (
            ("parent", b'"code": "A"', b'"code": "Z"'),
            ("child", b'"right": "A"', b'"right": "Z"'),
        ):
            path = self.estate / "data" / f"{dataset}.jsonl"
            original = path.read_bytes()
            path.write_bytes(original.replace(before, after))
            with (
                self.subTest(dataset=dataset),
                self.assertRaisesRegex(ValueError, "fingerprint mismatch"),
            ):
                self._profile()
            path.write_bytes(original)

    def test_noncanonical_records_and_unknown_fields_rejected(self) -> None:
        path = self.estate / "data" / "child.jsonl"
        path.write_bytes(b'{"left": 1, "left": 2}\n')
        with self.assertRaises(ObservedSchemaError):
            self._profile()
        path.write_bytes(b'{"left": 1, "unknown": 2}\n')
        with self.assertRaisesRegex(ValueError, "outside catalogue"):
            self._profile()

    def test_component_marginals_and_row_count_reconciled(self) -> None:
        dataset = self.catalogue.payload.get_dataset("example.child")
        snapshot = _snapshot(self.catalogue, dataset)
        path = self.estate / "data" / "child.jsonl"
        columns = (KeyColumn(name="left", kind="integer"), KeyColumn(name="right", kind="string"))
        with self.assertRaisesRegex(ValueError, "row count"):
            _scan_population(
                dataset,
                snapshot.model_copy(update={"row_count": snapshot.row_count + 1}),
                path,
                columns,
                _RelationshipBudget(KeyScanLimits()),
            )

        observed = dataset.observed
        fields = tuple(
            item.model_copy(update={"type_counts": (ObservedTypeCount(kind="integer", count=1),)})
            if item.name == "left"
            else item
            for item in observed.fields
        )
        forged = dataset.model_copy(
            update={"observed": observed.model_copy(update={"fields": fields})}
        )
        with self.assertRaisesRegex(ValueError, "component evidence"):
            _scan_population(forged, snapshot, path, columns, _RelationshipBudget(KeyScanLimits()))

    def test_malformed_snapshot_fingerprint_rejected(self) -> None:
        dataset = self.catalogue.payload.get_dataset("example.child")
        forged = dataset.model_copy(
            update={"observed": dataset.observed.model_copy(update={"file_sha256": None})}
        )
        with self.assertRaisesRegex(ValueError, "fingerprint missing"):
            _snapshot(self.catalogue, forged)

    def test_validate_match_counts_and_partition_bounds(self) -> None:
        result = self._profile()
        payload = result.model_dump(mode="json")
        for update, message in (
            ({"matched_source_rows": 6}, "exceed"),
            ({"matched_distinct_tuples": 4}, "exceed"),
            ({"matched_source_rows": 1}, "do not reconcile"),
            ({"matched_source_rows": 5}, "do not reconcile"),
            ({"matched_distinct_tuples": 0}, "do not reconcile"),
            ({"matched_source_rows": 2}, "duplicate group bounds"),
            ({"component_kinds": ["string"]}, "width"),
            ({"source_snapshot": dict(payload["source_snapshot"], row_count=11)}, "row count"),
            (
                {"target_snapshot": dict(payload["target_snapshot"], catalogue_id="0" * 64)},
                "same catalogue",
            ),
            (
                {"target_snapshot": dict(payload["target_snapshot"], qualified_name="other")},
                "identity",
            ),
        ):
            with (
                self.subTest(message=message, update=update),
                self.assertRaisesRegex(ValidationError, message),
            ):
                RelationshipProfile.model_validate(dict(payload, **update))

    def test_equal_distinct_counts_do_not_imply_coverage(self) -> None:
        self.catalogue = _catalogue(
            self.estate,
            ({"left": 6, "right": "A"}, {"left": 7, "right": "B"}, {"left": 8, "right": "C"}),
        )
        result = self._profile()
        self.assertEqual(result.source_counts.distinct_tuple_count, 3)
        self.assertEqual(result.target_counts.distinct_tuple_count, 3)
        self.assertEqual(result.matched_distinct_tuples, 0)
        self.assertEqual(result.unmatched_source_rows, 3)

    def test_column_never_observed_has_explicit_missing_evidence(self) -> None:
        self.catalogue = _catalogue(self.estate, ({"left": 1}, {"left": 2}))
        result = self._profile()
        self.assertEqual(result.source_counts.missing_row_count, 2)
        self.assertEqual(result.coverage_status, "NO_ELIGIBLE_SOURCE")
