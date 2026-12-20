import unittest

from pydantic import ValidationError

from mercatura.profiling.logical_schema import (
    DateLogicalEvidence,
    DecimalLogicalEvidence,
    DecimalShape,
    LiteralLogicalEvidence,
    LogicalCounts,
    LogicalFieldProfile,
    LogicalPolicy,
    LogicalProfile,
    TimestampLogicalEvidence,
)
from mercatura.profiling.model import (
    DatasetProfile,
    FieldPresenceProfile,
    ProfilingPolicy,
)


def counts(
    valid: int = 0,
    physical: int = 0,
    syntax: int = 0,
    invalid: int = 0,
    precision: int = 0,
) -> LogicalCounts:
    return LogicalCounts(
        non_null_count=valid + physical + syntax + invalid + precision,
        valid_count=valid,
        physical_mismatch_count=physical,
        invalid_syntax_count=syntax,
        invalid_value_count=invalid,
        unsupported_precision_count=precision,
    )


def presence(
    fields: tuple[FieldPresenceProfile, ...],
    row_count: int = 5,
    policy: ProfilingPolicy | None = None,
) -> DatasetProfile:
    return DatasetProfile(
        catalogue_id="a" * 64,
        simulation_id="test-simulation",
        dataset_name="orders",
        source_system="sales",
        source_sha256="b" * 64,
        engine_version="2.0.1",
        policy=policy if policy is not None else ProfilingPolicy(),
        row_count=row_count,
        fields=fields,
    )


def field_presence(name: str) -> FieldPresenceProfile:
    return FieldPresenceProfile(
        name=name,
        row_count=5,
        present_count=4,
        missing_count=1,
        null_count=1,
    )


class TestLogicalCounts(unittest.TestCase):
    def test_disjoint_outcome_counts(self) -> None:
        result: LogicalCounts = counts(valid=4, physical=1, syntax=1, invalid=1, precision=1)
        self.assertEqual(result.non_null_count, 8)
        self.assertEqual(result.valid_rate, 0.5)
        self.assertIsNone(counts().valid_rate)
        self.assertEqual(counts(invalid=3).valid_rate, 0.0)

    def test_reject_inconsistent_population(self) -> None:
        payload = counts(valid=2).model_dump()
        for value in (1, 3):
            with (
                self.subTest(value=value),
                self.assertRaisesRegex(ValidationError, "logical outcome counts do not reconcile"),
            ):
                LogicalCounts.model_validate(payload | {"non_null_count": value})

    def test_reject_coercion_negative_values_and_missing_counts(self) -> None:
        payload = counts(valid=2).model_dump()
        for field in payload:
            for value in (-1, True, "2", 2.0):
                with self.subTest(field=field, value=value), self.assertRaises(ValidationError):
                    LogicalCounts.model_validate(payload | {field: value})

        del payload["invalid_value_count"]
        with self.assertRaises(ValidationError):
            LogicalCounts.model_validate(payload)


class TestDecimalLogicalEvidence(unittest.TestCase):
    def test_independent_integer_and_scale_maxima(self) -> None:
        evidence = DecimalLogicalEvidence(
            counts=counts(valid=7, syntax=2, invalid=2),
            shape=DecimalShape(max_integer_digits=17, max_scale=7),
        )
        self.assertIsNotNone(evidence.shape)
        assert evidence.shape is not None
        self.assertEqual(evidence.shape.required_precision, 24)
        self.assertEqual(DecimalShape(max_integer_digits=0, max_scale=0).required_precision, 1)
        self.assertEqual(DecimalShape(max_integer_digits=40, max_scale=9).required_precision, 49)
        self.assertEqual(DecimalShape(max_integer_digits=0, max_scale=7).required_precision, 7)

    def test_empty_and_entirely_invalid_populations_have_no_shape(self) -> None:
        for outcome in (counts(), counts(syntax=2)):
            with self.subTest(outcome=outcome):
                self.assertIsNone(DecimalLogicalEvidence(counts=outcome, shape=None).shape)

    def test_reject_shape_without_valid_values_and_missing_shape(self) -> None:
        shape = DecimalShape(max_integer_digits=2, max_scale=3)
        with self.assertRaisesRegex(ValidationError, "decimal shape"):
            DecimalLogicalEvidence(counts=counts(), shape=shape)

        with self.assertRaisesRegex(ValidationError, "decimal shape"):
            DecimalLogicalEvidence(counts=counts(valid=1), shape=None)

    def test_reject_target_precision_failure_in_decimal_evidence(self) -> None:
        with self.assertRaisesRegex(ValidationError, "does not impose a target precision"):
            DecimalLogicalEvidence(counts=counts(precision=1), shape=None)

    def test_reject_invalid_shapes(self) -> None:
        for payload in (
            {"max_integer_digits": -1, "max_scale": 0},
            {"max_integer_digits": 0, "max_scale": -1},
            {"max_integer_digits": True, "max_scale": 0},
            {"max_integer_digits": 0, "max_scale": "2"},
        ):
            with self.subTest(payload=payload), self.assertRaises(ValidationError):
                DecimalShape.model_validate(payload)


class TestTemporalLogicalEvidence(unittest.TestCase):
    def test_date_outcomes(self) -> None:
        evidence = DateLogicalEvidence(counts=counts(valid=2, syntax=5, invalid=2))
        self.assertEqual(evidence.counts.non_null_count, 9)
        with self.assertRaisesRegex(ValidationError, "date interpretation"):
            DateLogicalEvidence(counts=counts(precision=1))

    def test_timestamp_outcomes_from_experiment(self) -> None:
        evidence = TimestampLogicalEvidence(
            counts=counts(valid=3, invalid=1, precision=1),
            offset_aware_count=2,
            naive_count=1,
            max_fractional_digits=0,
        )
        self.assertEqual(evidence.counts.non_null_count, 5)
        self.assertEqual(evidence.counts.valid_rate, 0.6)

    def test_empty_timestamp_population(self) -> None:
        for outcome in (counts(), counts(precision=1)):
            with self.subTest(outcome=outcome):
                result = TimestampLogicalEvidence(
                    counts=outcome,
                    offset_aware_count=0,
                    naive_count=0,
                    max_fractional_digits=None,
                )
                self.assertIsNone(result.max_fractional_digits)

    def test_reject_inconsistent_offset_counts(self) -> None:
        with self.assertRaisesRegex(ValidationError, "timestamp offset counts"):
            TimestampLogicalEvidence(
                counts=counts(valid=1),
                naive_count=1,
                offset_aware_count=1,
                max_fractional_digits=6,
            )

    def test_reject_missing_or_spurious_timestamp_precision(self) -> None:
        with self.assertRaisesRegex(ValidationError, "timestamp precision"):
            TimestampLogicalEvidence(
                counts=counts(valid=1),
                naive_count=1,
                offset_aware_count=0,
                max_fractional_digits=None,
            )

        with self.assertRaisesRegex(ValidationError, "timestamp precision"):
            TimestampLogicalEvidence(
                counts=counts(),
                naive_count=0,
                offset_aware_count=0,
                max_fractional_digits=0,
            )

    def test_fractional_precision_is_bounded_and_strict(self) -> None:
        payload = TimestampLogicalEvidence(
            counts=counts(valid=1),
            naive_count=0,
            offset_aware_count=1,
            max_fractional_digits=6,
        ).model_dump()
        for value in (-1, 7, True, "6", 6.0):
            with self.subTest(value=value), self.assertRaises(ValidationError):
                TimestampLogicalEvidence.model_validate(payload | {"max_fractional_digits": value})


class TestLiteralLogicalEvidence(unittest.TestCase):
    def test_typed_values_survive_serialization(self) -> None:
        evidence = LiteralLogicalEvidence(
            counts=counts(valid=1, physical=1, invalid=1),
            allowed_values=("1", 1, True, 0, False, "OPEN"),
        )
        restored = LiteralLogicalEvidence.model_validate_json(evidence.model_dump_json())
        self.assertEqual(
            [(type(value), value) for value in restored.allowed_values],
            [(type(value), value) for value in evidence.allowed_values],
        )

    def test_reject_duplicate_typed_values(self) -> None:
        with self.assertRaisesRegex(ValidationError, "duplicate typed literal values"):
            LiteralLogicalEvidence(counts=counts(), allowed_values=(1, True, 1))

    def test_reject_empty_null_float_and_container_vocabulary(self) -> None:
        for values in ((), (None,), (1.0,), (["OPEN"],)):
            with self.subTest(values=values), self.assertRaises(ValidationError):
                LiteralLogicalEvidence.model_validate(
                    {"counts": counts(), "allowed_values": values}
                )

    def test_reject_unrelated_outcome_types(self) -> None:
        for outcome in (counts(syntax=1), counts(precision=1)):
            with (
                self.subTest(outcome=outcome),
                self.assertRaisesRegex(ValidationError, "literal membership"),
            ):
                LiteralLogicalEvidence(counts=outcome, allowed_values=("OPEN",))


class TestLogicalFieldProfile(unittest.TestCase):
    def test_measured_and_skipped_fields(self) -> None:
        measured = LogicalFieldProfile(name="day", evidence=DateLogicalEvidence(counts=counts()))
        self.assertIsNone(measured.skip_reason)
        for reason in ("UNDECLARED", "NOT_APPLICABLE", "UNSUPPORTED_DECLARATION"):
            with self.subTest(reason=reason):
                skipped = LogicalFieldProfile.model_validate(
                    {"name": "other", "skip_reason": reason}
                )
                self.assertIsNone(skipped.evidence)

    def test_reject_ambiguous_or_missing_assessments(self) -> None:
        with self.assertRaisesRegex(ValidationError, "exactly one"):
            LogicalFieldProfile(name="day")

        with self.assertRaisesRegex(ValidationError, "exactly one"):
            LogicalFieldProfile(
                name="day",
                evidence=DateLogicalEvidence(counts=counts()),
                skip_reason="NOT_APPLICABLE",
            )

    def test_reject_unknown_discriminator(self) -> None:
        with self.assertRaises(ValidationError):
            LogicalFieldProfile.model_validate(
                {"name": "day", "evidence": {"kind": "float", "counts": counts()}}
            )


class TestLogicalProfile(unittest.TestCase):
    def setUp(self) -> None:
        self.fields = (
            LogicalFieldProfile(
                name="amount",
                evidence=DecimalLogicalEvidence(
                    counts=counts(valid=2, syntax=1),
                    shape=DecimalShape(max_integer_digits=2, max_scale=3),
                ),
            ),
            LogicalFieldProfile(name="day", evidence=DateLogicalEvidence(counts=counts(valid=3))),
            LogicalFieldProfile(
                name="created",
                evidence=TimestampLogicalEvidence(
                    counts=counts(valid=2, precision=1),
                    naive_count=1,
                    offset_aware_count=1,
                    max_fractional_digits=6,
                ),
            ),
            LogicalFieldProfile(
                name="status",
                evidence=LiteralLogicalEvidence(
                    counts=counts(valid=2, invalid=1), allowed_values=("OPEN", "CLOSED")
                ),
            ),
            LogicalFieldProfile(name="description", skip_reason="NOT_APPLICABLE"),
        )
        self.presence = presence(tuple(field_presence(field.name) for field in self.fields))
        self.policy = LogicalPolicy()

    def test_round_trip_and_lookup(self) -> None:
        result = LogicalProfile(policy=self.policy, presence=self.presence, fields=self.fields)
        restored = LogicalProfile.model_validate_json(result.model_dump_json())
        self.assertEqual(restored, result)
        self.assertEqual(restored.qualified_name, "sales.orders")
        self.assertEqual(restored.row_count, 5)
        self.assertEqual(restored.field_count, 5)
        self.assertEqual(restored.get_field("amount"), self.fields[0])
        self.assertIsInstance(restored.get_field("day").evidence, DateLogicalEvidence)
        self.assertIsInstance(restored.get_field("created").evidence, TimestampLogicalEvidence)
        self.assertIsInstance(restored.get_field("status").evidence, LiteralLogicalEvidence)
        self.assertEqual(restored.get_field("description").skip_reason, "NOT_APPLICABLE")
        with self.assertRaisesRegex(KeyError, "unknown logical field"):
            restored.get_field("missing")

    def test_empty_dataset_preserves_explicit_assessment(self) -> None:
        empty = presence(
            (
                FieldPresenceProfile(
                    name="amount", row_count=0, present_count=0, missing_count=0, null_count=0
                ),
            ),
            row_count=0,
        )
        result = LogicalProfile(
            policy=self.policy,
            presence=empty,
            fields=(
                LogicalFieldProfile(
                    name="amount", evidence=DecimalLogicalEvidence(counts=counts(), shape=None)
                ),
            ),
        )
        self.assertEqual(result.row_count, 0)

    def test_reject_presence_policy_mismatch(self) -> None:
        with self.assertRaisesRegex(ValidationError, "presence execution policy mismatch"):
            LogicalProfile(
                policy=LogicalPolicy(presence_policy=ProfilingPolicy(threads=3)),
                presence=self.presence,
                fields=self.fields,
            )

    def test_reject_duplicate_fields(self) -> None:
        with self.assertRaisesRegex(ValidationError, "duplicate logical field"):
            LogicalProfile(
                policy=self.policy,
                presence=self.presence,
                fields=(*self.fields, self.fields[0]),
            )

    def test_reject_omitted_or_extra_fields(self) -> None:
        for fields in (
            self.fields[:-1],
            (*self.fields, LogicalFieldProfile(name="extra", skip_reason="UNDECLARED")),
        ):
            with (
                self.subTest(fields=fields),
                self.assertRaisesRegex(ValidationError, "logical field coverage mismatch"),
            ):
                LogicalProfile(policy=self.policy, presence=self.presence, fields=fields)

    def test_reject_wrong_non_null_denominator(self) -> None:
        wrong = LogicalFieldProfile(
            name="amount",
            evidence=DecimalLogicalEvidence(
                counts=counts(valid=4),
                shape=DecimalShape(max_integer_digits=2, max_scale=0),
            ),
        )
        with self.assertRaisesRegex(ValidationError, "logical population mismatch: amount"):
            LogicalProfile(
                policy=self.policy,
                presence=self.presence,
                fields=(wrong, *self.fields[1:]),
            )

    def test_policy_is_versioned_and_frozen(self) -> None:
        with self.assertRaises(ValidationError):
            LogicalPolicy.model_validate({"policy_version": "future"})
        with self.assertRaises(ValidationError):
            LogicalPolicy.model_validate({"unknown_option": True})
        with self.assertRaises(ValidationError):
            self.policy.__setattr__("presence_policy", ProfilingPolicy(threads=3))
