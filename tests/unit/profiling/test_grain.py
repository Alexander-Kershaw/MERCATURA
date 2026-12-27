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
from mercatura.profiling.grain import (
    GrainHypothesis,
    GrainHypothesisAssessment,
    GrainProfile,
    interpret_dataset_grain,
    validate_grain_profile,
)
from mercatura.profiling.key_engine import (
    KeyScanLimits,
    _scan_single_column_keys,
    plan_single_column_keys,
)
from mercatura.profiling.key_schema import KeyDiscoveryPolicy, KeyDiscoveryProfile, KeyEvidence
from mercatura.profiling.key_search import (
    KeySearchProfile,
    PrunedKeySet,
    _complete_search,
    _measure_composite,
)
from mercatura.profiling.model import DatasetProfile, FieldPresenceProfile


@dataclass(frozen=True)
class Record:
    id: str
    group: str
    code: int
    alternate: int
    nullable: str | None
    absent: str
    unsupported: bool
    constant: str


@dataclass(frozen=True)
class BooleanRecord:
    flag: bool


Row = dict[str, object]
_ROWS: tuple[Row, ...] = (
    {
        "id": "a",
        "group": "A",
        "code": 1,
        "alternate": 1,
        "nullable": "north",
        "constant": "C",
        "undeclared": 3,
    },
    {
        "id": "b",
        "group": "A",
        "code": 2,
        "alternate": 1,
        "nullable": None,
        "constant": "C",
        "undeclared": 3,
    },
    {
        "id": "c",
        "group": "B",
        "code": 1,
        "alternate": 2,
        "nullable": "south",
        "constant": "C",
        "undeclared": 3,
    },
    {
        "id": "d",
        "group": "B",
        "code": 2,
        "alternate": 2,
        "nullable": "south",
        "constant": "C",
        "undeclared": 3,
    },
)
_NAME = "example.records"


def _catalogue(
    estate: Path, rows: tuple[Row, ...], *, model: type[object] = Record
) -> DiscoveryCatalogue:
    path = estate / "data" / "records.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    definition = DatasetDefinition(
        dataset_name="records",
        source_system="example",
        model_name=model.__name__,
        grain="One example record",
        visibility="source",
    )
    declared = inspect_declared_schema(definition, model)
    observed = inspect_jsonl(definition, path)
    dataset = CatalogueDataset(
        definition=definition,
        manifest_row_count=len(rows),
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
    return DiscoveryCatalogue(
        catalogue_id=fingerprint_model(payload),
        created_at=datetime.now(UTC),
        payload=payload,
    )


def _key_profile(
    catalogue: DiscoveryCatalogue, estate: Path, *, width: int = 2
) -> KeySearchProfile:
    dataset = catalogue.payload.get_dataset(_NAME)
    policy = KeyDiscoveryPolicy(max_key_width=width)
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


def _hypothesis(*columns: str) -> GrainHypothesis:
    return GrainHypothesis(columns=tuple(sorted(columns)), rationale="Review row identity")


class TestGrainInterpretation(unittest.TestCase):
    def setUp(self) -> None:
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.estate = Path(temporary.name) / "sim_grain"
        self.catalogue = _catalogue(self.estate, _ROWS)
        self.search = _key_profile(self.catalogue, self.estate)

    def _interpret(self, *hypotheses: GrainHypothesis) -> GrainProfile:
        return interpret_dataset_grain(
            self.catalogue, qualified_name=_NAME, key_search=self.search, hypotheses=hypotheses
        )

    def test_declared_grain_and_all_minimal_candidates_preserved(self) -> None:
        report = self._interpret()
        self.assertEqual(report.definition.grain, "One example record")
        self.assertEqual(report.key_search, self.search)
        self.assertEqual(report.key_search_id, fingerprint_model(self.search))
        self.assertEqual(report.status, "MULTIPLE_OBSERVED_MINIMAL_KEYS")
        self.assertEqual(
            tuple(item.column_names for item in report.minimal_keys),
            (("id",), ("alternate", "code"), ("code", "group")),
        )
        self.assertEqual(report.assessments, ())

    def test_exact_measurements_and_pruning_have_different_bases(self) -> None:
        report = self._interpret(
            _hypothesis("id"),
            _hypothesis("group", "code"),
            _hypothesis("code"),
            _hypothesis("nullable"),
            _hypothesis("id", "group"),
            _hypothesis("constant", "group"),
            _hypothesis("id", "nullable"),
        )
        expected = {
            ("id",): ("OBSERVED_UNIQUE", "EXACT_MEASUREMENT"),
            ("code", "group"): ("OBSERVED_UNIQUE", "EXACT_MEASUREMENT"),
            ("code",): ("DUPLICATE", "EXACT_MEASUREMENT"),
            ("nullable",): ("DUPLICATE", "EXACT_MEASUREMENT"),
            ("group", "id"): ("PROVEN_NONMINIMAL_UNIQUE", "SEARCH_PRUNING"),
            ("constant", "group"): ("PROVEN_DUPLICATE_BY_BOUND", "SEARCH_PRUNING"),
            ("id", "nullable"): ("PROVEN_INCOMPLETE", "SEARCH_PRUNING"),
        }
        self.assertEqual(
            {item.hypothesis.columns: (item.status, item.basis) for item in report.assessments},
            expected,
        )
        for item in report.assessments:
            if item.basis == "EXACT_MEASUREMENT":
                self.assertIsInstance(item.evidence, KeyEvidence)
            else:
                self.assertIsInstance(item.evidence, PrunedKeySet)
                self.assertNotIn("counts", item.model_dump(mode="json")["evidence"])

    def test_outside_scope_is_not_negative_evidence(self) -> None:
        report = self._interpret(
            _hypothesis("unsupported"),
            _hypothesis("id", "code", "group"),
            _hypothesis("id", "group", "unsupported"),
        )
        self.assertEqual(
            {item.hypothesis.columns: item.status for item in report.assessments},
            {
                ("unsupported",): "UNASSESSED_UNSUPPORTED_DECLARATION",
                ("code", "group", "id"): "UNASSESSED_OUTSIDE_SEARCH_WIDTH",
                ("group", "id", "unsupported"): "UNASSESSED_UNSUPPORTED_DECLARATION",
            },
        )
        self.assertTrue(all(item.basis == "OUTSIDE_SCOPE" for item in report.assessments))

    def test_undeclared_and_unknown_fields_fail_closed(self) -> None:
        for name in ("typo", "undeclared"):
            with (
                self.subTest(name=name),
                self.assertRaisesRegex(ValidationError, "declared schema"),
            ):
                self._interpret(_hypothesis(name))

    def test_empty_population_is_not_a_key(self) -> None:
        catalogue = _catalogue(self.estate, ())
        search = _key_profile(catalogue, self.estate)
        report = interpret_dataset_grain(
            catalogue,
            qualified_name=_NAME,
            key_search=search,
            hypotheses=(_hypothesis("id"), _hypothesis("code", "group")),
        )
        self.assertEqual(report.status, "EMPTY_POPULATION")
        self.assertEqual(report.minimal_keys, ())
        self.assertEqual(
            [(item.status, item.basis) for item in report.assessments],
            [("EMPTY_POPULATION", "EXACT_MEASUREMENT"), ("EMPTY_POPULATION", "SEARCH_PRUNING")],
        )

    def test_one_and_no_observed_key_are_scope_specific(self) -> None:
        singletons = _key_profile(self.catalogue, self.estate, width=1)
        report = interpret_dataset_grain(
            self.catalogue, qualified_name=_NAME, key_search=singletons
        )
        self.assertEqual(report.status, "ONE_OBSERVED_MINIMAL_KEY")
        rows: tuple[Row, ...] = (
            {"group": "A", "id": "same"},
            {"group": "A", "id": "same"},
        )
        catalogue = _catalogue(self.estate, rows)
        report = interpret_dataset_grain(
            catalogue, qualified_name=_NAME, key_search=_key_profile(catalogue, self.estate)
        )
        self.assertEqual(report.status, "NO_OBSERVED_MINIMAL_KEY")
        self.assertEqual(report.minimal_keys, ())

    def test_incomplete_singleton_with_no_duplicate_is_not_unique(self) -> None:
        report = self._interpret(_hypothesis("absent"))
        self.assertEqual(report.assessments[0].status, "INCOMPLETE")
        self.assertEqual(report.assessments[0].basis, "EXACT_MEASUREMENT")

    def test_round_trip_and_canonical_order(self) -> None:
        a, b = _hypothesis("id"), _hypothesis("code", "group")
        report = self._interpret(b, a)
        self.assertEqual(report, self._interpret(a, b))
        restored = GrainProfile.model_validate_json(report.model_dump_json())
        validate_grain_profile(self.catalogue, restored)
        self.assertEqual(report, restored)
        self.assertEqual(report.assessments, restored.assessments)
        self.assertEqual(report.key_search_id, restored.key_search_id)

    def test_noncanonical_and_duplicate_hypotheses_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            GrainHypothesis(columns=("id", "code"), rationale="Incorrect ordering")
        with self.assertRaises(ValidationError):
            _hypothesis("id", "id")
        with self.assertRaisesRegex(ValidationError, "unique"):
            self._interpret(_hypothesis("id"), _hypothesis("id"))

    def test_catalogue_mismatch_and_declared_grain_tampering(self) -> None:
        report = self._interpret()
        modified = report.model_dump(mode="json")
        modified["definition"]["grain"] = "One order, not one record"
        forged = GrainProfile.model_validate(modified)
        with self.assertRaisesRegex(ValueError, "definition"):
            validate_grain_profile(self.catalogue, forged)
        catalogue = _catalogue(self.estate, _ROWS[:-1])
        with self.assertRaisesRegex(ValueError, "snapshot"):
            validate_grain_profile(catalogue, report)
        with self.assertRaises(KeyError):
            interpret_dataset_grain(
                self.catalogue, qualified_name="example.unknown", key_search=self.search
            )

    def test_definition_identity_must_match_search(self) -> None:
        document = self._interpret().model_dump(mode="json")
        document["definition"]["dataset_name"] = "other"
        with self.assertRaisesRegex(ValidationError, "definition differs"):
            GrainProfile.model_validate(document)

    def test_scope_kind_mismatch_rejected(self) -> None:
        search = _key_profile(self.catalogue, self.estate, width=1)
        document = search.model_dump(mode="json")
        for column in document["supported_columns"]:
            if column["name"] == "group":
                column["kind"] = "integer"

        for assessment in document["profile"]["assessments"]:
            if assessment["columns"][0]["name"] == "group":
                assessment["columns"][0]["kind"] = "integer"

        altered = KeySearchProfile.model_validate(document)
        with self.assertRaisesRegex(ValueError, "field scope"):
            interpret_dataset_grain(self.catalogue, qualified_name=_NAME, key_search=altered)

    def test_evidence_must_refer_to_proposed_columns(self) -> None:
        measured = self.search.minimal_keys[0]
        with self.assertRaisesRegex(ValidationError, "column sets differ"):
            GrainHypothesisAssessment(hypothesis=_hypothesis("group"), evidence=measured)

    def test_catalogue_eligibility_reconciled_not_just_snapshot_id(self) -> None:
        search = _key_profile(self.catalogue, self.estate, width=1)
        document = search.model_dump(mode="json")
        assessment = next(
            item
            for item in document["profile"]["assessments"]
            if item["columns"][0]["name"] == "group"
        )
        assessment["counts"]["physical_mismatch_row_count"] = 1
        assessment["counts"]["eligible_row_count"] = 3
        assessment["counts"]["duplicate_group_count"] = 1
        altered = KeySearchProfile.model_validate(document)
        with self.assertRaisesRegex(ValueError, "singleton eligibility"):
            interpret_dataset_grain(self.catalogue, qualified_name=_NAME, key_search=altered)

    def test_no_supported_columns_is_distinct_from_failed_key_search(self) -> None:
        catalogue = _catalogue(self.estate, ({"flag": True},), model=BooleanRecord)
        search = _key_profile(catalogue, self.estate)
        report = interpret_dataset_grain(
            catalogue,
            qualified_name=_NAME,
            key_search=search,
            hypotheses=(_hypothesis("flag"),),
        )
        self.assertEqual(report.status, "NO_SUPPORTED_COLUMNS")
        self.assertEqual(report.assessments[0].status, "UNASSESSED_UNSUPPORTED_DECLARATION")

    def test_presence_marginals_reconciled_with_catalogue(self) -> None:
        search = _key_profile(self.catalogue, self.estate, width=1)
        document = search.model_dump(mode="json")
        field = next(
            item for item in document["profile"]["presence"]["fields"] if item["name"] == "group"
        )
        field["present_count"] = 3
        field["missing_count"] = 1
        assessment = next(
            item
            for item in document["profile"]["assessments"]
            if item["columns"][0]["name"] == "group"
        )
        assessment["counts"]["missing_row_count"] = 1
        assessment["counts"]["eligible_row_count"] = 3
        assessment["counts"]["duplicate_group_count"] = 1
        altered = KeySearchProfile.model_validate(document)
        with self.assertRaisesRegex(ValueError, "presence"):
            interpret_dataset_grain(self.catalogue, qualified_name=_NAME, key_search=altered)


if __name__ == "__main__":
    unittest.main()
