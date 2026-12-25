import unittest
from collections.abc import Iterator
from itertools import product

from pydantic import ValidationError

from mercatura.profiling.dependency_schema import (
    DependencySnapshot,
    FunctionalDependencyCounts,
    FunctionalDependencyProfile,
    FunctionalDependencyRequest,
)


def request() -> FunctionalDependencyRequest:
    return FunctionalDependencyRequest(
        qualified_name="oms.order_items",
        determinant_columns=("line_number", "order_id"),
        dependent_column="product_id",
    )


def counts(
    n: int,
    groups: int,
    repeated: int,
    combined: int,
    violating: int,
    affected: int,
    *,
    missing: int = 0,
    null: int = 0,
    mismatch: int = 0,
) -> FunctionalDependencyCounts:
    return FunctionalDependencyCounts(
        row_count=n + missing + null + mismatch,
        missing_row_count=missing,
        null_row_count=null,
        physical_mismatch_row_count=mismatch,
        eligible_row_count=n,
        distinct_determinant_count=groups,
        repeated_determinant_group_count=repeated,
        distinct_combined_tuple_count=combined,
        violating_group_count=violating,
        violating_row_count=affected,
    )


def profile() -> FunctionalDependencyProfile:
    return FunctionalDependencyProfile(
        request=request(),
        snapshot=DependencySnapshot(
            catalogue_id="a" * 64,
            simulation_id="simulation-example",
            qualified_name="oms.order_items",
            source_sha256="b" * 64,
            file_size_bytes=1000,
            row_count=7,
        ),
        determinant_kinds=("integer", "string"),
        dependent_kind="string",
        counts=counts(7, 3, 2, 4, 1, 3),
    )


def partitions(total: int, minimum: int = 1) -> Iterator[tuple[int, ...]]:
    if total == 0:
        yield ()
        return

    for first in range(minimum, total + 1):
        for rest in partitions(total - first, first):
            yield (first, *rest)


def feasible_populations(n: int) -> set[tuple[int, int, int, int, int]]:
    result: set[tuple[int, int, int, int, int]] = set()
    for determinant_sizes in partitions(n):
        for dependent_groups in product(*(tuple(partitions(size)) for size in determinant_sizes)):
            result.add(
                (
                    len(determinant_sizes),
                    sum(size > 1 for size in determinant_sizes),
                    sum(len(group) for group in dependent_groups),
                    sum(len(group) > 1 for group in dependent_groups),
                    sum(sum(group) for group in dependent_groups if len(group) > 1),
                )
            )

    return result


class TestFunctionalDependencyRequest(unittest.TestCase):
    def test_request_round_trip_and_direction(self) -> None:
        value = request()
        self.assertEqual(
            FunctionalDependencyRequest.model_validate_json(value.model_dump_json()), value
        )
        reverse = FunctionalDependencyRequest(
            qualified_name=value.qualified_name,
            determinant_columns=(value.dependent_column,),
            dependent_column="order_id",
        )
        self.assertNotEqual(value, reverse)

    def test_invalid_request_shapes(self) -> None:
        for changes in (
            {"qualified_name": ""},
            {"determinant_columns": ()},
            {"determinant_columns": ("a", "b", "c", "d")},
            {"determinant_columns": ("order_id", "line_number")},
            {"determinant_columns": ("order_id", "order_id")},
            {"determinant_columns": ("product_id",)},
            {"determinant_columns": ("",)},
            {"determinant_columns": (1,)},
            {"dependent_column": ""},
            {"dependent_column": 1},
            {"unexpected": "field"},
        ):
            with self.subTest(changes=changes), self.assertRaises(ValidationError):
                FunctionalDependencyRequest.model_validate(request().model_dump() | changes)


class TestFunctionalDependencyCounts(unittest.TestCase):
    def test_conflicting_groups_are_not_duplicate_pairs(self) -> None:
        value = counts(7, 3, 2, 4, 1, 3)
        self.assertEqual(value.status, "VIOLATED")
        self.assertFalse(value.holds_on_eligible_rows)
        self.assertFalse(value.vacuous_on_eligible_rows)
        self.assertEqual(value.singleton_determinant_group_count, 1)
        self.assertEqual(value.nonviolating_group_count, 2)
        self.assertEqual(value.nonviolating_row_count, 4)
        self.assertEqual(value.eligible_rate, 1.0)
        self.assertEqual(value.violating_group_rate, 1 / 3)
        self.assertEqual(value.violating_row_rate, 3 / 7)
        self.assertEqual(
            FunctionalDependencyCounts.model_validate_json(value.model_dump_json()), value
        )

    def test_complete_observation_with_repeat_support(self) -> None:
        value = counts(5, 2, 2, 2, 0, 0)
        self.assertEqual(value.status, "OBSERVED_HOLDS")
        self.assertTrue(value.holds_on_eligible_rows)
        self.assertFalse(value.vacuous_on_eligible_rows)
        self.assertEqual(value.violating_group_rate, 0.0)
        self.assertEqual(value.violating_row_rate, 0.0)

    def test_vacuity_is_explicit(self) -> None:
        value = counts(4, 4, 0, 4, 0, 0)
        self.assertEqual(value.status, "OBSERVED_HOLDS")
        self.assertTrue(value.holds_on_eligible_rows)
        self.assertTrue(value.vacuous_on_eligible_rows)
        self.assertEqual(value.singleton_determinant_group_count, 4)

    def test_empty_and_no_eligible_are_distinct(self) -> None:
        empty = counts(0, 0, 0, 0, 0, 0)
        excluded = counts(0, 0, 0, 0, 0, 0, missing=1, null=1, mismatch=1)
        self.assertEqual(empty.status, "EMPTY_POPULATION")
        self.assertIsNone(empty.eligible_rate)
        self.assertEqual(excluded.status, "NO_ELIGIBLE_ROWS")
        self.assertEqual(excluded.eligible_rate, 0.0)
        for value in (empty, excluded):
            self.assertIsNone(value.holds_on_eligible_rows)
            self.assertIsNone(value.vacuous_on_eligible_rows)
            self.assertIsNone(value.violating_group_rate)
            self.assertIsNone(value.violating_row_rate)

    def test_incomplete_support_and_decisive_counterexample(self) -> None:
        incomplete = counts(3, 1, 1, 1, 0, 0, null=1)
        self.assertTrue(incomplete.holds_on_eligible_rows)
        self.assertEqual(incomplete.status, "INCOMPLETE")
        self.assertEqual(incomplete.eligible_rate, 0.75)
        contradicted = counts(3, 1, 1, 2, 1, 3, missing=1, null=1, mismatch=1)
        self.assertEqual(contradicted.status, "VIOLATED")
        self.assertFalse(contradicted.holds_on_eligible_rows)
        self.assertEqual(contradicted.eligible_rate, 0.5)

    def test_strict_counts_and_partition_rejection(self) -> None:
        value = counts(7, 3, 2, 4, 1, 3)
        for name, original in value.model_dump().items():
            for invalid in (True, -1, str(original), float(original)):
                with self.subTest(name=name, invalid=invalid), self.assertRaises(ValidationError):
                    FunctionalDependencyCounts.model_validate(value.model_dump() | {name: invalid})

        for change in ({"row_count": 8}, {"missing_row_count": 1}, {"unexpected": 0}):
            with self.subTest(change=change), self.assertRaises(ValidationError):
                FunctionalDependencyCounts.model_validate(value.model_dump() | change)

    def test_small_populations_against_constructive_oracle(self) -> None:
        for n in range(7):
            feasible = feasible_populations(n)
            for combination in product(range(n + 1), repeat=5):
                groups, repeated, combined, violating, affected = combination
                try:
                    counts(n, groups, repeated, combined, violating, affected)
                except ValidationError:
                    accepted = False
                else:
                    accepted = True

                self.assertEqual(accepted, combination in feasible, (n, combination))


class TestFunctionalDependencyProfile(unittest.TestCase):
    def test_snapshot_bound_round_trip(self) -> None:
        value = profile()
        self.assertEqual(
            FunctionalDependencyProfile.model_validate_json(value.model_dump_json()), value
        )
        self.assertEqual(value.policy_version, "mercatura-functional-dependency-v1")
        self.assertEqual(value.counts.status, "VIOLATED")

    def test_incompatible_identity_policy_or_population(self) -> None:
        value = profile()
        for changes in (
            {"snapshot": value.snapshot.model_dump() | {"qualified_name": "oms.orders"}},
            {"snapshot": value.snapshot.model_dump() | {"row_count": 8}},
            {"determinant_kinds": ("integer",)},
            {"determinant_kinds": ("integer", "decimal")},
            {"dependent_kind": "boolean"},
            {"schema_version": 2},
            {"schema_version": True},
            {"schema_version": 1.0},
            {"schema_version": "1"},
            {"policy_version": "v2"},
            {"identity_policy": "coerce-to-string"},
            {"eligibility_policy": "null-equals-value"},
            {"unexpected": 0},
        ):
            with self.subTest(changes=changes), self.assertRaises(ValidationError):
                FunctionalDependencyProfile.model_validate(value.model_dump() | changes)

    def test_snapshot_strict_identity(self) -> None:
        value = profile().snapshot
        for changes in (
            {"catalogue_id": "a" * 63},
            {"source_sha256": "F" * 64},
            {"simulation_id": ""},
            {"qualified_name": ""},
            {"row_count": True},
            {"file_size_bytes": -1},
        ):
            with self.subTest(changes=changes), self.assertRaises(ValidationError):
                DependencySnapshot.model_validate(value.model_dump() | changes)

    def test_models_are_frozen(self) -> None:
        value = profile()
        for model, attribute, replacement in (
            (value, "dependent_kind", "integer"),
            (value.request, "dependent_column", "sku"),
            (value.snapshot, "row_count", 9),
            (value.counts, "row_count", 9),
        ):
            with self.subTest(attribute=attribute), self.assertRaises(ValidationError):
                setattr(model, attribute, replacement)


if __name__ == "__main__":
    unittest.main()
