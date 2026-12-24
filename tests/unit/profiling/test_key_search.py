import json
import unittest
from dataclasses import dataclass
from datetime import UTC, datetime
from itertools import product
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
from mercatura.discovery.observed import inspect_jsonl
from mercatura.profiling.key_engine import (
    KeyScanLimits,
    KeyScanResourceLimitError,
    _scan_single_column_keys,
    plan_single_column_keys,
)
from mercatura.profiling.key_schema import KeyColumn, KeyDiscoveryPolicy, KeyDiscoveryProfile
from mercatura.profiling.key_search import (
    KeySearchProfile,
    _check_scope_size,
    _complete_search,
    _measure_composite,
    _typed_component,
    profile_candidate_keys,
)
from mercatura.profiling.model import DatasetProfile, FieldPresenceProfile, ProfilingPolicy


@dataclass(frozen=True)
class SearchRecord:
    a: str
    b: int
    c: int
    alias_a: str
    constant: str
    incomplete: str | None
    identifier: str
    nested: list[int]


def _cube() -> tuple[dict[str, object], ...]:
    return tuple(
        {
            "a": a,
            "b": b,
            "c": c,
            "alias_a": a,
            "constant": "all",
            "incomplete": None if index == 0 else "shared",
            "identifier": f"row-{index}",
            "nested": [],
            "undeclared": True,
        }
        for index, (a, b, c) in enumerate(product(("x", "y"), (0, 1), (0, 1)))
    )


def _catalogue(
    estate: Path, records: tuple[dict[str, object], ...]
) -> tuple[DiscoveryCatalogue, Path]:
    path = estate / "data" / "records.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(item) + "\n" for item in records), encoding="utf-8")
    definition = DatasetDefinition(
        dataset_name="records",
        source_system="example",
        model_name="SearchRecord",
        grain="One example record",
        visibility="source",
    )
    declared = inspect_declared_schema(definition, SearchRecord)
    observed = inspect_jsonl(definition, path)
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
        path,
    )


def _presence(catalogue: DiscoveryCatalogue, policy: ProfilingPolicy) -> DatasetProfile:
    dataset = catalogue.payload.datasets[0]
    observed = {item.name: item for item in dataset.observed.fields}
    names = sorted(set(observed) | {item.name for item in dataset.declared.fields})
    rows = dataset.observed.row_count
    fields: list[FieldPresenceProfile] = []
    for name in names:
        field = observed.get(name)
        present = field.present_count if field is not None else 0
        nulls = field.null_count if field is not None else 0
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
        policy=policy,
        row_count=rows,
        fields=tuple(fields),
    )


class TestCandidateSearch(unittest.TestCase):
    def setUp(self) -> None:
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.estate = Path(temporary.name) / "sim_search"
        self.catalogue, self.path = _catalogue(self.estate, _cube())
        self.dataset = self.catalogue.payload.datasets[0]

    def _singletons(self, policy: KeyDiscoveryPolicy) -> KeyDiscoveryProfile:
        presence = _presence(self.catalogue, policy.presence_policy)
        plan = plan_single_column_keys(self.dataset, policy=policy)
        return KeyDiscoveryProfile(
            policy=policy,
            presence=presence,
            assessments=_scan_single_column_keys(
                self.dataset, self.path, presence, plan, KeyScanLimits()
            ),
        )

    def _search(self, policy: KeyDiscoveryPolicy) -> KeySearchProfile:
        singletons = self._singletons(policy)
        plan = plan_single_column_keys(self.dataset, policy=policy)
        return _complete_search(
            singletons,
            plan,
            lambda columns: _measure_composite(
                self.dataset, self.path, singletons.presence, columns, KeyScanLimits()
            ),
        )

    def test_width_three_finds_minimal_triples_after_pruning_pairs(self) -> None:
        result = self._search(KeyDiscoveryPolicy(max_key_width=3))
        self.assertEqual(
            tuple(item.column_names for item in result.minimal_keys),
            (("identifier",), ("a", "b", "c"), ("alias_a", "b", "c")),
        )
        reasons = {item.column_names: item.reason for item in result.pruned}
        self.assertEqual(reasons[("a", "b")], "CARDINALITY_UPPER_BOUND")
        self.assertEqual(reasons[("a", "identifier")], "UNIQUE_PROPER_SUBSET")
        self.assertEqual(reasons[("a", "incomplete")], "INCOMPLETE_SINGLETON")
        self.assertEqual(result.search_set_count, 63)
        # The alias pair may look promising from marginals, but the cube proves otherwise.
        assessed = {item.column_names: item.counts for item in result.profile.assessments}
        self.assertEqual(assessed[("a", "alias_a", "b")].status, "DUPLICATE")
        self.assertEqual(assessed[("a", "alias_a", "b")].distinct_tuple_count, 4)
        self.assertEqual(assessed[("a", "alias_a", "b")].duplicate_group_count, 4)
        self.assertEqual(
            {item.name: item.reason for item in result.skipped_fields},
            {"nested": "UNSUPPORTED_DECLARATION", "undeclared": "UNDECLARED"},
        )
        self.assertEqual(KeySearchProfile.model_validate_json(result.model_dump_json()), result)

    def test_width_bound_is_not_full_unrestricted_search(self) -> None:
        for width, expected in ((1, 7), (2, 28)):
            with self.subTest(width=width):
                result = self._search(KeyDiscoveryPolicy(max_key_width=width))
                self.assertEqual(result.search_set_count, expected)
                self.assertEqual(
                    tuple(item.column_names for item in result.minimal_keys), (("identifier",),)
                )

    def test_proper_unique_pair_prunes_triple(self) -> None:
        catalogue, path = _catalogue(self.estate, _cube()[:4])
        self.catalogue, self.path = catalogue, path
        self.dataset = catalogue.payload.datasets[0]
        result = self._search(KeyDiscoveryPolicy(max_key_width=3))
        self.assertEqual(
            tuple(item.column_names for item in result.minimal_keys),
            (("identifier",), ("b", "c")),
        )
        reason = {item.column_names: item.reason for item in result.pruned}
        self.assertEqual(reason[("a", "b", "c")], "UNIQUE_PROPER_SUBSET")

    def test_empty_snapshot_has_no_minimal_key(self) -> None:
        self.catalogue, self.path = _catalogue(self.estate, ())
        self.dataset = self.catalogue.payload.datasets[0]
        result = self._search(KeyDiscoveryPolicy(max_key_width=3))
        self.assertEqual(result.minimal_keys, ())
        self.assertEqual(len(result.profile.assessments), 7)
        self.assertEqual({item.reason for item in result.pruned}, {"EMPTY_POPULATION"})

    def test_assessment_budget_fails_closed(self) -> None:
        with self.assertRaisesRegex(KeyScanResourceLimitError, "assessment budget"):
            self._search(KeyDiscoveryPolicy(max_key_width=3, max_assessments=7))

    def test_scope_limit_counts_all_sets_including_pruned(self) -> None:
        _check_scope_size(7, 3)
        with self.assertRaisesRegex(KeyScanResourceLimitError, "combination limit"):
            _check_scope_size(100, 3)

    def test_manifest_rejects_missing_or_forged_pruning(self) -> None:
        result = self._search(KeyDiscoveryPolicy(max_key_width=3))
        payload = result.model_dump(mode="json")
        for pruned in (
            payload["pruned"][:-1],
            [dict(payload["pruned"][0], reason="EMPTY_POPULATION"), *payload["pruned"][1:]],
        ):
            with (
                self.subTest(pruned=pruned),
                self.assertRaisesRegex(ValidationError, "manifest differs"),
            ):
                KeySearchProfile.model_validate(dict(payload, pruned=pruned))

    def test_manifest_rejects_missing_assessment_and_scope(self) -> None:
        result = self._search(KeyDiscoveryPolicy(max_key_width=3))
        payload = result.model_dump(mode="json")
        profile = payload["profile"]
        for assessments, error in (
            (profile["assessments"][:-1], "omitted"),
            (profile["assessments"][1:], "every supported singleton"),
        ):
            with self.subTest(error=error), self.assertRaisesRegex(ValidationError, error):
                KeySearchProfile.model_validate(
                    dict(payload, profile=dict(profile, assessments=assessments))
                )

        with self.assertRaisesRegex(ValidationError, "partition"):
            KeySearchProfile.model_validate(dict(payload, skipped_fields=[]))

    def test_manifest_rejects_noncanonical_scope_and_measured_pruned_set(self) -> None:
        result = self._search(KeyDiscoveryPolicy(max_key_width=3))
        payload = result.model_dump(mode="json")
        with self.assertRaisesRegex(ValidationError, "canonical"):
            KeySearchProfile.model_validate(
                dict(payload, supported_columns=list(reversed(payload["supported_columns"])))
            )

        source = next(
            item
            for item in payload["profile"]["assessments"]
            if [column["name"] for column in item["columns"]] == ["identifier"]
        )

        columns = [
            item for item in payload["supported_columns"] if item["name"] in ("a", "identifier")
        ]
        pair = dict(source, columns=columns)
        assessments = [*payload["profile"]["assessments"], pair]
        assessments.sort(
            key=lambda item: (
                len(item["columns"]),
                tuple(column["name"] for column in item["columns"]),
            )
        )
        with self.assertRaisesRegex(ValidationError, "must be pruned"):
            KeySearchProfile.model_validate(
                dict(payload, profile=dict(payload["profile"], assessments=assessments))
            )

        with patch("mercatura.profiling.key_search.MAX_SEARCH_SETS", 1):
            with self.assertRaisesRegex(ValidationError, "combination limit"):
                KeySearchProfile.model_validate(payload)

    def test_reject_composite_cardinality_below_projection(self) -> None:
        result = self._search(KeyDiscoveryPolicy(max_key_width=3))
        payload = result.model_dump(mode="json")
        assessments = payload["profile"]["assessments"]

        for item in assessments:
            if [column["name"] for column in item["columns"]] == ["a", "alias_a", "b"]:
                item["counts"]["distinct_tuple_count"] = 1
                item["counts"]["duplicate_group_count"] = 1
        with self.assertRaisesRegex(ValidationError, "projection bounds"):
            KeySearchProfile.model_validate(payload)

    def test_reject_wrong_composite_measurement(self) -> None:
        policy = KeyDiscoveryPolicy(max_key_width=3)
        singletons = self._singletons(policy)
        with self.assertRaisesRegex(ValueError, "different column set"):
            _complete_search(
                singletons,
                plan_single_column_keys(self.dataset, policy=policy),
                lambda _: singletons.assessments[0],
            )

    def test_group_measurement_preserves_typed_tuple_identity(self) -> None:
        presence = _presence(self.catalogue, ProfilingPolicy())
        columns = (
            KeyColumn(name="a", kind="string"),
            KeyColumn(name="b", kind="integer"),
        )
        evidence = _measure_composite(self.dataset, self.path, presence, columns, KeyScanLimits())
        self.assertEqual(evidence.counts.distinct_tuple_count, 4)
        self.assertEqual(evidence.counts.duplicate_group_count, 4)
        self.assertEqual(evidence.counts.duplicate_row_count, 8)

    def test_group_measurement_limits_and_source_integrity(self) -> None:
        presence = _presence(self.catalogue, ProfilingPolicy())
        columns = (KeyColumn(name="a", kind="string"), KeyColumn(name="b", kind="integer"))
        for limits, error in (
            (KeyScanLimits(max_distinct_values=1), "distinct entry"),
            (KeyScanLimits(max_key_object_bytes=1), "key object byte"),
        ):
            with (
                self.subTest(error=error),
                self.assertRaisesRegex(KeyScanResourceLimitError, error),
            ):
                _measure_composite(self.dataset, self.path, presence, columns, limits)

        with patch("mercatura.profiling.key_search.MAX_JSONL_RECORD_BYTES", 8):
            with self.assertRaisesRegex(KeyScanResourceLimitError, "record exceeds"):
                _measure_composite(self.dataset, self.path, presence, columns, KeyScanLimits())

        original = self.path.read_bytes()
        self.path.write_bytes(original.replace(b'"a": "x"', b'"a": "z"'))
        with self.assertRaisesRegex(ValueError, "fingerprint mismatch"):
            _measure_composite(self.dataset, self.path, presence, columns, KeyScanLimits())

        self.path.write_bytes(original.replace(b'"a": "x"', b'"a": null'))
        with self.assertRaisesRegex(ValueError, "ineligible"):
            _measure_composite(self.dataset, self.path, presence, columns, KeyScanLimits())

    def test_typed_components_do_not_coerce_values(self) -> None:
        integer = KeyColumn(name="a", kind="integer")
        string = KeyColumn(name="a", kind="string")
        self.assertEqual(_typed_component(2**80, integer), 2**80)
        self.assertEqual(_typed_component(" x", string), " x")
        for value in (None, "1", True, 1.0, []):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "ineligible"):
                _typed_component(value, integer)

    def test_forged_row_count_rejected_after_scan(self) -> None:
        presence = _presence(self.catalogue, ProfilingPolicy()).model_copy(update={"row_count": 9})
        columns = (KeyColumn(name="a", kind="string"), KeyColumn(name="b", kind="integer"))
        with self.assertRaisesRegex(ValueError, "row count"):
            _measure_composite(self.dataset, self.path, presence, columns, KeyScanLimits())


class TestCandidateSearchIntegration(unittest.TestCase):
    def test_public_api_composes_real_presence_and_tuple_measurement(self) -> None:
        with TemporaryDirectory() as temporary:
            estate = Path(temporary) / "sim_search"
            catalogue, _ = _catalogue(estate, _cube())
            result = profile_candidate_keys(
                catalogue,
                estate_directory=estate,
                qualified_name="example.records",
                policy=KeyDiscoveryPolicy(max_key_width=3),
            )
            self.assertEqual(
                tuple(item.column_names for item in result.minimal_keys),
                (("identifier",), ("a", "b", "c"), ("alias_a", "b", "c")),
            )
            self.assertEqual(result.profile.presence.engine, "duckdb")
            self.assertEqual(result.profile.presence.catalogue_id, catalogue.catalogue_id)

    def test_public_defaults_respect_width_two(self) -> None:
        with TemporaryDirectory() as temporary:
            estate = Path(temporary) / "sim_search"
            catalogue, _ = _catalogue(estate, _cube())
            result = profile_candidate_keys(
                catalogue, estate_directory=estate, qualified_name="example.records"
            )
            self.assertEqual(result.search_set_count, 28)
            self.assertEqual(
                tuple(item.column_names for item in result.minimal_keys), (("identifier",),)
            )
