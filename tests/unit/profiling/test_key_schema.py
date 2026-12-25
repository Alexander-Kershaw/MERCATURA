import unittest
from itertools import product

from pydantic import ValidationError

from mercatura.profiling.key_schema import (
    KeyColumn,
    KeyCounts,
    KeyDiscoveryPolicy,
    KeyDiscoveryProfile,
    KeyEvidence,
    KeyKind,
)
from mercatura.profiling.model import DatasetProfile, FieldPresenceProfile, ProfilingPolicy


def counts(
    *,
    eligible: int = 0,
    distinct: int = 0,
    groups: int = 0,
    missing: int = 0,
    null: int = 0,
    mismatch: int = 0,
) -> KeyCounts:
    return KeyCounts(
        row_count=eligible + missing + null + mismatch,
        missing_row_count=missing,
        null_row_count=null,
        physical_mismatch_row_count=mismatch,
        eligible_row_count=eligible,
        distinct_tuple_count=distinct,
        duplicate_group_count=groups,
    )


def evidence(
    result: KeyCounts,
    names: tuple[str, ...] = ("id",),
    *,
    kind: KeyKind = "integer",
) -> KeyEvidence:
    return KeyEvidence(
        columns=tuple(KeyColumn(name=name, kind=kind) for name in names),
        counts=result,
    )


def field(name: str, rows: int, missing: int = 0, null: int = 0) -> FieldPresenceProfile:
    return FieldPresenceProfile(
        name=name,
        row_count=rows,
        present_count=rows - missing,
        missing_count=missing,
        null_count=null,
    )


def presence(
    *fields: FieldPresenceProfile,
    rows: int = 5,
    policy: ProfilingPolicy | None = None,
) -> DatasetProfile:
    return DatasetProfile(
        catalogue_id="a" * 64,
        simulation_id="test-simulation",
        dataset_name="orders",
        source_system="sales",
        source_sha256="b" * 64,
        engine_version="test",
        policy=policy if policy is not None else ProfilingPolicy(),
        row_count=rows,
        fields=fields,
    )


class TestKeyPolicy(unittest.TestCase):
    def test_defaults_and_strict_limits(self) -> None:
        policy = KeyDiscoveryPolicy()
        self.assertEqual(policy.max_key_width, 2)
        self.assertEqual(policy.max_assessments, 256)
        self.assertEqual(KeyDiscoveryPolicy.model_validate_json(policy.model_dump_json()), policy)
        for name, invalid in (
            ("max_key_width", 0),
            ("max_key_width", 4),
            ("max_key_width", True),
            ("max_key_width", "2"),
            ("max_assessments", 0),
            ("max_assessments", 4097),
            ("max_assessments", 2.0),
            ("identity_policy", "coerce-to-string"),
            ("eligibility_policy", "null-equals-value"),
            ("policy_version", "unknown"),
            ("unexpected", 1),
        ):
            with self.subTest(name=name, invalid=invalid), self.assertRaises(ValidationError):
                KeyDiscoveryPolicy.model_validate(policy.model_dump() | {name: invalid})


class TestKeyCounts(unittest.TestCase):
    def test_duplicate_group_measures_and_rates(self) -> None:
        # Three eligible tuple groups have frequencies 3, 2 and 1.
        result = counts(eligible=6, distinct=3, groups=2, missing=1, null=2, mismatch=1)
        self.assertEqual(result.row_count, 10)
        self.assertEqual(result.duplicate_excess_count, 3)
        self.assertEqual(result.duplicate_row_count, 5)
        self.assertEqual(result.singleton_group_count, 1)
        self.assertEqual(result.eligible_rate, 0.6)
        self.assertEqual(result.distinctness_rate, 0.5)
        self.assertEqual(result.status, "DUPLICATE")

    def test_empty_ineligible_and_observed_unique(self) -> None:
        empty = counts()
        self.assertEqual(empty.status, "EMPTY_POPULATION")
        self.assertIsNone(empty.eligible_rate)
        self.assertIsNone(empty.distinctness_rate)
        unavailable = counts(missing=2, null=1, mismatch=1)
        self.assertEqual(unavailable.status, "INCOMPLETE")
        self.assertEqual(unavailable.eligible_rate, 0.0)
        self.assertIsNone(unavailable.distinctness_rate)
        partial = counts(eligible=2, distinct=2, null=1)
        self.assertEqual(partial.status, "INCOMPLETE")
        self.assertEqual(partial.distinctness_rate, 1.0)
        complete = counts(eligible=2, distinct=2)
        self.assertEqual(complete.status, "OBSERVED_UNIQUE")
        self.assertEqual(complete.duplicate_row_count, 0)
        self.assertEqual(complete.singleton_group_count, 2)
        self.assertEqual(complete.eligible_rate, 1.0)

    def test_reject_impossible_counts_and_coercion(self) -> None:
        result = counts(eligible=6, distinct=3, groups=2).model_dump()
        for name in result:
            for invalid in (-1, True, "2", 2.0):
                with self.subTest(name=name, invalid=invalid), self.assertRaises(ValidationError):
                    KeyCounts.model_validate(result | {name: invalid})

        for values, message in (
            ({"row_count": 7}, "eligibility counts"),
            ({"distinct_tuple_count": 7}, "distinct tuple count"),
            ({"distinct_tuple_count": 0}, "distinct tuple count"),
            ({"duplicate_group_count": 4}, "duplicate group count"),
            ({"distinct_tuple_count": 5}, "duplicate group count"),
            ({"duplicate_group_count": 0}, "duplicate group count"),
        ):
            with self.subTest(values=values), self.assertRaisesRegex(ValidationError, message):
                KeyCounts.model_validate(result | values)

        with self.assertRaisesRegex(ValidationError, "distinct tuple count"):
            KeyCounts.model_validate(counts().model_dump() | {"distinct_tuple_count": 1})

    def test_exhaustive_small_group_count_feasibility(self) -> None:
        # Enumerating concrete populations is independent of the algebraic validator.
        feasible: set[tuple[int, int, int]] = set()
        for size in range(5):
            for population in product(range(4), repeat=size):
                frequencies = [population.count(value) for value in set(population)]
                feasible.add((size, len(frequencies), sum(n > 1 for n in frequencies)))

        for size, distinct, groups in product(range(5), repeat=3):
            with self.subTest(size=size, distinct=distinct, groups=groups):
                if (size, distinct, groups) in feasible:
                    result = counts(eligible=size, distinct=distinct, groups=groups)
                    self.assertEqual(
                        result.duplicate_row_count + result.singleton_group_count,
                        size,
                    )
                else:
                    with self.assertRaises(ValidationError):
                        counts(eligible=size, distinct=distinct, groups=groups)


class TestKeyEvidence(unittest.TestCase):
    def test_column_identity_and_round_trip(self) -> None:
        result = KeyEvidence(
            columns=(
                KeyColumn(name="market", kind="string"),
                KeyColumn(name="product_id", kind="integer"),
            ),
            counts=counts(eligible=5, distinct=5),
        )
        self.assertEqual(result.column_names, ("market", "product_id"))
        self.assertEqual(KeyEvidence.model_validate_json(result.model_dump_json()), result)
        with self.assertRaises(ValidationError):
            KeyColumn.model_validate({"name": "", "kind": "integer"})
        with self.assertRaises(ValidationError):
            KeyColumn.model_validate({"name": "id", "kind": "boolean"})
        with self.assertRaises(ValidationError):
            KeyColumn.model_validate({"name": 1, "kind": "integer"})

    def test_reject_empty_duplicate_and_unsorted_columns(self) -> None:
        result = counts()
        with self.assertRaises(ValidationError):
            evidence(result, ())
        with self.assertRaisesRegex(ValidationError, "duplicate key column names"):
            evidence(result, ("id", "id"))
        with self.assertRaisesRegex(ValidationError, "sorted by name"):
            evidence(result, ("z", "a"))


class TestKeyDiscoveryProfile(unittest.TestCase):
    def test_assessments_and_snapshot_identity(self) -> None:
        physical = presence(field("id", 5), field("market", 5, missing=1, null=1))
        first = evidence(counts(eligible=5, distinct=5))
        second = evidence(counts(eligible=3, distinct=3, missing=1, null=1), ("id", "market"))
        result = KeyDiscoveryProfile(
            policy=KeyDiscoveryPolicy(),
            presence=physical,
            assessments=(first, second),
        )
        self.assertEqual(result.qualified_name, "sales.orders")
        self.assertEqual(result.presence.source_sha256, "b" * 64)
        self.assertEqual(KeyDiscoveryProfile.model_validate_json(result.model_dump_json()), result)
        with self.assertRaises(ValidationError):
            result.policy.max_key_width = 3  # type: ignore[misc]

    def test_no_assessments_is_not_a_negative_result(self) -> None:
        result = KeyDiscoveryProfile(
            policy=KeyDiscoveryPolicy(),
            presence=presence(field("id", 5)),
            assessments=(),
        )
        self.assertEqual(result.assessments, ())

    def test_empty_snapshot(self) -> None:
        result = KeyDiscoveryProfile(
            policy=KeyDiscoveryPolicy(),
            presence=presence(field("id", 0), rows=0),
            assessments=(evidence(counts()),),
        )
        self.assertEqual(result.assessments[0].counts.status, "EMPTY_POPULATION")

    def test_reject_identity_scope_and_order_violations(self) -> None:
        physical = presence(field("id", 5), field("market", 5))
        result = counts(eligible=5, distinct=5)
        first = evidence(result)
        second = evidence(result, ("market",))
        composite = evidence(result, ("id", "market"))
        for policy, assessments, message in (
            (
                KeyDiscoveryPolicy(presence_policy=ProfilingPolicy(threads=1)),
                (first,),
                "presence execution policy mismatch",
            ),
            (KeyDiscoveryPolicy(max_assessments=1), (first, second), "assessment budget"),
            (KeyDiscoveryPolicy(), (first, first), "duplicate key assessment"),
            (KeyDiscoveryPolicy(max_key_width=1), (composite,), "width exceeds policy"),
            (
                KeyDiscoveryPolicy(),
                (evidence(counts(eligible=2, distinct=2)),),
                "row count differs",
            ),
            (
                KeyDiscoveryPolicy(),
                (evidence(result, ("unknown",)),),
                "column absent",
            ),
            (
                KeyDiscoveryPolicy(),
                (first, evidence(result, ("id", "market"), kind="string")),
                "inconsistent expected",
            ),
            (KeyDiscoveryPolicy(), (second, first), "sorted by width"),
        ):
            with self.subTest(message=message), self.assertRaisesRegex(ValidationError, message):
                KeyDiscoveryProfile(policy=policy, presence=physical, assessments=assessments)

    def test_single_column_exact_presence_counts(self) -> None:
        physical = presence(field("id", 5, missing=1, null=2))
        for result, message in (
            (counts(eligible=3, distinct=3, missing=0, null=2), "missing population"),
            (counts(eligible=1, distinct=1, missing=2, null=2), "missing population"),
            (counts(eligible=3, distinct=3, missing=1, null=1), "null population"),
            (counts(eligible=1, distinct=1, missing=1, null=3), "null population"),
        ):
            with self.subTest(result=result), self.assertRaisesRegex(ValidationError, message):
                KeyDiscoveryProfile(
                    policy=KeyDiscoveryPolicy(),
                    presence=physical,
                    assessments=(evidence(result),),
                )

        result = KeyDiscoveryProfile(
            policy=KeyDiscoveryPolicy(),
            presence=physical,
            assessments=(evidence(counts(eligible=1, distinct=1, missing=1, null=2, mismatch=1)),),
        )
        self.assertEqual(result.assessments[0].counts.status, "INCOMPLETE")

    def test_composite_presence_uses_union_bounds_not_marginal_sum(self) -> None:
        physical = presence(
            field("id", 5, missing=1, null=1),
            field("market", 5, missing=1, null=1),
        )
        for result in (
            # The two missing sets and the two null sets coincide.
            counts(eligible=3, distinct=3, missing=1, null=1),
            # Missing and null sets are entirely disjoint.
            counts(eligible=1, distinct=1, missing=2, null=2),
            # Each field's missing set overlaps the other's null set.
            counts(eligible=3, distinct=3, missing=2, null=0),
        ):
            with self.subTest(result=result):
                KeyDiscoveryProfile(
                    policy=KeyDiscoveryPolicy(),
                    presence=physical,
                    assessments=(evidence(result, ("id", "market")),),
                )

        no_nulls = presence(field("id", 5, missing=1), field("market", 5, missing=1))
        with self.assertRaisesRegex(ValidationError, "null population"):
            KeyDiscoveryProfile(
                policy=KeyDiscoveryPolicy(),
                presence=no_nulls,
                assessments=(
                    evidence(counts(eligible=3, distinct=3, missing=1, null=1), ("id", "market")),
                ),
            )
