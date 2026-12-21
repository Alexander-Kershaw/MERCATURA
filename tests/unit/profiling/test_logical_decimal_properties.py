from decimal import Decimal
from fractions import Fraction

from hypothesis import given
from hypothesis import strategies as st

from mercatura.profiling.logical_decimal import (
    DecimalFailure,
    decimal_dimensions,
    interpret_decimal,
    merge_decimal_evidence,
    profile_decimal_values,
)
from mercatura.profiling.logical_schema import DecimalLogicalEvidence

_COEFFICIENTS: st.SearchStrategy[int] = st.integers(min_value=-(10**60), max_value=10**60)
_EXPONENTS: st.SearchStrategy[int] = st.integers(min_value=-100, max_value=100)
_DECIMAL_STRINGS: st.SearchStrategy[str] = st.builds(
    lambda c, e: f"{c}e{e:+d}", _COEFFICIENTS, _EXPONENTS
)
_OBSERVATIONS: st.SearchStrategy[str | int | bool] = st.one_of(
    _DECIMAL_STRINGS,
    st.sampled_from(elements=["", "bad", "NaN", "Infinity", " 1", "1_000", "0.00"]),
    st.integers(min_value=-100, max_value=100),
    st.booleans(),
)


@given(coefficient=_COEFFICIENTS, exponent=_EXPONENTS)
def test_interpretation_preserves_exact_value_and_scale(coefficient: int, exponent: int) -> None:
    text: str = f"{coefficient}e{exponent:+d}"
    result: Decimal | DecimalFailure = interpret_decimal(value=text)
    assert isinstance(result, Decimal)

    expected: Fraction = Fraction(numerator=coefficient) * Fraction(numerator=10) ** exponent
    assert Fraction(numerator=result) == expected
    integer_digits, scale = decimal_dimensions(value=result)
    expected_digits = len(str(abs(expected.numerator) // expected.denominator))
    if abs(expected) < 1:
        expected_digits = 0
    assert integer_digits == expected_digits
    assert scale == max(0, -exponent)


@given(values=st.lists(elements=_DECIMAL_STRINGS, min_size=1, max_size=40))
def test_common_decimal_shape_preserves_every_exact_value(values: list[str]) -> None:
    evidence: DecimalLogicalEvidence = profile_decimal_values(values)
    assert evidence.counts.valid_count == len(values)
    assert evidence.shape is not None
    precision: int = evidence.shape.required_precision
    scale = evidence.shape.max_scale

    for text in values:
        scaled = Fraction(numerator=Decimal(value=text)) * 10**scale
        assert scaled.denominator == 1
        assert abs(scaled.numerator) < 10**precision


@given(
    values=st.lists(elements=_OBSERVATIONS, max_size=60),
    first=st.integers(min_value=0, max_value=60),
    second=st.integers(min_value=0, max_value=60),
)
def test_merge_is_associative_commutative_and_has_identity(
    values: list[object], first: int, second: int
) -> None:
    i, j = sorted((first % (len(values) + 1), second % (len(values) + 1)))
    a: DecimalLogicalEvidence = profile_decimal_values(values=values[:i])
    b: DecimalLogicalEvidence = profile_decimal_values(values=values[i:j])
    c: DecimalLogicalEvidence = profile_decimal_values(values=values[j:])
    empty: DecimalLogicalEvidence = profile_decimal_values(values=())
    whole: DecimalLogicalEvidence = profile_decimal_values(values)

    assert merge_decimal_evidence(partitions=(a, b, c)) == whole
    assert merge_decimal_evidence(partitions=(c, a, b)) == whole
    assert (
        merge_decimal_evidence(partitions=(merge_decimal_evidence(partitions=(a, b)), c)) == whole
    )
    assert (
        merge_decimal_evidence(partitions=(a, merge_decimal_evidence(partitions=(b, c)))) == whole
    )
    assert merge_decimal_evidence(partitions=(empty, whole, empty)) == whole
    assert profile_decimal_values(values=reversed(values)) == whole
    assert whole.counts.non_null_count == len(values)
