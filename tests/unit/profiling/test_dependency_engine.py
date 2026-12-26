import json
import random
import unittest
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from sys import getsizeof
from tempfile import TemporaryDirectory
from typing import cast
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
from mercatura.profiling.dependency_engine import (
    _DependencyBudget,
    _scan_population,
    _snapshot,
    profile_functional_dependency,
)
from mercatura.profiling.dependency_schema import (
    FunctionalDependencyCounts,
    FunctionalDependencyProfile,
    FunctionalDependencyRequest,
)
from mercatura.profiling.key_engine import KeyScanLimits, KeyScanResourceLimitError
from mercatura.profiling.key_schema import KeyColumn


@dataclass(frozen=True)
class ExampleRecord:
    tenant: int | None
    code: str | None
    site: str | None
    owner: int | None
    unsupported: bool
    mixed: int | str
    nested: list[int]


Row = dict[str, object]
Value = str | int
_REQUEST = FunctionalDependencyRequest(
    qualified_name="example.records",
    determinant_columns=("tenant",),
    dependent_column="code",
)
_ROWS: tuple[Row, ...] = (
    {"tenant": 1, "code": "A"},
    {"tenant": 1, "code": "A"},
    {"tenant": 1, "code": "B"},
    {"tenant": 2, "code": "X"},
    {"tenant": 2, "code": "X"},
    {"tenant": 3, "code": "Y"},
    {"code": None},
    {"tenant": "1", "code": None},
    {"tenant": True, "code": "A"},
    {"tenant": 1, "code": 1},
)


def _catalogue(estate: Path, rows: Sequence[Mapping[str, object]]) -> DiscoveryCatalogue:
    path = estate / "data" / "records.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    definition = DatasetDefinition(
        dataset_name="records",
        source_system="example",
        model_name="ExampleRecord",
        grain="One example record",
        visibility="source",
    )
    declared = inspect_declared_schema(definition, ExampleRecord)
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


def _request(determinant: tuple[str, ...], dependent: str) -> FunctionalDependencyRequest:
    return FunctionalDependencyRequest(
        qualified_name="example.records",
        determinant_columns=determinant,
        dependent_column=dependent,
    )


def _oracle(
    rows: tuple[Row, ...], request: FunctionalDependencyRequest
) -> FunctionalDependencyCounts:

    eligible: list[tuple[tuple[Value, ...], Value]] = []
    missing = 0
    nulls = 0
    mismatch = 0
    domains: dict[str, type[str] | type[int]] = {
        "tenant": int,
        "owner": int,
        "code": str,
        "site": str,
    }
    names = (*request.determinant_columns, request.dependent_column)

    for row in rows:
        if any(name not in row for name in names):
            missing += 1
        elif any(row[name] is None for name in names):
            nulls += 1
        elif any(type(row[name]) is not domains[name] for name in names):
            mismatch += 1
        else:
            key = tuple(cast(Value, row[name]) for name in request.determinant_columns)
            dependent = cast(Value, row[request.dependent_column])
            eligible.append((key, dependent))

    determinants = {key for key, _ in eligible}
    repeated = {key for key in determinants if sum(other == key for other, _ in eligible) > 1}
    violating = {
        key
        for key, value in eligible
        if any(other == key and other_value != value for other, other_value in eligible)
    }
    return FunctionalDependencyCounts(
        row_count=len(rows),
        missing_row_count=missing,
        null_row_count=nulls,
        physical_mismatch_row_count=mismatch,
        eligible_row_count=len(eligible),
        distinct_determinant_count=len(determinants),
        repeated_determinant_group_count=len(repeated),
        distinct_combined_tuple_count=len(set(eligible)),
        violating_group_count=len(violating),
        violating_row_count=sum(key in violating for key, _ in eligible),
    )


class TestFunctionalDependencyEngine(unittest.TestCase):
    def setUp(self) -> None:
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.estate = Path(temporary.name) / "sim_dependency"
        self.catalogue = _catalogue(self.estate, _ROWS)
        self.path = self.estate / "data" / "records.jsonl"

    def _profile(
        self,
        request: FunctionalDependencyRequest = _REQUEST,
        limits: KeyScanLimits | None = None,
    ) -> FunctionalDependencyProfile:
        return profile_functional_dependency(
            self.catalogue,
            estate_directory=self.estate,
            request=request,
            limits=limits,
        )

    def test_exact_counts_and_snapshot_binding(self) -> None:
        result = self._profile()
        self.assertEqual(
            result.counts,
            FunctionalDependencyCounts(
                row_count=10,
                missing_row_count=1,
                null_row_count=1,
                physical_mismatch_row_count=2,
                eligible_row_count=6,
                distinct_determinant_count=3,
                repeated_determinant_group_count=2,
                distinct_combined_tuple_count=4,
                violating_group_count=1,
                violating_row_count=3,
            ),
        )
        self.assertEqual(result.counts.status, "VIOLATED")
        self.assertEqual(result.determinant_kinds, ("integer",))
        self.assertEqual(result.dependent_kind, "string")
        self.assertEqual(result.snapshot.catalogue_id, self.catalogue.catalogue_id)
        self.assertEqual(result.snapshot.simulation_id, self.estate.name)
        self.assertEqual(
            result.snapshot.source_sha256, self.catalogue.payload.datasets[0].observed.file_sha256
        )
        self.assertEqual(result.snapshot.file_size_bytes, self.path.stat().st_size)
        self.assertEqual(result.snapshot.row_count, 10)
        self.assertEqual(
            FunctionalDependencyProfile.model_validate_json(result.model_dump_json()), result
        )

    def test_complete_repeated_vacuous_and_incomplete_evidence(self) -> None:
        for rows, status, vacuous in (
            (_ROWS[:2], "OBSERVED_HOLDS", False),
            (_ROWS[3:4] + _ROWS[5:6], "OBSERVED_HOLDS", True),
            (_ROWS[:2] + _ROWS[6:7], "INCOMPLETE", False),
            ((), "EMPTY_POPULATION", None),
            (_ROWS[6:], "NO_ELIGIBLE_ROWS", None),
        ):
            with self.subTest(status=status, vacuous=vacuous):
                self.catalogue = _catalogue(self.estate, rows)
                result = self._profile()
                self.assertEqual(result.counts.status, status)
                self.assertEqual(result.counts.vacuous_on_eligible_rows, vacuous)
                self.assertEqual(result.counts, _oracle(rows, _REQUEST))

    def test_composite_determination_and_direction(self) -> None:
        rows: tuple[Row, ...] = (
            {"code": "A", "tenant": 1, "site": "north", "owner": 7},
            {"code": "A", "tenant": 1, "site": "south", "owner": 8},
            {"code": "A", "tenant": 2, "site": "north", "owner": 9},
            {"code": "B", "tenant": 1, "site": "north", "owner": 7},
            {"code": "A", "tenant": 1, "site": "north", "owner": 7},
        )
        self.catalogue = _catalogue(self.estate, rows)
        for request, status in (
            (_request(("code",), "owner"), "VIOLATED"),
            (_request(("code", "tenant"), "owner"), "VIOLATED"),
            (_request(("code", "site", "tenant"), "owner"), "OBSERVED_HOLDS"),
            (_request(("owner",), "code"), "VIOLATED"),
            (_request(("site", "tenant"), "owner"), "OBSERVED_HOLDS"),
        ):
            with self.subTest(request=request):
                result = self._profile(request)
                self.assertEqual(result.counts.status, status)
                self.assertEqual(result.counts, _oracle(rows, request))

    def test_strict_values_and_no_raw_values_in_evidence(self) -> None:
        rows: tuple[Row, ...] = (
            {"code": "001", "site": "North"},
            {"code": "1", "site": "north"},
            {"code": "001", "site": "North"},
            {"code": "001", "site": "north"},
            {"code": "fixture-private-code", "site": "fixture-other-value"},
            {"code": 1, "site": "North"},
            {"code": "1", "site": True},
            {"code": " 1", "site": ""},
        )
        self.catalogue = _catalogue(self.estate, rows)
        request = _request(("code",), "site")
        result = self._profile(request)
        self.assertEqual(result.counts, _oracle(rows, request))
        self.assertEqual(result.counts.distinct_determinant_count, 4)
        self.assertEqual(result.counts.violating_row_count, 3)
        self.assertEqual(result.counts.physical_mismatch_row_count, 2)
        self.assertNotIn("fixture-private-code", result.model_dump_json())
        self.assertNotIn("fixture-other-value", result.model_dump_json())

    def test_bool_and_integral_json_numbers_are_not_integers(self) -> None:
        rows: tuple[Row, ...] = (
            {"tenant": 1, "owner": 5},
            {"tenant": True, "owner": 5},
            {"tenant": 1.0, "owner": 5},
            {"tenant": 1, "owner": True},
            {"tenant": 1, "owner": 5.0},
            {"tenant": 1, "owner": 5},
        )
        self.catalogue = _catalogue(self.estate, rows)
        request = _request(("tenant",), "owner")
        result = self._profile(request)
        self.assertEqual(result.counts, _oracle(rows, request))
        self.assertEqual(result.counts.eligible_row_count, 2)
        self.assertEqual(result.counts.physical_mismatch_row_count, 4)
        self.assertEqual(result.counts.status, "INCOMPLETE")

    def test_priority_over_all_requested_components(self) -> None:
        rows: tuple[Row, ...] = (
            {"tenant": True, "site": None, "owner": 1},
            {"tenant": None, "site": 3, "code": "A", "owner": 1},
            {"tenant": 1, "site": "north", "code": "A", "owner": False},
            {"tenant": 1, "site": "north", "code": "A", "owner": 3},
        )
        request = _request(("code", "site", "tenant"), "owner")
        self.catalogue = _catalogue(self.estate, rows)
        result = self._profile(request)
        self.assertEqual(result.counts, _oracle(rows, request))
        self.assertEqual(result.counts.missing_row_count, 1)
        self.assertEqual(result.counts.null_row_count, 1)
        self.assertEqual(result.counts.physical_mismatch_row_count, 1)
        self.assertEqual(result.counts.eligible_row_count, 1)

    def test_unknown_dataset_and_unsupported_explicit_columns(self) -> None:
        with self.assertRaises(KeyError):
            self._profile(_REQUEST.model_copy(update={"qualified_name": "example.unknown"}))

        self.catalogue = _catalogue(
            self.estate,
            (*_ROWS, {"extra": "value"}),
        )
        for request in (
            _request(("extra",), "code"),
            _request(("tenant",), "absent"),
        ):
            with self.subTest(request=request), self.assertRaises(KeyError):
                self._profile(request)

        for request in (
            _request(("unsupported",), "code"),
            _request(("tenant",), "nested"),
            _request(("mixed",), "code"),
        ):
            with self.subTest(request=request), self.assertRaisesRegex(ValueError, "unsupported"):
                self._profile(request)

    def test_declared_but_never_observed_is_missing(self) -> None:
        self.catalogue = _catalogue(self.estate, ({"tenant": 1}, {"tenant": 2}))
        result = self._profile()
        self.assertEqual(result.counts.missing_row_count, 2)
        self.assertEqual(result.counts.status, "NO_ELIGIBLE_ROWS")

    def test_budget_counts_retained_determinants_and_distinct_dependents(self) -> None:
        self.catalogue = _catalogue(self.estate, _ROWS[:3] * 4)
        charge = getsizeof((1,)) + getsizeof(1) + getsizeof("A") + getsizeof("B")
        result = self._profile(
            limits=KeyScanLimits(max_distinct_values=3, max_key_object_bytes=charge)
        )
        self.assertEqual(result.counts.eligible_row_count, 12)
        self.assertEqual(result.counts.violating_row_count, 12)
        for limits, message in (
            (KeyScanLimits(max_distinct_values=1), "distinct entry"),
            (KeyScanLimits(max_distinct_values=2), "distinct entry"),
            (KeyScanLimits(max_key_object_bytes=1), "key object byte"),
            (KeyScanLimits(max_key_object_bytes=charge - 1), "key object byte"),
        ):
            with (
                self.subTest(limits=limits),
                self.assertRaisesRegex(KeyScanResourceLimitError, message),
            ):
                self._profile(limits=limits)

        with patch("mercatura.profiling.dependency_engine.MAX_JSONL_RECORD_BYTES", 8):
            with self.assertRaisesRegex(KeyScanResourceLimitError, "record exceeds"):
                self._profile()

    def test_multiple_distinct_dependents_and_late_conflict(self) -> None:
        rows: tuple[Row, ...] = (
            *({"tenant": 1, "code": "A"} for _ in range(20)),
            {"tenant": 1, "code": "B"},
            {"tenant": 1, "code": "C"},
            {"tenant": 1, "code": "B"},
            {"tenant": 1, "code": "A"},
        )
        self.catalogue = _catalogue(self.estate, rows)
        result = self._profile(limits=KeyScanLimits(max_distinct_values=4))
        self.assertEqual(result.counts, _oracle(rows, _REQUEST))
        self.assertEqual(result.counts.violating_row_count, 24)
        self.assertEqual(result.counts.distinct_combined_tuple_count, 3)

    def test_wrong_estate_and_content_changes_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "estate directory"):
            profile_functional_dependency(
                self.catalogue, estate_directory=self.estate.parent, request=_REQUEST
            )

        original = self.path.read_bytes()
        for modified in (original.replace(b'"code": "A"', b'"code": "Z"'), original[:-1]):
            self.path.write_bytes(modified)
            with (
                self.subTest(size=len(modified)),
                self.assertRaisesRegex(ValueError, "fingerprint mismatch"),
            ):
                self._profile()

    def test_invalid_records_and_unexpected_fields_rejected(self) -> None:
        for invalid in (
            b'{"tenant":1,"tenant":2}\n',
            b'{"tenant":NaN}\n',
            b"[]\n",
            b"\n",
            b"\xff\n",
            b'{"tenant":\n',
        ):
            self.path.write_bytes(invalid)
            with self.subTest(invalid=invalid), self.assertRaises(ObservedSchemaError):
                self._profile()

        self.path.write_bytes(b'{"tenant":1,"code":"A","unexpected":true}\n')
        with self.assertRaisesRegex(ValueError, "outside catalogue"):
            self._profile()

    def test_missing_fingerprint_and_forged_component_metadata(self) -> None:
        dataset = self.catalogue.payload.datasets[0]
        snapshot = _snapshot(self.catalogue, dataset)
        columns = (KeyColumn(name="tenant", kind="integer"), KeyColumn(name="code", kind="string"))

        def scan(d: CatalogueDataset, row_count: int = snapshot.row_count) -> None:
            _scan_population(
                d,
                snapshot.model_copy(update={"row_count": row_count}),
                self.path,
                columns,
                _DependencyBudget(KeyScanLimits()),
            )

        for name in ("file_sha256", "file_size_bytes"):
            forged = dataset.model_copy(
                update={"observed": dataset.observed.model_copy(update={name: None})}
            )
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "fingerprint missing"):
                _snapshot(self.catalogue, forged)

        with self.assertRaisesRegex(ValueError, "row count"):
            scan(dataset, snapshot.row_count + 1)

        with self.assertRaisesRegex(ValueError, "fingerprint mismatch"):
            _scan_population(
                dataset,
                snapshot.model_copy(update={"file_size_bytes": snapshot.file_size_bytes + 1}),
                self.path,
                columns,
                _DependencyBudget(KeyScanLimits()),
            )

        for updates in (
            {"present_count": 0},
            {"null_count": 1},
            {"missing_count": 0},
            {"type_counts": (ObservedTypeCount(kind="integer", count=1),)},
        ):
            fields = tuple(
                item.model_copy(update=updates) if item.name == "tenant" else item
                for item in dataset.observed.fields
            )
            forged = dataset.model_copy(
                update={"observed": dataset.observed.model_copy(update={"fields": fields})}
            )
            with (
                self.subTest(updates=updates),
                self.assertRaisesRegex(ValueError, "component evidence"),
            ):
                scan(forged)

        remaining = tuple(item for item in dataset.observed.fields if item.name != "tenant")
        missing_observation = dataset.model_copy(
            update={"observed": dataset.observed.model_copy(update={"fields": remaining})}
        )
        with self.assertRaisesRegex(ValueError, "component evidence"):
            scan(missing_observation)

    def test_generated_populations_against_independent_pairwise_oracle(self) -> None:
        rng = random.Random(1701)
        values: dict[str, tuple[object, ...]] = {
            "tenant": (0, 1, 2, "1", False, None, 1.0),
            "code": ("", "A", "B", 1, None, False),
            "site": ("north", "south", "north", None, 1),
            "owner": (0, 1, 2, True, None, "1"),
        }
        requests = (
            _request(("tenant",), "code"),
            _request(("code",), "tenant"),
            _request(("code", "tenant"), "owner"),
            _request(("code", "site", "tenant"), "owner"),
        )
        complete_values: dict[str, tuple[object, ...]] = {
            "tenant": (0, 1, 2),
            "code": ("", "A", "B"),
            "site": ("north", "south"),
            "owner": (0, 1, 2),
        }
        for index in range(80):
            dense = index // len(requests) % 2 == 0
            domains = complete_values if dense else values
            rows = tuple(
                {
                    name: rng.choice(choices)
                    for name, choices in domains.items()
                    if dense or rng.random() < 0.8
                }
                for _ in range(rng.randint(0, 24))
            )
            request = requests[index % len(requests)]
            expected = _oracle(rows, request)
            self.catalogue = _catalogue(self.estate, rows)
            measured = self._profile(request)
            with self.subTest(index=index, request=request):
                self.assertEqual(measured.counts, expected)

                reordered = list(rows)
                rng.shuffle(reordered)
                self.catalogue = _catalogue(self.estate, tuple(reordered))
                self.assertEqual(self._profile(request).counts, expected)

                if index % 5 == 0:
                    doubled = rows + rows
                    self.catalogue = _catalogue(self.estate, doubled)
                    self.assertEqual(self._profile(request).counts, _oracle(doubled, request))


if __name__ == "__main__":
    unittest.main()
