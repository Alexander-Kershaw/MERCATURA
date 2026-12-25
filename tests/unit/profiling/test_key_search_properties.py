from collections import Counter
from enum import Enum
from itertools import combinations

from hypothesis import given
from hypothesis import strategies as st

from mercatura.profiling.key_engine import SingleColumnKeyPlan
from mercatura.profiling.key_schema import (
    KeyColumn,
    KeyCounts,
    KeyDiscoveryPolicy,
    KeyDiscoveryProfile,
    KeyEvidence,
)
from mercatura.profiling.key_search import _complete_search
from mercatura.profiling.model import DatasetProfile, FieldPresenceProfile, ProfilingPolicy


class Marker(Enum):
    MISSING = "missing"


_COLUMNS = (
    KeyColumn(name="a", kind="string"),
    KeyColumn(name="b", kind="integer"),
    KeyColumn(name="c", kind="string"),
)
_VALUES: st.SearchStrategy[object] = st.one_of(
    st.just(Marker.MISSING),
    st.none(),
    st.booleans(),
    st.integers(min_value=0, max_value=2),
    st.sampled_from(elements=["", "a", "b"]),
)
_ROWS = st.lists(st.tuples(_VALUES, _VALUES, _VALUES), max_size=20)


def _oracle(
    rows: list[tuple[object, object, object]],
    columns: tuple[KeyColumn, ...],
) -> KeyEvidence:
    indexes = tuple(_COLUMNS.index(column) for column in columns)
    missing = 0
    nulls = 0
    mismatch = 0
    frequencies: Counter[tuple[object, ...]] = Counter()
    for row in rows:
        values = tuple(row[index] for index in indexes)
        if Marker.MISSING in values:
            missing += 1
        elif any(value is None for value in values):
            nulls += 1
        elif any(
            type(value) is not (str if column.kind == "string" else int)
            for column, value in zip(columns, values, strict=True)
        ):
            mismatch += 1
        else:
            frequencies[values] += 1

    return KeyEvidence(
        columns=columns,
        counts=KeyCounts(
            row_count=len(rows),
            missing_row_count=missing,
            null_row_count=nulls,
            physical_mismatch_row_count=mismatch,
            eligible_row_count=sum(frequencies.values()),
            distinct_tuple_count=len(frequencies),
            duplicate_group_count=sum(count > 1 for count in frequencies.values()),
        ),
    )


def _check_against_exhaustive(rows: list[tuple[object, object, object]], width: int) -> None:
    oracle = {
        tuple(column.name for column in columns): _oracle(rows, columns)
        for size in range(1, width + 1)
        for columns in combinations(_COLUMNS, size)
    }
    singletons = tuple(item for names, item in oracle.items() if len(names) == 1)
    fields = tuple(
        FieldPresenceProfile(
            name=item.column_names[0],
            row_count=len(rows),
            present_count=len(rows) - item.counts.missing_row_count,
            missing_count=item.counts.missing_row_count,
            null_count=item.counts.null_row_count,
        )
        for item in singletons
    )
    policy = KeyDiscoveryPolicy(max_key_width=width)
    presence = DatasetProfile(
        catalogue_id="a" * 64,
        simulation_id="test",
        dataset_name="example",
        source_system="test",
        source_sha256="b" * 64,
        engine_version="test",
        policy=ProfilingPolicy(),
        row_count=len(rows),
        fields=fields,
    )
    singleton_profile = KeyDiscoveryProfile(
        policy=policy, presence=presence, assessments=singletons
    )
    result = _complete_search(
        singleton_profile,
        SingleColumnKeyPlan(columns=_COLUMNS, skipped=()),
        lambda columns: oracle[tuple(column.name for column in columns)],
    )

    unique_sets = {
        frozenset(names)
        for names, item in oracle.items()
        if item.counts.status == "OBSERVED_UNIQUE"
    }
    expected = {names for names in unique_sets if not any(other < names for other in unique_sets)}
    actual = {frozenset(item.column_names) for item in result.minimal_keys}
    assert actual == expected
    for item in result.profile.assessments:
        assert item == oracle[item.column_names]

    assert result.search_set_count == len(oracle)
    for item in result.pruned:
        names = frozenset(item.column_names)
        assert names not in expected


@given(rows=_ROWS, width=st.integers(min_value=1, max_value=3))
def test_pruned_search_matches_exhaustive_minimal_keys(
    rows: list[tuple[object, object, object]], width: int
) -> None:
    _check_against_exhaustive(rows, width)
