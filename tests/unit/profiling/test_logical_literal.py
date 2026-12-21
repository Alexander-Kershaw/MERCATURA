import random
import unittest

from pydantic import ValidationError

from mercatura.profiling.logical_literal import (
    LiteralInterpreter,
    merge_literal_evidence,
    profile_literal_values,
)
from mercatura.profiling.logical_outcomes import LogicalOutcome
from mercatura.profiling.logical_schema import LiteralLogicalEvidence, NonNullLiteral


class TestLiteralInterpreter(unittest.TestCase):
    def test_typed_membership_never_coerces_values(self) -> None:
        boolean = LiteralInterpreter((True,))
        self.assertIs(boolean.interpret(True), LogicalOutcome.VALID)
        self.assertIs(boolean.interpret(False), LogicalOutcome.INVALID_VALUE)
        self.assertIs(boolean.interpret(1), LogicalOutcome.PHYSICAL_MISMATCH)

        integer = LiteralInterpreter((1, 0))
        self.assertIs(integer.interpret(1), LogicalOutcome.VALID)
        self.assertIs(integer.interpret(True), LogicalOutcome.PHYSICAL_MISMATCH)
        self.assertIs(integer.interpret(False), LogicalOutcome.PHYSICAL_MISMATCH)
        self.assertIs(integer.interpret(1.0), LogicalOutcome.PHYSICAL_MISMATCH)
        self.assertIs(integer.interpret("1"), LogicalOutcome.PHYSICAL_MISMATCH)

    def test_mixed_vocabulary_keeps_boolean_and_integer_keys_distinct(self) -> None:
        interpreter = LiteralInterpreter((True, 0, "1", "OPEN"))
        for value in (True, 0, "1", "OPEN"):
            with self.subTest(value=value):
                self.assertIs(interpreter.interpret(value), LogicalOutcome.VALID)
        for value in (False, 1, "open", " OPEN", "OPEN "):
            with self.subTest(value=value):
                self.assertIs(interpreter.interpret(value), LogicalOutcome.INVALID_VALUE)
        for value in (1.0, [], {}):
            with self.subTest(value=value):
                self.assertIs(interpreter.interpret(value), LogicalOutcome.PHYSICAL_MISMATCH)

    def test_typed_vocabulary_preserves_both_values_and_declared_order(self) -> None:
        interpreter = LiteralInterpreter((True, 1, False, 0, "1", ""))
        self.assertEqual(
            tuple((type(value), value) for value in interpreter.allowed_values),
            ((bool, True), (int, 1), (bool, False), (int, 0), (str, "1"), (str, "")),
        )
        for value in interpreter.allowed_values:
            self.assertIs(interpreter.interpret(value), LogicalOutcome.VALID)

    def test_null_is_a_caller_error(self) -> None:
        with self.assertRaisesRegex(ValueError, "non-null observation"):
            profile_literal_values((None,), ("OPEN",))

    def test_vocabulary_validation_even_for_empty_population(self) -> None:
        for values in ((), (1, 1), ("OPEN", "OPEN")):
            with self.subTest(values=values), self.assertRaises(ValidationError):
                profile_literal_values((), values)

        for malformed in ((None,), (1.0,), ([],)):
            with self.subTest(malformed=malformed), self.assertRaises(ValidationError):
                LiteralInterpreter(malformed)  # pyright: ignore[reportArgumentType]


class TestLiteralPopulation(unittest.TestCase):
    def test_population_counts_and_typed_json_roundtrip(self) -> None:
        vocabulary = (True, 0, "1")
        evidence = profile_literal_values((True, 1, "1", False, 0, 1.0, [], {}), vocabulary)
        self.assertEqual(evidence.counts.non_null_count, 8)
        self.assertEqual(evidence.counts.valid_count, 3)
        self.assertEqual(evidence.counts.physical_mismatch_count, 3)
        self.assertEqual(evidence.counts.invalid_value_count, 2)
        self.assertEqual(evidence.counts.invalid_syntax_count, 0)
        self.assertEqual(evidence.counts.unsupported_precision_count, 0)
        restored = LiteralLogicalEvidence.model_validate_json(evidence.model_dump_json())
        self.assertEqual(evidence.counts, restored.counts)
        self.assertEqual(
            [(type(value), value) for value in evidence.allowed_values],
            [(type(value), value) for value in restored.allowed_values],
        )

    def test_literal_merge_counts_and_identity(self) -> None:
        vocabulary = (1, True, "OPEN")
        a = profile_literal_values((1, True, "CLOSED"), vocabulary)
        b = profile_literal_values(("OPEN", 1.0, {}), vocabulary)
        empty = profile_literal_values((), vocabulary)
        whole = profile_literal_values((1, True, "CLOSED", "OPEN", 1.0, {}), vocabulary)
        self.assertEqual(merge_literal_evidence((a, empty, b), vocabulary), whole)
        self.assertEqual(merge_literal_evidence((b, a), vocabulary), whole)
        self.assertEqual(merge_literal_evidence((), vocabulary), empty)
        self.assertIsNone(empty.counts.valid_rate)

    def test_merge_rejects_dissimilar_typed_or_ordered_vocabularies(self) -> None:
        for actual, expected in (
            ((True,), (1,)),
            ((1,), (True,)),
            ((False,), (0,)),
            (("OPEN",), ("CLOSED",)),
            ((1, True), (True, 1)),
        ):
            with self.subTest(actual=actual, expected=expected):
                evidence = profile_literal_values((), actual)
                with self.assertRaisesRegex(ValueError, "literal partition vocabulary mismatch"):
                    merge_literal_evidence((evidence,), expected)

    def test_seeded_typed_membership_oracle_and_partition_merge(self) -> None:
        generator = random.Random(46129)
        candidates: tuple[NonNullLiteral, ...] = (True, False, 1, 0, 2, "1", "", "OPEN")
        possible: tuple[object, ...] = (*candidates, 1.0, [], {}, "OTHER")
        for _ in range(100):
            vocabulary = tuple(generator.sample(candidates, generator.randint(1, len(candidates))))
            observations = generator.choices(possible, k=generator.randint(0, 30))
            actual = profile_literal_values(observations, vocabulary)
            expected = sum(
                any(type(value) is type(member) and value == member for member in vocabulary)
                for value in observations
            )
            self.assertEqual(actual.counts.valid_count, expected)
            split = generator.randrange(len(observations) + 1)
            partitions = (
                profile_literal_values(observations[:split], vocabulary),
                profile_literal_values(observations[split:], vocabulary),
            )
            self.assertEqual(merge_literal_evidence(partitions, vocabulary), actual)
