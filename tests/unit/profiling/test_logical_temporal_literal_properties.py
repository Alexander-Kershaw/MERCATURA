import calendar
from datetime import date, datetime, timedelta, timezone

from hypothesis import given
from hypothesis import strategies as st

from mercatura.profiling.logical_literal import (
    merge_literal_evidence,
    profile_literal_values,
)
from mercatura.profiling.logical_outcomes import LogicalOutcome
from mercatura.profiling.logical_schema import NonNullLiteral
from mercatura.profiling.logical_temporal import (
    InterpretedTimestamp,
    interpret_date,
    interpret_timestamp,
    merge_date_evidence,
    merge_timestamp_evidence,
    profile_date_values,
    profile_timestamp_values,
)

_TEMPORAL_VALUES = st.one_of(
    st.dates().map(date.isoformat),
    st.datetimes().map(lambda value: value.isoformat(timespec="microseconds")),
    st.sampled_from(
        [
            "2026-01-01T00:00:00Z",
            "2026-01-01T00:00:00.1234567Z",
            "2026-02-30",
            "2026-02-30T00:00:00",
            "bad",
            "",
        ]
    ),
    st.integers(),
    st.booleans(),
)
_LITERAL_VALUES = st.one_of(
    st.integers(min_value=-3, max_value=3),
    st.booleans(),
    st.text(alphabet="01AaBb ", max_size=5),
)


@given(day=st.dates())
def test_canonical_date_roundtrip_and_impossible_day(day: date) -> None:
    assert interpret_date(day.isoformat()) == day
    last_day = calendar.monthrange(day.year, day.month)[1]
    text = f"{day.year:04d}-{day.month:02d}-{last_day + 1:02d}"
    assert interpret_date(text) is LogicalOutcome.INVALID_VALUE


@given(
    day=st.dates(),
    hour=st.integers(min_value=0, max_value=23),
    minute=st.integers(min_value=0, max_value=59),
    second=st.integers(min_value=0, max_value=59),
    fraction=st.text(alphabet="0123456789", max_size=9),
    offset_minutes=st.one_of(st.none(), st.integers(min_value=-1439, max_value=1439)),
)
def test_timestamp_exact_components_and_precision(
    day: date,
    hour: int,
    minute: int,
    second: int,
    fraction: str,
    offset_minutes: int | None,
) -> None:
    text = f"{day.isoformat()}T{hour:02d}:{minute:02d}:{second:02d}"
    if fraction:
        text += "." + fraction
    zone = None
    if offset_minutes is not None:
        sign = "-" if offset_minutes < 0 else "+"
        hours, minutes = divmod(abs(offset_minutes), 60)
        text += f"{sign}{hours:02d}:{minutes:02d}"
        zone = timezone(timedelta(minutes=offset_minutes))

    result = interpret_timestamp(text)
    if len(fraction) > 6:
        assert result is LogicalOutcome.UNSUPPORTED_PRECISION
    else:
        assert isinstance(result, InterpretedTimestamp)
        expected = datetime(
            day.year,
            day.month,
            day.day,
            hour,
            minute,
            second,
            int(fraction.ljust(6, "0")),
            tzinfo=zone,
        )
        # Compare local components and offset, not instant equality.
        assert result.value.isoformat() == expected.isoformat()
        assert result.fractional_digits == len(fraction)


@given(values=st.lists(_TEMPORAL_VALUES, max_size=35), cut=st.integers(min_value=0, max_value=35))
def test_temporal_partition_merge_laws(values: list[object], cut: int) -> None:
    split = cut % (len(values) + 1)
    middle = split + (len(values) - split) // 2
    chunks = (values[:split], values[split:middle], values[middle:])

    dates = [profile_date_values(chunk) for chunk in chunks]
    full_date = profile_date_values(values)
    assert merge_date_evidence(dates) == full_date
    assert merge_date_evidence(reversed(dates)) == full_date
    assert merge_date_evidence((merge_date_evidence(dates[:2]), dates[2])) == full_date
    assert merge_date_evidence((merge_date_evidence(()), full_date)) == full_date
    assert full_date.counts.non_null_count == len(values)

    timestamps = [profile_timestamp_values(chunk) for chunk in chunks]
    full_timestamp = profile_timestamp_values(values)
    assert merge_timestamp_evidence(timestamps) == full_timestamp
    assert merge_timestamp_evidence(reversed(timestamps)) == full_timestamp
    assert (
        merge_timestamp_evidence((merge_timestamp_evidence(timestamps[:2]), timestamps[2]))
        == full_timestamp
    )
    assert (
        merge_timestamp_evidence((merge_timestamp_evidence(()), full_timestamp)) == full_timestamp
    )
    assert full_timestamp.counts.non_null_count == len(values)


@given(
    vocabulary=st.lists(
        _LITERAL_VALUES,
        min_size=1,
        max_size=12,
        unique_by=lambda value: (type(value), value),
    ),
    values=st.lists(
        st.one_of(_LITERAL_VALUES, st.floats(allow_nan=False, allow_infinity=False), st.just([])),
        max_size=40,
    ),
    cut=st.integers(min_value=0, max_value=40),
)
def test_literal_typed_oracle_and_merge_laws(
    vocabulary: list[NonNullLiteral], values: list[object], cut: int
) -> None:
    allowed = tuple(vocabulary)
    actual = profile_literal_values(values, allowed)
    valid = sum(
        any(type(value) is type(member) and value == member for member in allowed)
        for value in values
    )
    mismatch = sum(not any(type(value) is type(member) for member in allowed) for value in values)
    assert actual.counts.valid_count == valid
    assert actual.counts.physical_mismatch_count == mismatch
    assert actual.counts.invalid_value_count == len(values) - valid - mismatch
    assert actual.counts.non_null_count == len(values)

    split = cut % (len(values) + 1)
    a = profile_literal_values(values[:split], allowed)
    b = profile_literal_values(values[split:], allowed)
    empty = merge_literal_evidence((), allowed)
    assert merge_literal_evidence((a, b), allowed) == actual
    assert merge_literal_evidence((b, a), allowed) == actual
    assert merge_literal_evidence((empty, actual), allowed) == actual


@given(text=st.text(max_size=100))
def test_arbitrary_bounded_temporal_strings_never_escape_outcome_protocol(text: str) -> None:
    day = interpret_date(text)
    stamp = interpret_timestamp(text)
    assert isinstance(day, (date, LogicalOutcome))
    assert isinstance(stamp, (InterpretedTimestamp, LogicalOutcome))
    assert day is not LogicalOutcome.PHYSICAL_MISMATCH
    assert stamp is not LogicalOutcome.PHYSICAL_MISMATCH
