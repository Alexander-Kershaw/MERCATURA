from collections import Counter
from enum import Enum

from hypothesis import given
from hypothesis import strategies as st

from mercatura.profiling.key_engine import KeyScanLimits
from mercatura.profiling.key_schema import KeyColumn, KeyCounts
from mercatura.profiling.relationship_engine import (
    _ComponentState,
    _PopulationState,
    _RelationshipBudget,
)
from mercatura.profiling.relationship_schema import (
    ColumnPair,
    RelationshipMapping,
    RelationshipProfile,
    RelationshipSnapshot,
)


class Marker(Enum):
    MISSING = "missing"


_VALUES: st.SearchStrategy[object] = st.one_of(
    st.just(Marker.MISSING),
    st.none(),
    st.booleans(),
    st.integers(min_value=-2, max_value=2),
    st.sampled_from(elements=["", "0", "A", "a", "é", "e\u0301"]),
    st.lists(st.integers(), max_size=2),
)
_ROWS = st.lists(st.tuples(_VALUES, _VALUES), max_size=40)


def _oracle(
    rows: list[tuple[object, object]],
) -> tuple[KeyCounts, Counter[tuple[object, object]]]:
    missing = 0
    nulls = 0
    mismatch = 0
    frequencies: Counter[tuple[object, object]] = Counter()
    for first, second in rows:
        if first is Marker.MISSING or second is Marker.MISSING:
            missing += 1
        elif first is None or second is None:
            nulls += 1
        elif type(first) is not int or type(second) is not str:
            mismatch += 1
        else:
            frequencies[first, second] += 1

    return (
        KeyCounts(
            row_count=len(rows),
            missing_row_count=missing,
            null_row_count=nulls,
            physical_mismatch_row_count=mismatch,
            eligible_row_count=sum(frequencies.values()),
            distinct_tuple_count=len(frequencies),
            duplicate_group_count=sum(count > 1 for count in frequencies.values()),
        ),
        frequencies,
    )


def _measure(
    source: list[tuple[object, object]], target: list[tuple[object, object]]
) -> RelationshipProfile:
    mapping = RelationshipMapping(
        source_dataset="example.child",
        target_dataset="example.parent",
        pairs=(
            ColumnPair(source="a", target="y"),
            ColumnPair(source="b", target="x"),
        ),
    )
    budget = _RelationshipBudget(KeyScanLimits())
    target_state = _PopulationState(
        (
            _ComponentState(KeyColumn(name="y", kind="integer")),
            _ComponentState(KeyColumn(name="x", kind="string")),
        )
    )
    for row in target:
        record = {
            name: value
            for name, value in zip(("y", "x"), row, strict=True)
            if value is not Marker.MISSING
        }
        target_state.observe(record, budget, None)

    source_state = _PopulationState(
        (
            _ComponentState(KeyColumn(name="a", kind="integer")),
            _ComponentState(KeyColumn(name="b", kind="string")),
        )
    )
    for row in source:
        record = {
            name: value
            for name, value in zip(("a", "b"), row, strict=True)
            if value is not Marker.MISSING
        }
        source_state.observe(record, budget, target_state.groups)

    def snapshot(name: str, rows: int) -> RelationshipSnapshot:
        return RelationshipSnapshot(
            catalogue_id="a" * 64,
            simulation_id="test",
            qualified_name=name,
            source_sha256="b" * 64,
            file_size_bytes=0,
            row_count=rows,
        )

    return RelationshipProfile(
        mapping=mapping,
        component_kinds=("integer", "string"),
        source_snapshot=snapshot(mapping.source_dataset, len(source)),
        target_snapshot=snapshot(mapping.target_dataset, len(target)),
        source_counts=source_state.finish(),
        target_counts=target_state.finish(),
        matched_source_rows=source_state.matched_rows,
        matched_distinct_tuples=source_state.matched_distinct,
    )


def _check_against_oracle(
    source: list[tuple[object, object]], target: list[tuple[object, object]]
) -> None:
    expected_source, source_groups = _oracle(source)
    expected_target, target_groups = _oracle(target)
    intersection = source_groups.keys() & target_groups.keys()
    result = _measure(source, target)
    assert result.source_counts == expected_source
    assert result.target_counts == expected_target
    assert result.matched_distinct_tuples == len(intersection)
    assert result.matched_source_rows == sum(source_groups[key] for key in intersection)
    assert result.unmatched_distinct_tuples == len(source_groups.keys() - target_groups.keys())
    assert result.unreferenced_target_tuples == len(target_groups.keys() - source_groups.keys())

    reordered = _measure(list(reversed(source)), list(reversed(target)))
    assert reordered == result

    repeated_target = _measure(source, target + target)
    assert repeated_target.matched_distinct_tuples == result.matched_distinct_tuples
    assert repeated_target.matched_source_rows == result.matched_source_rows
    assert (
        repeated_target.target_counts.distinct_tuple_count
        == result.target_counts.distinct_tuple_count
    )


@given(source=_ROWS, target=_ROWS)
def test_relationship_matches_independent_set_and_frequency_oracle(
    source: list[tuple[object, object]], target: list[tuple[object, object]]
) -> None:
    _check_against_oracle(source, target)
