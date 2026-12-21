import calendar
import random
import unittest
from datetime import date, datetime, timedelta, timezone

from mercatura.profiling.logical_outcomes import LogicalOutcome
from mercatura.profiling.logical_temporal import (
    MAX_TEMPORAL_TEXT_LENGTH,
    InterpretedTimestamp,
    TemporalResourceLimitError,
    interpret_date,
    interpret_timestamp,
    merge_date_evidence,
    merge_timestamp_evidence,
    profile_date_values,
    profile_timestamp_values,
)


class TestDates(unittest.TestCase):
    def test_canonical_gregorian_dates(self) -> None:
        for text in ("0001-01-01", "9999-12-31", "2024-02-29", "2000-02-29", "2026-02-28"):
            with self.subTest(text=text):
                self.assertEqual(interpret_date(text), date.fromisoformat(text))

    def test_invalid_syntax_is_not_a_calendar_failure(self) -> None:
        for text in (
            "",
            "2026-2-1",
            "20260201",
            "2026-01-01T00:00:00",
            "infinity",
            "-infinity",
            "2026-W01-1",
            "2026-001",
            "2026-01-01 ",
            " 2026-01-01",
            "2026-01-01\n",
            "\uff12\uff10\uff12\uff16-01-01",
            "+2026-01-01",
        ):
            with self.subTest(text=text):
                self.assertIs(interpret_date(text), LogicalOutcome.INVALID_SYNTAX)

    def test_calendar_failures(self) -> None:
        for text in (
            "0000-01-01",
            "1900-02-29",
            "2100-02-29",
            "2026-02-29",
            "2026-02-30",
            "2024-04-31",
            "2026-00-01",
            "2026-13-01",
            "2026-01-00",
        ):
            with self.subTest(text=text):
                self.assertIs(interpret_date(text), LogicalOutcome.INVALID_VALUE)

    def test_gregorian_400_year_leap_cycle(self) -> None:
        for year in range(1600, 2000):
            observed = interpret_date(f"{year:04d}-02-29")
            expected = year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)
            self.assertEqual(isinstance(observed, date), expected)

    def test_original_experiment(self) -> None:
        evidence = profile_date_values(
            (
                "2026-02-28",
                "2026-02-29",
                "2024-02-29",
                "2026-02-30",
                "2026-2-1",
                "20260201",
                "2026-01-01T12:30:00",
                "infinity",
                "",
            )
        )
        self.assertEqual(evidence.counts.non_null_count, 9)
        self.assertEqual(evidence.counts.valid_count, 2)
        self.assertEqual(evidence.counts.invalid_syntax_count, 5)
        self.assertEqual(evidence.counts.invalid_value_count, 2)
        self.assertEqual(evidence.counts.unsupported_precision_count, 0)

    def test_date_merge_and_empty_identity(self) -> None:
        a = profile_date_values(("2024-02-29", "2026-02-29"))
        b = profile_date_values(("2026-2-1", 123))
        empty = profile_date_values(())
        whole = profile_date_values(("2024-02-29", "2026-02-29", "2026-2-1", 123))
        self.assertEqual(merge_date_evidence((a, empty, b)), whole)
        self.assertEqual(merge_date_evidence((b, a)), whole)
        self.assertEqual(merge_date_evidence(()), empty)
        self.assertIsNone(empty.counts.valid_rate)


class TestTimestamps(unittest.TestCase):
    def test_naive_timestamp_does_not_acquire_a_timezone(self) -> None:
        result = interpret_timestamp("2026-01-01T12:30:00")
        self.assertEqual(
            result, InterpretedTimestamp(datetime(2026, 1, 1, 12, 30), fractional_digits=0)
        )
        assert isinstance(result, InterpretedTimestamp)
        self.assertIsNone(result.value.tzinfo)

    def test_aware_timestamp_preserves_local_time_and_offset(self) -> None:
        for suffix, offset in (
            ("Z", 0),
            ("+00:00", 0),
            ("+05:30", 330),
            ("-03:30", -210),
            ("+23:59", 1439),
            ("-23:59", -1439),
            ("-00:30", -30),
        ):
            with self.subTest(suffix=suffix):
                result = interpret_timestamp(f"2026-01-01T12:30:00{suffix}")
                assert isinstance(result, InterpretedTimestamp)
                self.assertEqual(result.value.replace(tzinfo=None), datetime(2026, 1, 1, 12, 30))
                self.assertEqual(result.value.utcoffset(), timedelta(minutes=offset))
                self.assertEqual(result.fractional_digits, 0)

    def test_offsets_near_supported_local_calendar_bounds(self) -> None:
        for text in ("0001-01-01T00:00:00+23:59", "9999-12-31T23:59:59-23:59"):
            with self.subTest(text=text):
                result = interpret_timestamp(text)
                self.assertIsInstance(result, InterpretedTimestamp)

    def test_fractional_representation_retains_written_precision(self) -> None:
        for fraction, expected in (
            ("", 0),
            (".1", 100_000),
            (".10", 100_000),
            (".000", 0),
            (".000001", 1),
            (".123456", 123_456),
        ):
            with self.subTest(fraction=fraction):
                result = interpret_timestamp(f"2026-01-01T12:30:00{fraction}Z")
                assert isinstance(result, InterpretedTimestamp)
                self.assertEqual(result.value.microsecond, expected)
                self.assertEqual(result.fractional_digits, max(0, len(fraction) - 1))

    def test_unsupported_precision_is_distinct_from_invalid_value(self) -> None:
        for text in (
            "2026-01-01T12:30:00.123456789Z",
            "2026-01-01T12:30:00.0000000",
            "2024-02-29T23:59:59.1234567-01:30",
        ):
            with self.subTest(text=text):
                self.assertIs(interpret_timestamp(text), LogicalOutcome.UNSUPPORTED_PRECISION)

    def test_clock_calendar_and_offset_validation_precede_precision(self) -> None:
        for text in (
            "2026-02-30T12:30:00.123456789Z",
            "0000-01-01T00:00:00Z",
            "2026-01-01T24:00:00Z",
            "2026-01-01T00:60:00Z",
            "2026-01-01T00:00:60Z",
            "2026-01-01T00:00:00+24:00",
            "2026-01-01T00:00:00+00:60",
            "2026-01-01T00:00:00-00:00",
            "2026-01-01T00:00:00.123456789-00:00",
            "2026-01-01T00:00:00.123456789+05:60",
        ):
            with self.subTest(text=text):
                self.assertIs(interpret_timestamp(text), LogicalOutcome.INVALID_VALUE)

    def test_noncanonical_timestamp_syntax(self) -> None:
        for text in (
            "",
            "2026-01-01",
            "2026-01-01 12:30:00",
            "2026-01-01t12:30:00z",
            "2026-01-01T12:30",
            "2026-01-01T12:30:00.",
            "2026-01-01T12:30:00,1Z",
            "2026-01-01T12:30:00+0530",
            "2026-01-01T12:30:00+05",
            "2026-01-01T12:30:00+05:30:00",
            "2026-01-01T12:30:00[Europe/London]",
            "2026-01-01T12:30:00Z\n",
            "2026-01-01T12:30:00.\u0661Z",
            "2026-01-01T12:30:00z",
            "infinity",
        ):
            with self.subTest(text=text):
                self.assertIs(interpret_timestamp(text), LogicalOutcome.INVALID_SYNTAX)

    def test_original_experiment(self) -> None:
        evidence = profile_timestamp_values(
            (
                "2026-01-01T12:30:00",
                "2026-01-01T12:30:00Z",
                "2026-01-01T12:30:00+05:30",
                "2026-01-01T12:30:00.123456789Z",
                "2026-02-30T12:30:00Z",
            )
        )
        self.assertEqual(evidence.counts.non_null_count, 5)
        self.assertEqual(evidence.counts.valid_count, 3)
        self.assertEqual(evidence.counts.invalid_value_count, 1)
        self.assertEqual(evidence.counts.unsupported_precision_count, 1)
        self.assertEqual(evidence.naive_count, 1)
        self.assertEqual(evidence.offset_aware_count, 2)
        self.assertEqual(evidence.max_fractional_digits, 0)

    def test_merge_preserves_counts_and_precision(self) -> None:
        partitions: tuple[tuple[object, ...], ...] = (
            (),
            ("2026-01-01T12:30:00", "2026-01-01T12:30:00.1Z"),
            ("2026-01-01T12:30:00.000001-01:00", 123),
            ("bad", "2026-02-30T00:00:00", "2026-01-01T00:00:00.1234567Z"),
        )
        results = [profile_timestamp_values(values) for values in partitions]
        whole = profile_timestamp_values(value for part in partitions for value in part)
        self.assertEqual(merge_timestamp_evidence(results), whole)
        self.assertEqual(merge_timestamp_evidence(reversed(results)), whole)
        self.assertEqual(whole.max_fractional_digits, 6)
        self.assertEqual(whole.offset_aware_count, 2)
        self.assertEqual(whole.naive_count, 1)
        self.assertEqual(whole.counts.physical_mismatch_count, 1)
        self.assertEqual(whole.counts.invalid_syntax_count, 1)

    def test_empty_invalid_and_zero_precision_are_distinct(self) -> None:
        empty = profile_timestamp_values(())
        invalid = profile_timestamp_values(("bad",))
        zero_precision = profile_timestamp_values(("2026-01-01T00:00:00",))
        self.assertIsNone(empty.max_fractional_digits)
        self.assertIsNone(invalid.max_fractional_digits)
        self.assertEqual(zero_precision.max_fractional_digits, 0)
        self.assertEqual(merge_timestamp_evidence(()), empty)
        self.assertEqual(merge_timestamp_evidence((invalid, empty)), invalid)
        self.assertEqual(merge_timestamp_evidence((empty, zero_precision)), zero_precision)


class TestTemporalBoundaries(unittest.TestCase):
    def test_physical_types_and_null_population(self) -> None:
        for interpreter in (interpret_date, interpret_timestamp):
            for value in (True, 123, 1.5, [], {}, date(2026, 1, 1), datetime(2026, 1, 1)):
                with self.subTest(value=value):
                    self.assertIs(interpreter(value), LogicalOutcome.PHYSICAL_MISMATCH)
            with self.assertRaisesRegex(ValueError, "non-null observation"):
                interpreter(None)

    def test_resource_limits_abort_instead_of_returning_partial_evidence(self) -> None:
        for profile in (profile_date_values, profile_timestamp_values):
            with self.assertRaisesRegex(TemporalResourceLimitError, "text length"):
                profile(("2026-01-01", "x" * (MAX_TEMPORAL_TEXT_LENGTH + 1)))

        prefix = "2026-01-01T00:00:00."
        boundary = prefix + "0" * (MAX_TEMPORAL_TEXT_LENGTH - len(prefix))
        self.assertIs(interpret_timestamp(boundary), LogicalOutcome.UNSUPPORTED_PRECISION)
        self.assertIs(interpret_date("0" * MAX_TEMPORAL_TEXT_LENGTH), LogicalOutcome.INVALID_SYNTAX)

    def test_seeded_calendar_and_offset_oracles(self) -> None:
        generator = random.Random(27188)
        for _ in range(250):
            year = generator.randint(1, 9999)
            month = generator.randint(1, 12)
            days = calendar.monthrange(year, month)[1]
            day = generator.randint(1, days)
            actual_date = date(year, month, day)
            self.assertEqual(interpret_date(actual_date.isoformat()), actual_date)
            self.assertIs(
                interpret_date(f"{year:04d}-{month:02d}-{days + 1:02d}"),
                LogicalOutcome.INVALID_VALUE,
            )

            offset = generator.randint(-1439, 1439)
            clock = datetime(
                year,
                month,
                day,
                generator.randrange(24),
                generator.randrange(60),
                generator.randrange(60),
                generator.randrange(1_000_000),
                tzinfo=timezone(timedelta(minutes=offset)),
            )
            result = interpret_timestamp(clock.isoformat(timespec="microseconds"))
            assert isinstance(result, InterpretedTimestamp)
            self.assertEqual(result.value.isoformat(), clock.isoformat())
            self.assertEqual(result.fractional_digits, 6)
