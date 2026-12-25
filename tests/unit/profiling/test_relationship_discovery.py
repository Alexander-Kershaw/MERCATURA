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
from mercatura.profiling.key_schema import KeyDiscoveryPolicy, KeyDiscoveryProfile
from mercatura.profiling.key_search import KeySearchProfile, _complete_search, _measure_composite
from mercatura.profiling.model import DatasetProfile, FieldPresenceProfile
from mercatura.profiling.relationship_discovery import (
    RelationshipCandidatePlan,
    RelationshipDiscoveryPolicy,
    RelationshipDiscoveryResult,
    RelationshipSourceScope,
    RelationshipTargetScope,
    _source_scope,
    execute_relationship_plan,
    plan_relationship_candidates,
)


@dataclass(frozen=True)
class Parent:
    id: str
    tenant: int
    code: str


@dataclass(frozen=True)
class Child:
    id: int
    tenant: int
    code: str


@dataclass(frozen=True)
class IdOnly:
    id: str


@dataclass(frozen=True)
class Unsupported:
    tenant: float
    code: str


@dataclass(frozen=True)
class WrongDomain:
    tenant: str
    code: str


_PARENT: tuple[dict[str, object], ...] = tuple(
    {"id": f"parent-{index}", "tenant": tenant, "code": code}
    for index, (tenant, code) in enumerate(product((1, 2), ("A", "B")))
)
_CHILD: tuple[dict[str, object], ...] = (
    {"id": 1, "tenant": 1, "code": "A"},
    {"id": 1, "tenant": 1, "code": "A"},
    {"id": 2, "tenant": 3, "code": "Z"},
    {"id": 2, "tenant": 2, "code": None},
)


def _dataset(
    estate: Path, name: str, model: type[object], rows: tuple[dict[str, object], ...]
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


def _catalogue(estate: Path) -> DiscoveryCatalogue:
    items = (
        _dataset(estate, "child", Child, _CHILD),
        _dataset(estate, "id_only", IdOnly, ({"id": "parent-0"}, {"id": "parent-0"})),
        _dataset(estate, "parent", Parent, _PARENT),
        _dataset(estate, "unsupported", Unsupported, ({"tenant": 1.0, "code": "A"},)),
        _dataset(estate, "wrong", WrongDomain, ({"tenant": "1", "code": "A"},)),
    )
    payload = CataloguePayload(
        simulation_id=estate.name,
        generator_version="test",
        registry_sha256="a" * 64,
        manifest_sha256="b" * 64,
        datasets=items,
    )
    return DiscoveryCatalogue(
        catalogue_id=fingerprint_model(payload),
        created_at=datetime.now(UTC),
        payload=payload,
    )


def _key_profile(
    catalogue: DiscoveryCatalogue,
    estate: Path,
    name: str,
    width: int = 2,
) -> KeySearchProfile:
    dataset = catalogue.payload.get_dataset(name)
    policy = KeyDiscoveryPolicy(max_key_width=width)
    observed = {item.name: item for item in dataset.observed.fields}
    fields: list[FieldPresenceProfile] = []
    for column in sorted(set(observed) | {field.name for field in dataset.declared.fields}):
        item = observed.get(column)
        present = item.present_count if item is not None else 0
        nulls = item.null_count if item is not None else 0
        fields.append(
            FieldPresenceProfile(
                name=column,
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
    singletons = KeyDiscoveryProfile(
        policy=policy,
        presence=presence,
        assessments=_scan_single_column_keys(dataset, path, presence, plan, KeyScanLimits()),
    )
    return _complete_search(
        singletons,
        plan,
        lambda columns: _measure_composite(dataset, path, presence, columns, KeyScanLimits()),
    )


class TestRelationshipDiscovery(unittest.TestCase):
    def setUp(self) -> None:
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.estate = Path(temporary.name) / "sim_discovery"
        self.catalogue = _catalogue(self.estate)
        self.target = _key_profile(self.catalogue, self.estate, "example.parent")
        self.names = tuple(item.qualified_name for item in self.catalogue.payload.datasets)

    def _plan(self) -> RelationshipCandidatePlan:
        return plan_relationship_candidates(
            self.catalogue, source_datasets=self.names, target_profiles=(self.target,)
        )

    def _execute(self, plan: RelationshipCandidatePlan) -> RelationshipDiscoveryResult:
        return execute_relationship_plan(self.catalogue, estate_directory=self.estate, plan=plan)

    def test_deterministic_plan_records_every_decision_and_exact_types(self) -> None:
        plan = self._plan()
        self.assertEqual(len(plan.decisions), 10)
        expected = {
            ("example.child", ("id",)): "COMPONENT_DOMAIN_MISMATCH",
            ("example.child", ("code", "tenant")): "CANDIDATE",
            ("example.id_only", ("id",)): "CANDIDATE",
            ("example.id_only", ("code", "tenant")): "SOURCE_COLUMN_NOT_DECLARED",
            ("example.parent", ("id",)): "SAME_DATASET",
            ("example.parent", ("code", "tenant")): "SAME_DATASET",
            ("example.unsupported", ("id",)): "SOURCE_COLUMN_NOT_DECLARED",
            ("example.unsupported", ("code", "tenant")): "SOURCE_DOMAIN_UNSUPPORTED",
            ("example.wrong", ("id",)): "SOURCE_COLUMN_NOT_DECLARED",
            ("example.wrong", ("code", "tenant")): "COMPONENT_DOMAIN_MISMATCH",
        }
        self.assertEqual(
            {(item.source_dataset, item.target_columns): item.reason for item in plan.decisions},
            expected,
        )
        reversed_plan = plan_relationship_candidates(
            self.catalogue,
            source_datasets=tuple(reversed(self.names)),
            target_profiles=(self.target,),
        )
        self.assertEqual(reversed_plan, plan)
        self.assertEqual(
            RelationshipCandidatePlan.model_validate_json(plan.model_dump_json()), plan
        )
        rejected = next(item for item in plan.decisions if item.reason != "CANDIDATE")
        with self.assertRaisesRegex(ValueError, "excluded"):
            _ = rejected.mapping

    def test_complete_measurement_includes_partial_and_full_coverage(self) -> None:
        result = self._execute(self._plan())
        self.assertEqual(len(result.measurements), 2)
        child, other = result.measurements
        self.assertEqual(child.mapping.source_dataset, "example.child")
        self.assertEqual(child.source_counts.eligible_row_count, 3)
        self.assertEqual(child.matched_source_rows, 2)
        self.assertEqual(child.unmatched_source_rows, 1)
        self.assertEqual(child.coverage_status, "UNMATCHED_SOURCE_VALUES")
        self.assertEqual(other.mapping.source_dataset, "example.id_only")
        self.assertEqual(other.coverage_status, "FULL_ELIGIBLE_COVERAGE")
        self.assertEqual(other.matched_source_rows, 2)
        self.assertEqual(other.matched_distinct_tuples, 1)
        self.assertEqual(
            RelationshipDiscoveryResult.model_validate_json(result.model_dump_json()), result
        )

    def test_missing_target_keys_are_explicitly_outside_scope(self) -> None:
        narrow = _key_profile(self.catalogue, self.estate, "example.parent", width=1)
        empty = _key_profile(self.catalogue, self.estate, "example.child")
        self.assertEqual(empty.minimal_keys, ())
        plan = plan_relationship_candidates(
            self.catalogue, source_datasets=self.names, target_profiles=(narrow, empty)
        )
        self.assertEqual(len(plan.targets), 2)
        self.assertEqual(len(plan.decisions), 5)
        self.assertEqual(len(plan.candidates), 1)
        self.assertEqual(plan.targets[0].minimal_keys, ())
        self.assertEqual(plan.targets[1].max_key_width, 1)

    def test_no_selected_candidates_is_valid_bounded_result(self) -> None:
        plan = plan_relationship_candidates(
            self.catalogue, source_datasets=("example.parent",), target_profiles=(self.target,)
        )
        self.assertEqual(plan.candidates, ())
        self.assertEqual(self._execute(plan).measurements, ())

    def test_plan_and_candidate_limits_fail_closed(self) -> None:
        for policy, message in (
            (RelationshipDiscoveryPolicy(max_plan_entries=9), "entry budget"),
            (RelationshipDiscoveryPolicy(max_candidates=1), "candidate budget"),
        ):
            with (
                self.subTest(message=message),
                self.assertRaisesRegex(KeyScanResourceLimitError, message),
            ):
                plan_relationship_candidates(
                    self.catalogue,
                    source_datasets=self.names,
                    target_profiles=(self.target,),
                    policy=policy,
                )

    def test_duplicate_and_empty_scopes_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "duplicate source"):
            plan_relationship_candidates(
                self.catalogue,
                source_datasets=self.names + self.names[:1],
                target_profiles=(self.target,),
            )
        with self.assertRaisesRegex(ValueError, "duplicate target"):
            plan_relationship_candidates(
                self.catalogue,
                source_datasets=self.names,
                target_profiles=(self.target, self.target),
            )
        with self.assertRaises(ValidationError):
            plan_relationship_candidates(
                self.catalogue, source_datasets=(), target_profiles=(self.target,)
            )
        with self.assertRaises(ValidationError):
            plan_relationship_candidates(
                self.catalogue, source_datasets=self.names, target_profiles=()
            )

    def test_stale_target_key_search_rejected(self) -> None:
        profile = self.target.profile
        for update in (
            {"catalogue_id": "0" * 64},
            {"source_sha256": "0" * 64},
            {"row_count": profile.presence.row_count + 1},
        ):
            forged_profile = profile.model_copy(
                update={"presence": profile.presence.model_copy(update=update)}
            )
            forged = self.target.model_copy(update={"profile": forged_profile})
            with (
                self.subTest(update=update),
                self.assertRaisesRegex(ValueError, "snapshot differs"),
            ):
                plan_relationship_candidates(
                    self.catalogue, source_datasets=self.names, target_profiles=(forged,)
                )

        fields = tuple(
            item.model_copy(update={"null_count": 1}) if item.name == "id" else item
            for item in profile.presence.fields
        )
        forged_profile = profile.model_copy(
            update={"presence": profile.presence.model_copy(update={"fields": fields})}
        )
        with self.assertRaisesRegex(ValueError, "presence differs"):
            plan_relationship_candidates(
                self.catalogue,
                source_datasets=self.names,
                target_profiles=(self.target.model_copy(update={"profile": forged_profile}),),
            )

        forged = self.target.model_copy(update={"supported_columns": ()})
        with self.assertRaisesRegex(ValueError, "field scope"):
            plan_relationship_candidates(
                self.catalogue, source_datasets=self.names, target_profiles=(forged,)
            )

    def test_tampered_manifest_and_budget_rejected(self) -> None:
        payload = self._plan().model_dump(mode="json")
        first = dict(payload["decisions"][0], reason="CANDIDATE")
        for decisions in (payload["decisions"][:-1], [first, *payload["decisions"][1:]]):
            with (
                self.subTest(decisions=decisions),
                self.assertRaisesRegex(ValidationError, "manifest differs"),
            ):
                RelationshipCandidatePlan.model_validate(dict(payload, decisions=decisions))
        with self.assertRaisesRegex(ValidationError, "entry budget"):
            RelationshipCandidatePlan.model_validate(
                dict(payload, policy=dict(payload["policy"], max_plan_entries=1))
            )
        with self.assertRaisesRegex(ValidationError, "canonical"):
            RelationshipCandidatePlan.model_validate(
                dict(payload, sources=list(reversed(payload["sources"])))
            )

    def test_scope_binding_rejects_changes_at_execution(self) -> None:
        plan = self._plan()
        with self.assertRaisesRegex(ValueError, "catalogue or estate"):
            execute_relationship_plan(
                self.catalogue, estate_directory=self.estate.parent, plan=plan
            )

        forged_source = plan.sources[0].model_copy(update={"declared_fields": ()})
        forged = plan.model_copy(update={"sources": (forged_source, *plan.sources[1:])})
        with self.assertRaisesRegex(ValueError, "source scope"):
            self._execute(forged)
        target = plan.targets[0]
        forged_target = target.model_copy(
            update={"snapshot": target.snapshot.model_copy(update={"source_sha256": "0" * 64})}
        )
        with self.assertRaisesRegex(ValueError, "target scope"):
            self._execute(plan.model_copy(update={"targets": (forged_target,)}))

        with self.assertRaisesRegex(ValueError, "manifest differs"):
            self._execute(plan.model_copy(update={"decisions": ()}))

    def test_tampered_results_are_rejected(self) -> None:
        result = self._execute(self._plan())
        payload = result.model_dump(mode="json")
        measurements = payload["measurements"]
        for changed, message in (
            (measurements[:-1], "every selected"),
            (list(reversed(measurements)), "identity differs"),
        ):
            with self.subTest(message=message), self.assertRaisesRegex(ValidationError, message):
                RelationshipDiscoveryResult.model_validate(dict(payload, measurements=changed))

        wrong = dict(measurements[0])
        counts = dict(wrong["target_counts"])
        counts.update(eligible_row_count=3, distinct_tuple_count=3, null_row_count=1)
        wrong["target_counts"] = counts
        with self.assertRaisesRegex(ValidationError, "target measurement"):
            RelationshipDiscoveryResult.model_validate(
                dict(payload, measurements=[wrong, measurements[1]])
            )

    def test_execution_budget_or_source_mutation_prevents_success(self) -> None:
        plan = self._plan()
        with self.assertRaises(KeyScanResourceLimitError):
            execute_relationship_plan(
                self.catalogue,
                estate_directory=self.estate,
                plan=plan,
                limits=KeyScanLimits(max_distinct_values=1),
            )
        path = self.estate / "data" / "child.jsonl"
        path.write_bytes(path.read_bytes().replace(b'"code": "A"', b'"code": "Q"'))
        with self.assertRaisesRegex(ValueError, "fingerprint mismatch"):
            self._execute(plan)

    def test_scope_model_rejects_unsupported_field_claim(self) -> None:
        source = _source_scope(self.catalogue, self.catalogue.payload.get_dataset("example.child"))
        payload = source.model_dump(mode="json")
        with self.assertRaisesRegex(ValidationError, "canonical and declared"):
            RelationshipSourceScope.model_validate(dict(payload, declared_fields=["id"]))

    def test_target_scope_rejects_nonminimal_and_invalid_keys(self) -> None:
        target = self._plan().targets[0]
        payload = target.model_dump(mode="json")
        keys = payload["minimal_keys"]
        for update, message in (
            ({"minimal_keys": [keys[0], keys[0]]}, "unique and canonical"),
            ({"max_key_width": 1}, "stated width"),
        ):
            with self.subTest(message=message), self.assertRaisesRegex(ValidationError, message):
                RelationshipTargetScope.model_validate(dict(payload, **update))

        subset = dict(keys[1], columns=keys[1]["columns"][:1])
        with self.assertRaisesRegex(ValidationError, "nonminimal"):
            RelationshipTargetScope.model_validate(dict(payload, minimal_keys=[subset, *keys]))

    def test_plan_rejects_unrelated_or_inconsistent_snapshot_identity(self) -> None:
        payload = self._plan().model_dump(mode="json")
        with self.assertRaisesRegex(ValidationError, "snapshot identity"):
            RelationshipCandidatePlan.model_validate(dict(payload, catalogue_id="0" * 64))

        target = dict(payload["targets"][0])
        target["snapshot"] = dict(target["snapshot"], source_sha256="0" * 64)
        with self.assertRaisesRegex(ValidationError, "overlapping"):
            RelationshipCandidatePlan.model_validate(dict(payload, targets=[target]))

    def test_execution_rejects_changed_target_evidence(self) -> None:
        plan = self._plan()
        result = self._execute(plan)
        first = result.measurements[0]
        changed = first.target_counts.model_copy(
            update={"eligible_row_count": 3, "distinct_tuple_count": 3, "null_row_count": 1}
        )
        fake = first.model_copy(update={"target_counts": changed})
        with patch(
            "mercatura.profiling.relationship_discovery.profile_relationship",
            side_effect=(fake, result.measurements[1]),
        ):
            with self.assertRaisesRegex(ValidationError, "target measurement"):
                self._execute(plan)
