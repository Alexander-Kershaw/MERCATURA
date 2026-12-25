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
from mercatura.profiling.dependency_discovery import (
    DependencyScope,
    FunctionalDependencyCandidatePlan,
    FunctionalDependencyDiscoveryPolicy,
    FunctionalDependencyDiscoveryResult,
    _scan_batch,
    execute_functional_dependency_plan,
    plan_functional_dependencies,
)
from mercatura.profiling.dependency_engine import profile_functional_dependency
from mercatura.profiling.dependency_schema import FunctionalDependencyCounts
from mercatura.profiling.key_engine import (
    KeyScanLimits,
    KeyScanResourceLimitError,
    _scan_single_column_keys,
    plan_single_column_keys,
)
from mercatura.profiling.key_schema import KeyDiscoveryPolicy, KeyDiscoveryProfile
from mercatura.profiling.key_search import KeySearchProfile, _complete_search, _measure_composite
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


Row = dict[str, object]
_ROWS: tuple[Row, ...] = (
    {"id": "a", "group": "A", "code": 1, "alternate": 1, "nullable": "north"},
    {"id": "b", "group": "A", "code": 2, "alternate": 1, "nullable": None},
    {"id": "c", "group": "B", "code": 1, "alternate": 2, "nullable": "south"},
    {"id": "d", "group": "B", "code": 2, "alternate": 2, "nullable": "south"},
)
_NAME = "example.records"


def _catalogue(estate: Path, rows: tuple[Row, ...]) -> DiscoveryCatalogue:
    path = estate / "data" / "records.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    definition = DatasetDefinition(
        dataset_name="records",
        source_system="example",
        model_name="Record",
        grain="One example record",
        visibility="source",
    )
    declared = inspect_declared_schema(definition, Record)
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


def _key_profile(catalogue: DiscoveryCatalogue, estate: Path) -> KeySearchProfile:
    dataset = catalogue.payload.get_dataset(_NAME)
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


class TestFunctionalDependencyDiscovery(unittest.TestCase):
    def setUp(self) -> None:
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.estate = Path(temporary.name) / "sim_fd_discovery"
        self.catalogue = _catalogue(self.estate, _ROWS)
        self.key_profile = _key_profile(self.catalogue, self.estate)
        self.path = self.estate / "data" / "records.jsonl"

    def _plan(
        self,
        width: int = 1,
        batch_size: int = 4,
        *,
        use_keys: bool = True,
    ) -> FunctionalDependencyCandidatePlan:
        return plan_functional_dependencies(
            self.catalogue,
            qualified_name=_NAME,
            key_profile=self.key_profile if use_keys else None,
            policy=FunctionalDependencyDiscoveryPolicy(
                max_determinant_width=width, batch_size=batch_size
            ),
        )

    def _execute(
        self, plan: FunctionalDependencyCandidatePlan, limits: KeyScanLimits | None = None
    ) -> FunctionalDependencyDiscoveryResult:
        return execute_functional_dependency_plan(
            self.catalogue, estate_directory=self.estate, plan=plan, limits=limits
        )

    def test_complete_canonical_directional_scope(self) -> None:
        plan = self._plan()
        self.assertEqual(len(plan.scope.columns), 6)
        self.assertEqual(len(plan.decisions), 30)
        self.assertEqual(len(plan.candidates), 16)
        requests = {
            (
                item.request.qualified_name,
                item.request.determinant_columns,
                item.request.dependent_column,
            )
            for item in plan.decisions
        }
        self.assertEqual(len(requests), 30)
        self.assertEqual(plan, self._plan())
        self.assertEqual(
            plan, FunctionalDependencyCandidatePlan.model_validate_json(plan.model_dump_json())
        )
        reasons = {
            (item.request.determinant_columns, item.request.dependent_column): (
                item.reason,
                item.witness_columns,
            )
            for item in plan.decisions
        }
        self.assertEqual(reasons[(("id",), "group")], ("UNIQUE_DETERMINANT_SUBSET", ("id",)))
        self.assertEqual(reasons[(("id",), "absent")], ("NO_ELIGIBLE_COMPONENT", ("absent",)))
        self.assertEqual(reasons[(("nullable",), "group")], ("CANDIDATE", ()))
        self.assertEqual(reasons[(("group",), "id")], ("CANDIDATE", ()))

    def test_composite_pruning_uses_only_proven_unique_subsets(self) -> None:
        plan = self._plan(width=2)
        self.assertEqual(len(plan.decisions), 90)
        self.assertEqual(len(self._plan(width=3).decisions), 150)
        reasons = {
            (item.request.determinant_columns, item.request.dependent_column): (
                item.reason,
                item.witness_columns,
            )
            for item in plan.decisions
        }
        self.assertEqual(
            reasons[(("code", "group"), "nullable")],
            ("UNIQUE_DETERMINANT_SUBSET", ("code", "group")),
        )
        self.assertEqual(reasons[(("group", "id"), "code")], ("UNIQUE_DETERMINANT_SUBSET", ("id",)))
        self.assertEqual(reasons[(("alternate", "group"), "code")], ("CANDIDATE", ()))
        self.assertEqual(len(self._plan(use_keys=False).candidates), 20)

    def test_every_static_exclusion_agrees_with_exact_reference(self) -> None:
        plan = self._plan(width=3)
        for item in plan.decisions:
            if item.reason == "CANDIDATE":
                continue

            measured = profile_functional_dependency(
                self.catalogue, estate_directory=self.estate, request=item.request
            )
            if item.reason == "NO_ELIGIBLE_COMPONENT":
                self.assertEqual(measured.counts.eligible_row_count, 0)
            elif item.reason == "UNIQUE_DETERMINANT_SUBSET":
                self.assertIn(measured.counts.vacuous_on_eligible_rows, (True, None))
                self.assertEqual(measured.counts.violating_group_count, 0)
            else:
                self.fail(f"Unexpected exclusion reason: {item.reason}")

    def test_limits_and_strict_policy(self) -> None:
        for policy, message in (
            (FunctionalDependencyDiscoveryPolicy(max_plan_entries=29), "plan entry"),
            (FunctionalDependencyDiscoveryPolicy(max_candidates=15), "candidate"),
        ):
            with (
                self.subTest(policy=policy),
                self.assertRaisesRegex(KeyScanResourceLimitError, message),
            ):
                plan_functional_dependencies(
                    self.catalogue,
                    qualified_name=_NAME,
                    key_profile=self.key_profile,
                    policy=policy,
                )

        for changes in (
            {"max_determinant_width": 0},
            {"max_determinant_width": True},
            {"max_determinant_width": 4},
            {"batch_size": 0},
            {"batch_size": 65},
            {"max_candidates": "1"},
            {"max_plan_entries": 8193},
        ):
            with self.subTest(changes=changes), self.assertRaises(ValidationError):
                FunctionalDependencyDiscoveryPolicy.model_validate(changes)

    def test_malformed_serialized_scope_and_budget_rejected(self) -> None:
        plan = self._plan()
        scope = plan.scope
        first = scope.columns[0]
        for columns in (
            tuple(reversed(scope.columns)),
            (first, *scope.columns),
            (first.model_copy(update={"eligible_row_count": 5}), *scope.columns[1:]),
        ):
            with self.assertRaises(ValidationError):
                DependencyScope.model_validate(scope.model_dump() | {"columns": columns})

        with self.assertRaisesRegex(ValidationError, "plan entry budget"):
            FunctionalDependencyCandidatePlan.model_validate(
                plan.model_dump() | {"policy": {"max_plan_entries": 1}}
            )

    def test_changed_manifest_rejected(self) -> None:
        plan = self._plan()
        decision = plan.decisions[0]
        for decisions in (
            plan.decisions[1:],
            tuple(reversed(plan.decisions)),
            (decision.model_copy(update={"witness_columns": ()}), *plan.decisions[1:]),
        ):
            with (
                self.subTest(decisions=len(decisions)),
                self.assertRaisesRegex(ValidationError, "deterministic scope"),
            ):
                FunctionalDependencyCandidatePlan.model_validate(
                    plan.model_dump() | {"decisions": decisions}
                )

    def test_key_evidence_bound_to_same_catalogue_snapshot(self) -> None:
        stale = self.key_profile
        self.catalogue = _catalogue(self.estate, _ROWS[:-1])
        with self.assertRaisesRegex(ValueError, "snapshot differs"):
            plan_functional_dependencies(self.catalogue, qualified_name=_NAME, key_profile=stale)

    def test_forged_key_scope_and_type_eligibility_rejected(self) -> None:
        profile = self.key_profile
        forged = profile.model_copy(update={"supported_columns": profile.supported_columns[:-1]})
        with self.assertRaisesRegex(ValueError, "field scope"):
            plan_functional_dependencies(self.catalogue, qualified_name=_NAME, key_profile=forged)

        assessments = tuple(
            item.model_copy(
                update={"counts": item.counts.model_copy(update={"eligible_row_count": 0})}
            )
            if item.column_names == ("id",)
            else item
            for item in profile.profile.assessments
        )
        forged_profile = profile.model_copy(
            update={"profile": profile.profile.model_copy(update={"assessments": assessments})}
        )
        with self.assertRaisesRegex(ValueError, "eligibility differs"):
            plan_functional_dependencies(
                self.catalogue, qualified_name=_NAME, key_profile=forged_profile
            )

        presence = profile.profile.presence
        fields = tuple(
            item.model_copy(update={"null_count": 1}) if item.name == "id" else item
            for item in presence.fields
        )
        altered = profile.model_copy(
            update={
                "profile": profile.profile.model_copy(
                    update={"presence": presence.model_copy(update={"fields": fields})}
                )
            }
        )
        with self.assertRaisesRegex(ValueError, "presence differs"):
            plan_functional_dependencies(self.catalogue, qualified_name=_NAME, key_profile=altered)

    def test_batch_exactly_agrees_with_independent_explicit_scans(self) -> None:
        plan = self._plan(width=2)
        result = self._execute(plan)
        expected = tuple(
            profile_functional_dependency(
                self.catalogue, estate_directory=self.estate, request=item.request
            )
            for item in plan.candidates
        )
        self.assertEqual(result.measurements, expected)
        self.assertEqual(
            result,
            FunctionalDependencyDiscoveryResult.model_validate_json(result.model_dump_json()),
        )
        statuses = {item.counts.status for item in result.measurements}
        self.assertIn("OBSERVED_HOLDS", statuses)
        self.assertIn("VIOLATED", statuses)
        self.assertIn("INCOMPLETE", statuses)

    def test_batch_size_and_budget_splitting_preserve_observations(self) -> None:
        plan = self._plan(batch_size=4)
        baseline = self._execute(self._plan(batch_size=1)).measurements
        with patch(
            "mercatura.profiling.dependency_discovery._scan_batch", wraps=_scan_batch
        ) as scan:
            result = self._execute(plan, KeyScanLimits(max_distinct_values=8))
        self.assertGreater(scan.call_count, 4)
        self.assertEqual(result.measurements, baseline)
        with self.assertRaisesRegex(KeyScanResourceLimitError, "distinct entry"):
            self._execute(plan, KeyScanLimits(max_distinct_values=1))

    def test_result_rejects_missing_reordered_or_incompatible_measurements(self) -> None:
        result = self._execute(self._plan())
        first = result.measurements[0]
        changed = "integer" if first.dependent_kind == "string" else "string"
        for measurements in (
            result.measurements[1:],
            tuple(reversed(result.measurements)),
            (first.model_copy(update={"dependent_kind": changed}), *result.measurements[1:]),
        ):
            with self.assertRaises(ValidationError):
                FunctionalDependencyDiscoveryResult.model_validate(
                    result.model_dump() | {"measurements": measurements}
                )

    def test_serialized_result_joint_eligibility_respects_marginal_bounds(self) -> None:
        result = self._execute(self._plan())
        first = result.measurements[0]
        self.assertEqual(first.counts.eligible_row_count, 4)
        impossible = FunctionalDependencyCounts(
            row_count=4,
            missing_row_count=4,
            null_row_count=0,
            physical_mismatch_row_count=0,
            eligible_row_count=0,
            distinct_determinant_count=0,
            repeated_determinant_group_count=0,
            distinct_combined_tuple_count=0,
            violating_group_count=0,
            violating_row_count=0,
        )
        measurements = (
            first.model_copy(update={"counts": impossible}),
            *result.measurements[1:],
        )
        with self.assertRaisesRegex(ValidationError, "joint eligibility"):
            FunctionalDependencyDiscoveryResult.model_validate(
                result.model_dump() | {"measurements": measurements}
            )

    def test_source_fingerprint_and_plan_scope_revalidated(self) -> None:
        plan = self._plan()
        with self.assertRaisesRegex(ValueError, "estate directory"):
            execute_functional_dependency_plan(
                self.catalogue, estate_directory=self.estate.parent, plan=plan
            )

        scope = plan.scope.model_copy(
            update={"snapshot": plan.scope.snapshot.model_copy(update={"file_size_bytes": 1})}
        )
        with self.assertRaisesRegex(ValueError, "plan differs"):
            self._execute(plan.model_copy(update={"scope": scope}))

        original = self.path.read_bytes()
        self.path.write_bytes(original.replace(b'"id": "a"', b'"id": "z"'))
        with self.assertRaisesRegex(ValueError, "fingerprint mismatch"):
            self._execute(plan)

    def test_batch_rejects_bad_records_and_population_metadata(self) -> None:
        plan = self._plan()
        dataset = self.catalogue.payload.get_dataset(_NAME)
        requests = tuple(item.request for item in plan.candidates[:2])
        bad_scope = plan.scope.model_copy(
            update={"snapshot": plan.scope.snapshot.model_copy(update={"row_count": 5})}
        )
        with self.assertRaisesRegex(ValueError, "row count"):
            _scan_batch(dataset, bad_scope, self.path, requests, KeyScanLimits())

        original = self.path.read_bytes()
        with patch("mercatura.profiling.dependency_discovery.MAX_JSONL_RECORD_BYTES", 4):
            with self.assertRaisesRegex(KeyScanResourceLimitError, "record exceeds"):
                self._execute(plan)

        self.path.write_bytes(b'{"id":"a","unexpected":true}\n')
        with self.assertRaisesRegex(ValueError, "outside catalogue"):
            self._execute(plan)

        self.path.write_bytes(b'{"id":"a","id":"b"}\n')
        with self.assertRaises(ObservedSchemaError):
            self._execute(plan)

        self.path.write_bytes(original)
        changed = plan.scope.snapshot.model_copy(update={"file_size_bytes": 1})
        with self.assertRaisesRegex(ValueError, "fingerprint mismatch"):
            _scan_batch(
                dataset,
                plan.scope.model_copy(update={"snapshot": changed}),
                self.path,
                requests,
                KeyScanLimits(),
            )

    def test_empty_scope_and_jointly_ineligible_population(self) -> None:
        self.catalogue = _catalogue(self.estate, ())
        plan = self._plan(use_keys=False)
        self.assertEqual(len(plan.decisions), 30)
        self.assertTrue(all(item.reason == "EMPTY_POPULATION" for item in plan.decisions))
        with patch("mercatura.profiling.dependency_discovery._scan_batch") as scan:
            self.assertEqual(self._execute(plan).measurements, ())
            scan.assert_not_called()

        rows: tuple[Row, ...] = ({"group": "A"}, {"nullable": "north"})
        self.catalogue = _catalogue(self.estate, rows)
        result = self._execute(self._plan(use_keys=False))
        self.assertEqual(len(result.measurements), 2)
        self.assertTrue(
            all(item.counts.status == "NO_ELIGIBLE_ROWS" for item in result.measurements)
        )


if __name__ == "__main__":
    unittest.main()
