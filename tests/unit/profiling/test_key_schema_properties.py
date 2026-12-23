from collections import Counter
from enum import Enum

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from mercatura.profiling.key_schema import (
    KeyColumn,
    KeyCounts,
    KeyDiscoveryPolicy,
    KeyDiscoveryProfile,
    KeyEvidence,
)
from mercatura.profiling.model import DatasetProfile, FieldPresenceProfile, ProfilingPolicy


class Marker(Enum):
    MISSING = "missing"


_VALUES: st.SearchStrategy[object] = st.one_of(
    st.just(Marker.MISSING),
    st.none(),
    st.booleans(),
    st.integers(min_value=-3, max_value=3),
    st.sampled_from(elements=["", "0", "1", "A", "a", "é", "e\u0301"]),
)
_ROWS: st.SearchStrategy[list[tuple[object, object]]] = st.lists(
    st.tuples(_VALUES, _VALUES),
    max_size=60,
)


@given(rows=_ROWS)
def test_concrete_composite_populations_satisfy_evidence_contract(
    rows: list[tuple[object, object]],
) -> None:
    missing = 0
    null = 0
    mismatch = 0
    frequencies: Counter[tuple[object, object]] = Counter()
    for left, right in rows:
        if left is Marker.MISSING or right is Marker.MISSING:
            missing += 1
        elif left is None or right is None:
            null += 1
        elif type(left) is not str or type(right) is not int:
            mismatch += 1
        else:
            frequencies[left, right] += 1

    result = KeyCounts(
        row_count=len(rows),
        missing_row_count=missing,
        null_row_count=null,
        physical_mismatch_row_count=mismatch,
        eligible_row_count=sum(frequencies.values()),
        distinct_tuple_count=len(frequencies),
        duplicate_group_count=sum(n > 1 for n in frequencies.values()),
    )

    assert result.duplicate_row_count == sum(n for n in frequencies.values() if n > 1)
    assert result.singleton_group_count == sum(n == 1 for n in frequencies.values())
    assert result.duplicate_row_count + result.singleton_group_count == result.eligible_row_count
    observed_unique = len(rows) > 0 and len(frequencies) == len(rows)
    assert (result.status == "OBSERVED_UNIQUE") == observed_unique
    assert (result.status == "DUPLICATE") == any(n > 1 for n in frequencies.values())

    fields = []
    for index, name in enumerate(("market", "product_id")):
        missing_count = sum(row[index] is Marker.MISSING for row in rows)
        null_count = sum(row[index] is None for row in rows)
        fields.append(
            FieldPresenceProfile(
                name=name,
                row_count=len(rows),
                present_count=len(rows) - missing_count,
                missing_count=missing_count,
                null_count=null_count,
            )
        )

    presence = DatasetProfile(
        catalogue_id="a" * 64,
        simulation_id="test-simulation",
        dataset_name="products",
        source_system="sales",
        source_sha256="b" * 64,
        engine_version="test",
        policy=ProfilingPolicy(),
        row_count=len(rows),
        fields=tuple(fields),
    )
    profile = KeyDiscoveryProfile(
        policy=KeyDiscoveryPolicy(),
        presence=presence,
        assessments=(
            KeyEvidence(
                columns=(
                    KeyColumn(name="market", kind="string"),
                    KeyColumn(name="product_id", kind="integer"),
                ),
                counts=result,
            ),
        ),
    )
    assert KeyDiscoveryProfile.model_validate_json(profile.model_dump_json()) == profile

    with pytest.raises(ValidationError, match="eligibility counts"):
        KeyCounts.model_validate(result.model_dump() | {"row_count": len(rows) + 1})
