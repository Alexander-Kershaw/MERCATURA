from collections import Counter
from decimal import Decimal
from enum import Enum
from sys import hash_info

from hypothesis import given
from hypothesis import strategies as st

from mercatura.profiling.key_engine import KeyScanLimits, _GroupBudget, _SingleColumnState
from mercatura.profiling.key_schema import KeyColumn, KeyCounts, KeyKind


class Marker(Enum):
    MISSING = "missing"


_VALUES: st.SearchStrategy[object] = st.one_of(
    st.just(value=Marker.MISSING),
    st.none(),
    st.booleans(),
    st.integers(min_value=-3, max_value=3),
    st.sampled_from(elements=[2**80, 2**80 + 1, hash_info.modulus]),
    st.sampled_from(elements=[Decimal("1.0"), Decimal("0"), Decimal("1e3")]),
    st.sampled_from(elements=["", "0", "1", "A", "a", " a", "é", "e\u0301"]),
    st.text(max_size=12),
    st.lists(st.integers(), max_size=2),
    st.dictionaries(st.text(max_size=3), st.integers(), max_size=2),
)
_ROWS = st.lists(_VALUES, max_size=80)
_KINDS: st.SearchStrategy[KeyKind] = st.sampled_from(elements=["string", "integer"])


def _reference(rows: list[object], kind: KeyKind) -> KeyCounts:
    expected_type = str if kind == "string" else int
    missing = sum(item is Marker.MISSING for item in rows)
    nulls = sum(item is None for item in rows)
    frequencies = Counter(item for item in rows if type(item) is expected_type)
    eligible = sum(frequencies.values())
    return KeyCounts(
        row_count=len(rows),
        missing_row_count=missing,
        null_row_count=nulls,
        physical_mismatch_row_count=len(rows) - missing - nulls - eligible,
        eligible_row_count=eligible,
        distinct_tuple_count=len(frequencies),
        duplicate_group_count=sum(count >= 2 for count in frequencies.values()),
    )


def _measure(rows: list[object], kind: KeyKind) -> KeyCounts:
    state = _SingleColumnState(KeyColumn(name="value", kind=kind))
    budget = _GroupBudget(KeyScanLimits())
    present = 0
    nulls = 0
    for value in rows:
        if value is Marker.MISSING:
            continue

        present += 1
        if value is None:
            nulls += 1
        else:
            state.observe(value, budget)

    result = state.finish(rows=len(rows), present=present, nulls=nulls).counts
    assert budget.entries == result.distinct_tuple_count
    return result


@given(rows=_ROWS, kind=_KINDS)
def test_exact_counts_match_independent_frequency_oracle(rows: list[object], kind: KeyKind) -> None:
    assert _measure(rows, kind) == _reference(rows, kind)
    assert _measure(list(reversed(rows)), kind) == _reference(rows, kind)


@given(rows=_ROWS, kind=_KINDS)
def test_repeating_a_population_preserves_distinctness_but_exposes_duplicates(
    rows: list[object], kind: KeyKind
) -> None:
    before = _measure(rows, kind)
    after = _measure(rows + rows, kind)
    assert after.row_count == 2 * before.row_count
    assert after.eligible_row_count == 2 * before.eligible_row_count
    assert after.missing_row_count == 2 * before.missing_row_count
    assert after.null_row_count == 2 * before.null_row_count
    assert after.physical_mismatch_row_count == 2 * before.physical_mismatch_row_count
    assert after.distinct_tuple_count == before.distinct_tuple_count
    assert after.duplicate_group_count == before.distinct_tuple_count
    assert after.duplicate_row_count == after.eligible_row_count


def test_colliding_integer_hashes_do_not_merge_distinct_values() -> None:
    left, right = 0, hash_info.modulus
    assert left != right
    assert hash(left) == hash(right)
    result = _measure([left, right, left], "integer")
    assert result.distinct_tuple_count == 2
    assert result.duplicate_group_count == 1
    assert result.duplicate_row_count == 2
