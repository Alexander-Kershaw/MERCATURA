"""Generated contracts for profiling, with Python reference calculations."""

import json
from collections import Counter
from decimal import Decimal
from fractions import Fraction
from math import log2, sqrt, ulp
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb
import pytest
from hypothesis import example, given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from mercatura.profiling.descriptive import (
    materialize_records,
    measure_numeric_distribution,
    measure_scalar_distribution,
)
from mercatura.profiling.descriptive_schema import NumericProfile
from mercatura.profiling.engine import measure_presence
from mercatura.profiling.model import FieldPresenceProfile

COUNTS = st.integers(min_value=0, max_value=1_000_000)
INTEGERS = st.integers(min_value=-10_000, max_value=10_000)
NUMERIC_POPULATIONS = st.lists(INTEGERS, max_size=32)
FIELD_NAMES = st.sampled_from(["value", "a/b", "a~b", "a.b", 'a"b', "café", "~1/0"])
SCALARS = st.one_of(
    st.none(),
    st.booleans(),
    st.integers(min_value=-3, max_value=3),
    st.sampled_from(["", "0", "1", "true", "false", "café"]),
)


def _write_records(path: Path, rows: list[dict[str, object]]) -> None:
    path.write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows),
        encoding="utf-8",
    )


def _numeric_profile(values: list[int]) -> NumericProfile:
    # Create fresh state for every generated population, including during shrinking.
    with TemporaryDirectory() as directory, duckdb.connect(":memory:") as connection:
        connection.execute("SET threads = 1")
        path = Path(directory) / "numeric.jsonl"
        _write_records(path, [{"value": value} for value in values])
        assert materialize_records(connection, path) == len(values)
        return measure_numeric_distribution(
            connection, "value", expected_non_null_count=len(values)
        )


def _quantile(values: list[int], probability: Fraction) -> Decimal:
    """Continuous sample quantile: interpolate between sorted observations."""
    ordered = sorted(values)
    rank = probability * (len(ordered) - 1)
    lower = rank.numerator // rank.denominator
    weight = rank - lower
    upper = min(lower + 1, len(ordered) - 1)
    result = (1 - weight) * ordered[lower] + weight * ordered[upper]
    return Decimal(result.numerator) / Decimal(result.denominator)


@given(non_null=COUNTS, null=COUNTS, missing=COUNTS)
@example(non_null=0, null=0, missing=0)
@settings(max_examples=150)
def test_presence_partition_rates_and_round_trip(non_null: int, null: int, missing: int) -> None:
    total = non_null + null + missing
    profile = FieldPresenceProfile(
        name="value",
        row_count=total,
        present_count=non_null + null,
        missing_count=missing,
        null_count=null,
    )
    assert profile.non_null_count == non_null
    assert FieldPresenceProfile.model_validate_json(profile.model_dump_json()) == profile

    if total == 0:
        assert profile.presence_rate is None
        assert profile.completeness_rate is None
        assert profile.null_rate is None
        assert profile.missing_rate is None
        return

    assert profile.presence_rate == pytest.approx((non_null + null) / total)
    assert profile.completeness_rate == pytest.approx(non_null / total)
    assert profile.null_rate == pytest.approx(null / total)
    assert profile.missing_rate == pytest.approx(missing / total)


@given(present=COUNTS, missing=COUNTS, excess=st.integers(min_value=1, max_value=1000))
@settings(max_examples=100)
def test_presence_rejects_impossible_counts(present: int, missing: int, excess: int) -> None:
    with pytest.raises(ValidationError, match="field presence counts do not reconcile"):
        FieldPresenceProfile(
            name="value",
            row_count=present + missing + excess,
            present_count=present,
            missing_count=missing,
            null_count=0,
        )

    with pytest.raises(ValidationError, match="null count exceeds present count"):
        FieldPresenceProfile(
            name="value",
            row_count=present + missing,
            present_count=present,
            missing_count=missing,
            null_count=present + excess,
        )


@given(field_name=FIELD_NAMES, states=st.lists(st.integers(0, 2), max_size=40))
@example(field_name="a/b", states=[0, 1, 2])
@example(field_name="a~b", states=[0, 1, 2])
@example(field_name="value", states=[])
@settings(max_examples=35, deadline=None)
def test_jsonl_presence_distinguishes_missing_null_and_value(
    field_name: str, states: list[int]
) -> None:
    # 0 = absent, 1 = explicitly null, 2 = present with a falsey non-null value.
    rows: list[dict[str, object]] = [
        {} if state == 0 else {field_name: None if state == 1 else 0} for state in states
    ]
    with TemporaryDirectory() as directory, duckdb.connect(":memory:") as connection:
        connection.execute("SET threads = 1")
        path = Path(directory) / "presence.jsonl"
        _write_records(path, rows)
        row_count, (profile,) = measure_presence(connection, path, (field_name,))

    assert row_count == profile.row_count == len(states)
    assert profile.name == field_name
    assert profile.missing_count == states.count(0)
    assert profile.null_count == states.count(1)
    assert profile.non_null_count == states.count(2)
    assert profile.present_count == states.count(1) + states.count(2)


@given(values=st.lists(SCALARS, max_size=40))
@example(values=[])
@example(values=[None, None])
@example(values=[False, 0, "0", True, 1, "1", "true"])
@settings(max_examples=40, deadline=None)
def test_scalar_distribution_matches_typed_python_counter(
    values: list[str | bool | int | None],
) -> None:
    rows: list[dict[str, object]] = [
        {} if value is None and i % 2 == 0 else {"value": value} for i, value in enumerate(values)
    ]
    # Python alone considers True == 1 and False == 0. Include the value's
    # type in the reference key because Mercatura keeps scalar types separate.
    frequencies = Counter((type(value).__name__, value) for value in values if value is not None)
    count = sum(frequencies.values())

    with TemporaryDirectory() as directory, duckdb.connect(":memory:") as connection:
        connection.execute("SET threads = 1")
        path = Path(directory) / "scalar.jsonl"
        _write_records(path, rows)
        assert materialize_records(connection, path) == len(values)
        profile = measure_scalar_distribution(connection, "value", expected_non_null_count=count)

    assert profile.non_null_count == count
    assert profile.distinct_count == len(frequencies)
    assert profile.singleton_count == sum(f == 1 for f in frequencies.values())
    assert profile.max_frequency == max(frequencies.values(), default=0)
    assert profile.duplicate_excess == count - len(frequencies)
    assert profile.duplicate_participating_rows == count - profile.singleton_count

    if count == 0:
        assert profile.entropy_bits is None
        assert profile.concentration is None
        assert profile.relative_cardinality is None
        assert profile.dominance_rate is None
        return

    probabilities = [f / count for f in frequencies.values()]
    assert profile.entropy_bits == pytest.approx(-sum(p * log2(p) for p in probabilities))
    assert profile.concentration == pytest.approx(sum(p**2 for p in probabilities))
    assert profile.relative_cardinality == pytest.approx(len(frequencies) / count)
    assert profile.dominance_rate == pytest.approx(max(frequencies.values()) / count)


@given(values=NUMERIC_POPULATIONS)
@example(values=[])
@example(values=[7])
@example(values=[-5, -5, -5, -5])
@example(values=[-1, 0, 1, 2, 3, 100])
@example(values=[0, 0, 0, 0, 100])
@settings(max_examples=45, deadline=None)
def test_numeric_distribution_matches_exact_reference(values: list[int]) -> None:
    profile = _numeric_profile(values)
    assert profile.count == len(values)
    summary = profile.summary

    if not values:
        assert summary is None
        assert profile.outlier_rate is None
        return

    assert summary is not None
    mean = Fraction(sum(values), len(values))
    deviations = [value - mean for value in values]
    variance = sum((deviation**2 for deviation in deviations), Fraction(0)) / len(values)

    assert summary.minimum == min(values)
    assert summary.maximum == max(values)
    assert summary.mean == pytest.approx(float(mean), rel=1e-12, abs=1e-10)
    assert summary.variance_pop == pytest.approx(float(variance), rel=1e-12, abs=1e-10)
    assert summary.stddev_pop == pytest.approx(sqrt(float(variance)), rel=1e-12, abs=1e-10)

    q1 = _quantile(values, Fraction(1, 4))
    q3 = _quantile(values, Fraction(3, 4))
    assert summary.q1 == q1
    assert summary.median == _quantile(values, Fraction(1, 2))
    assert summary.q3 == q3
    assert summary.p95 == _quantile(values, Fraction(95, 100))

    iqr = q3 - q1
    lower = q1 - Decimal("1.5") * iqr
    upper = q3 + Decimal("1.5") * iqr
    assert summary.lower_outlier_count == sum(value < lower for value in values)
    assert summary.upper_outlier_count == sum(value > upper for value in values)
    assert profile.outlier_rate == pytest.approx(
        sum(value < lower or value > upper for value in values) / len(values)
    )

    if variance == 0:
        assert summary.skewness_pop is None
        assert summary.excess_kurtosis_pop is None
        return

    third = sum((deviation**3 for deviation in deviations), Fraction(0)) / len(values)
    fourth = sum((deviation**4 for deviation in deviations), Fraction(0)) / len(values)
    skew = float(third) / float(variance) ** 1.5
    kurtosis = float(fourth / variance**2) - 3
    assert summary.skewness_pop == pytest.approx(skew, rel=1e-10, abs=1e-10)
    assert summary.excess_kurtosis_pop == pytest.approx(kurtosis, rel=1e-10, abs=1e-10)


@given(
    values=st.lists(INTEGERS, min_size=1, max_size=25),
    offset=st.integers(min_value=-(2**52), max_value=2**52),
)
@example(values=[0, 1, 2, 3], offset=2**52)
@example(values=[0, 0, 0, 0, 10], offset=-(2**52))
@settings(max_examples=25, deadline=None)
def test_numeric_translation_and_reversal_preserve_distribution(
    values: list[int], offset: int
) -> None:
    # Keep translated integers within the engine's safe representation range.
    original = _numeric_profile(values).summary
    transformed = _numeric_profile([value + offset for value in reversed(values)]).summary
    assert original is not None
    assert transformed is not None

    assert transformed.minimum == original.minimum + offset
    assert transformed.maximum == original.maximum + offset
    # At large offsets the float mean can round. Compare against an exact
    # rational mean with a one-ULP tolerance (and a small near-zero allowance).
    expected_mean = float(Fraction(sum(values), len(values)) + offset)
    assert transformed.mean == pytest.approx(
        expected_mean, rel=0, abs=max(ulp(expected_mean), 1e-10)
    )
    assert transformed.variance_pop == pytest.approx(original.variance_pop, rel=1e-12)
    assert transformed.stddev_pop == pytest.approx(original.stddev_pop, rel=1e-12)
    assert transformed.q1 == original.q1 + offset
    assert transformed.median == original.median + offset
    assert transformed.q3 == original.q3 + offset
    assert transformed.p95 == original.p95 + offset
    assert transformed.lower_outlier_count == original.lower_outlier_count
    assert transformed.upper_outlier_count == original.upper_outlier_count

    if original.skewness_pop is None:
        assert transformed.skewness_pop is None
        assert transformed.excess_kurtosis_pop is None
    else:
        assert transformed.skewness_pop == pytest.approx(
            original.skewness_pop, rel=1e-10, abs=1e-10
        )
        assert transformed.excess_kurtosis_pop == pytest.approx(
            original.excess_kurtosis_pop, rel=1e-10, abs=1e-10
        )
