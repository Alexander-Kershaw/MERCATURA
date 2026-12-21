import random
import unittest
from decimal import Decimal, Inexact, Overflow, Rounded, localcontext
from fractions import Fraction

from mercatura.profiling.logical_decimal import (
    MAX_ABS_WRITTEN_EXPONENT,
    MAX_DECIMAL_TEXT_LENGTH,
    DecimalFailure,
    DecimalResourceLimitError,
    decimal_dimensions,
    interpret_decimal,
    merge_decimal_evidence,
    profile_decimal_values,
)
from mercatura.profiling.logical_schema import DecimalShape, LogicalCounts


class TestDecimalInterpretation(unittest.TestCase):
    def test_exact_ascii_decimal_grammar(self) -> None:
        for text in (
            "12.30",
            "12.345",
            "0.001",
            "1E-7",
            "1.2E+3",
            "0012.30",
            "99999999999999999.99",
            "+.5",
            "-1.",
            "+000",
            "-0.00",
            "3e+0002",
        ):
            with self.subTest(text=text):
                interpreted = interpret_decimal(text)
                self.assertIsInstance(interpreted, Decimal)
                assert isinstance(interpreted, Decimal)
                self.assertEqual(interpreted.as_tuple(), Decimal(text).as_tuple())

    def test_invalid_syntax_no_coercion_or_trimming(self) -> None:
        for text in (
            "",
            "12.3O",
            " 12.30",
            "12.30 ",
            "1\n",
            "1\t",
            "1_000",
            "1,000.00",
            "\u0661\u0662.\u0663",
            "\uff11\uff12.\uff13",
            "\u22121",
            ".",
            "+",
            "1e",
            "1e+-2",
            "1..2",
            "0x1",
            "NaN ",
            "nan_1",
            "1\x00",
        ):
            with self.subTest(text=text):
                self.assertIs(interpret_decimal(text), DecimalFailure.INVALID_SYNTAX)

    def test_recognized_nonfinite_tokens_are_invalid_values(self) -> None:
        for text in ("NaN", "+NaN1", "-sNaN2", "inf", "-INF", "Infinity", "+inFiniTy"):
            with self.subTest(text=text):
                self.assertIs(interpret_decimal(text), DecimalFailure.INVALID_VALUE)

    def test_physical_mismatch_is_distinct_from_invalid_syntax(self) -> None:
        for value in (12, 12.3, True, False, Decimal("12.30"), {}, [], b"12.30"):
            with self.subTest(value=value):
                self.assertIs(interpret_decimal(value), DecimalFailure.PHYSICAL_MISMATCH)

    def test_null_population_is_the_callers_responsibility(self) -> None:
        with self.assertRaisesRegex(ValueError, "non-null observation"):
            interpret_decimal(None)
        with self.assertRaisesRegex(ValueError, "non-null observation"):
            profile_decimal_values(["1", None, "2"])

    def test_context_precision_rounding_and_exponent_range_do_not_change_results(self) -> None:
        value = "12345678901234567890.123456789e+3"
        expected = Decimal(value).as_tuple()
        with localcontext() as context:
            context.prec = 2
            context.Emax = 2
            context.Emin = -2
            context.traps[Inexact] = True
            context.traps[Rounded] = True
            context.traps[Overflow] = True
            result = interpret_decimal(value)
            assert isinstance(result, Decimal)
            self.assertEqual(result.as_tuple(), expected)
            self.assertEqual(decimal_dimensions(result), (23, 6))

    def test_input_length_limit_is_inclusive(self) -> None:
        boundary = "0" * MAX_DECIMAL_TEXT_LENGTH
        actual = interpret_decimal(boundary)
        assert isinstance(actual, Decimal)
        self.assertTrue(actual.is_zero())

        for text in ("1" * (MAX_DECIMAL_TEXT_LENGTH + 1), "x" * (MAX_DECIMAL_TEXT_LENGTH + 1)):
            with (
                self.subTest(prefix=text[0]),
                self.assertRaisesRegex(DecimalResourceLimitError, "text length"),
            ):
                interpret_decimal(text)

    def test_exponent_limit_and_leading_zeros(self) -> None:
        for exponent in (
            "0",
            "-000000",
            "+0000001",
            "999999",
            str(MAX_ABS_WRITTEN_EXPONENT),
            f"-{MAX_ABS_WRITTEN_EXPONENT}",
            "0" * (MAX_DECIMAL_TEXT_LENGTH - 3) + "1",
        ):
            with self.subTest(exponent_length=len(exponent)):
                result = interpret_decimal(f"1e{exponent}")
                self.assertIsInstance(result, Decimal)

        for exponent in (
            str(MAX_ABS_WRITTEN_EXPONENT + 1),
            f"-{MAX_ABS_WRITTEN_EXPONENT + 1}",
            "99999999",
            "9" * (MAX_DECIMAL_TEXT_LENGTH - 2),
            "000" + str(MAX_ABS_WRITTEN_EXPONENT + 1),
        ):
            with (
                self.subTest(exponent_length=len(exponent)),
                self.assertRaisesRegex(DecimalResourceLimitError, "written exponent"),
            ):
                interpret_decimal(f"1e{exponent}")

    def test_resource_limit_aborts_profile_instead_of_reporting_invalid_value(self) -> None:
        with self.assertRaises(DecimalResourceLimitError):
            profile_decimal_values(("1.23", f"1e{MAX_ABS_WRITTEN_EXPONENT + 1}", "4.56"))


class TestDecimalDimensions(unittest.TestCase):
    def test_decimal_dimensions(self) -> None:
        examples = (
            ("12.30", (2, 2)),
            ("999.1", (3, 1)),
            ("0.001", (0, 3)),
            ("1E-7", (0, 7)),
            ("1.2E+3", (4, 0)),
            ("0012.30", (2, 2)),
            ("-0.00", (0, 2)),
            ("0E+20", (0, 0)),
            ("0E-20", (0, 20)),
            ("0", (0, 0)),
            ("1.000e+3", (4, 0)),
            ("-123.000", (3, 3)),
            ("-0.999", (0, 3)),
            ("1e1000000", (1_000_001, 0)),
            ("1e-1000000", (0, 1_000_000)),
        )
        for text, expected in examples:
            with self.subTest(text=text):
                self.assertEqual(decimal_dimensions(Decimal(text)), expected)

    def test_nonfinite_dimensions_are_undefined(self) -> None:
        for text in ("NaN", "-sNaN", "Infinity"):
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, "finite"):
                decimal_dimensions(Decimal(text))


class TestDecimalPopulation(unittest.TestCase):
    def test_reproduce_input_experiment_without_rounding(self) -> None:
        values = (
            "12.30",
            "12.345",
            "0.001",
            "1E-7",
            "1.2E+3",
            "0012.30",
            "99999999999999999.99",
            "NaN",
            "Infinity",
            "12.3O",
            "",
        )
        evidence = profile_decimal_values(iter(values))
        self.assertEqual(
            evidence.counts,
            LogicalCounts(
                non_null_count=11,
                valid_count=7,
                physical_mismatch_count=0,
                invalid_syntax_count=2,
                invalid_value_count=2,
                unsupported_precision_count=0,
            ),
        )
        self.assertEqual(evidence.shape, DecimalShape(max_integer_digits=17, max_scale=7))
        assert evidence.shape is not None
        self.assertEqual(evidence.shape.required_precision, 24)

    def test_empty_and_fully_rejected_have_no_shape(self) -> None:
        empty = profile_decimal_values(())
        invalid = profile_decimal_values((False, [], "x", "NaN"))
        self.assertIsNone(empty.shape)
        self.assertIsNone(empty.counts.valid_rate)
        self.assertIsNone(invalid.shape)
        self.assertEqual(invalid.counts.valid_rate, 0)
        self.assertEqual(invalid.counts.physical_mismatch_count, 2)
        self.assertEqual(invalid.counts.invalid_syntax_count, 1)
        self.assertEqual(invalid.counts.invalid_value_count, 1)

    def test_common_precision_uses_independent_maxima(self) -> None:
        evidence = profile_decimal_values(("999.1", "0.001"))
        assert evidence.shape is not None
        self.assertEqual(evidence.shape.required_precision, 6)
        self.assertEqual(evidence.shape.max_scale, 3)

    def test_target_precision_limit_is_not_logical_validity(self) -> None:
        evidence = profile_decimal_values(("1e40", "1e-20"))
        self.assertEqual(evidence.counts.valid_count, 2)
        self.assertEqual(evidence.counts.unsupported_precision_count, 0)
        assert evidence.shape is not None
        self.assertEqual(evidence.shape.required_precision, 61)

    def test_merge_handles_empty_invalid_and_valid_partitions(self) -> None:
        partitions: tuple[tuple[object, ...], ...] = (
            (),
            ("999.1",),
            ("0.001", "0.001"),
            (123, "bad", "Infinity"),
        )
        evidence = [profile_decimal_values(partition) for partition in partitions]
        full = profile_decimal_values(value for partition in partitions for value in partition)
        self.assertEqual(merge_decimal_evidence(evidence), full)
        self.assertEqual(merge_decimal_evidence(reversed(evidence)), full)
        self.assertEqual(
            merge_decimal_evidence((merge_decimal_evidence(evidence[:2]), *evidence[2:])),
            full,
        )
        self.assertEqual(merge_decimal_evidence(()), profile_decimal_values(()))
        self.assertEqual(
            merge_decimal_evidence(evidence[3:]), profile_decimal_values(partitions[3])
        )

    def test_exact_capacity_and_partition_laws_for_seeded_generated_values(self) -> None:
        generator = random.Random(81756)
        for _ in range(60):
            values = [
                f"{generator.randrange(-(10**35), 10**35)}e{generator.randint(-40, 40)}"
                for _ in range(generator.randint(1, 30))
            ]
            evidence = profile_decimal_values(values)
            assert evidence.shape is not None
            precision = evidence.shape.required_precision
            scale = evidence.shape.max_scale
            for text in values:
                scaled = Fraction(Decimal(text)) * 10**scale
                self.assertEqual(scaled.denominator, 1)
                self.assertLess(abs(scaled.numerator), 10**precision)

            split = generator.randrange(len(values) + 1)
            merged = merge_decimal_evidence(
                (profile_decimal_values(values[:split]), profile_decimal_values(values[split:]))
            )
            self.assertEqual(merged, evidence)

    def test_seeded_exact_oracle_and_mixed_partition_laws(self) -> None:
        generator = random.Random(18367)
        for _ in range(80):
            coefficient = generator.randint(-(10**50), 10**50)
            exponent = generator.randint(-100, 100)
            result = interpret_decimal(f"{coefficient}e{exponent:+d}")
            assert isinstance(result, Decimal)
            expected = Fraction(coefficient) * Fraction(10) ** exponent
            self.assertEqual(Fraction(result), expected)
            whole_part = abs(expected.numerator) // expected.denominator
            expected_integer_digits = 0 if whole_part == 0 else len(str(whole_part))
            self.assertEqual(
                decimal_dimensions(result), (expected_integer_digits, max(0, -exponent))
            )

            observations: list[object] = [
                f"{generator.randrange(-1000, 1000)}e{generator.randint(-5, 5)}",
                str(coefficient),
                "NaN",
                "bad",
                False,
                123,
            ]
            generator.shuffle(observations)
            i, j = sorted(generator.choices(range(len(observations) + 1), k=2))
            a = profile_decimal_values(observations[:i])
            b = profile_decimal_values(observations[i:j])
            c = profile_decimal_values(observations[j:])
            whole = profile_decimal_values(observations)
            self.assertEqual(merge_decimal_evidence((a, b, c)), whole)
            self.assertEqual(merge_decimal_evidence((c, b, a)), whole)
            self.assertEqual(merge_decimal_evidence((merge_decimal_evidence((a, b)), c)), whole)
            self.assertEqual(merge_decimal_evidence((a, merge_decimal_evidence((b, c)))), whole)
