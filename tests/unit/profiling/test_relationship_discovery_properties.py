from itertools import product
from typing import Literal

from hypothesis import given
from hypothesis import strategies as st

from mercatura.profiling.key_schema import KeyColumn, KeyCounts, KeyEvidence, KeyKind
from mercatura.profiling.relationship_discovery import (
    RelationshipDiscoveryPolicy,
    RelationshipSourceScope,
    RelationshipTargetScope,
    _build_decisions,
)
from mercatura.profiling.relationship_schema import RelationshipSnapshot

Mode = Literal["ABSENT", "UNSUPPORTED", "STRING", "INTEGER"]
_MODES: st.SearchStrategy[Mode] = st.sampled_from(
    elements=["ABSENT", "UNSUPPORTED", "STRING", "INTEGER"]
)
_NAMES = ("code", "id", "tenant")


def _snapshot(name: str) -> RelationshipSnapshot:
    return RelationshipSnapshot(
        catalogue_id="a" * 64,
        simulation_id="test",
        qualified_name=name,
        source_sha256="b" * 64,
        file_size_bytes=100,
        row_count=4,
    )


def _source(name: str, modes: tuple[Mode, Mode, Mode]) -> RelationshipSourceScope:
    fields = tuple(field for field, mode in zip(_NAMES, modes, strict=True) if mode != "ABSENT")
    supported: list[KeyColumn] = []
    for field, mode in zip(_NAMES, modes, strict=True):
        if mode in ("STRING", "INTEGER"):
            kind: KeyKind = "string" if mode == "STRING" else "integer"
            supported.append(KeyColumn(name=field, kind=kind))

    return RelationshipSourceScope(
        snapshot=_snapshot(name),
        declared_fields=fields,
        supported_columns=tuple(supported),
    )


def _target() -> RelationshipTargetScope:
    counts = KeyCounts(
        row_count=4,
        missing_row_count=0,
        null_row_count=0,
        physical_mismatch_row_count=0,
        eligible_row_count=4,
        distinct_tuple_count=4,
        duplicate_group_count=0,
    )
    return RelationshipTargetScope(
        snapshot=_snapshot("test.parent"),
        max_key_width=2,
        minimal_keys=(
            KeyEvidence(columns=(KeyColumn(name="id", kind="string"),), counts=counts),
            KeyEvidence(
                columns=(
                    KeyColumn(name="code", kind="string"),
                    KeyColumn(name="tenant", kind="integer"),
                ),
                counts=counts,
            ),
        ),
    )


def _check(modes: tuple[Mode, Mode, Mode]) -> None:
    source = _source("test.child", modes)
    target = _target()
    decisions = _build_decisions((source,), (target,), RelationshipDiscoveryPolicy())
    assert len(decisions) == 2

    actual = {decision.target_columns for decision in decisions if decision.reason == "CANDIDATE"}

    expected: set[tuple[str, ...]] = set()
    if modes[1] == "STRING":
        expected.add(("id",))
    if (modes[0], modes[2]) == ("STRING", "INTEGER"):
        expected.add(("code", "tenant"))
    assert actual == expected

    for decision in decisions:
        if decision.reason == "CANDIDATE":
            assert all(pair.source == pair.target for pair in decision.mapping.pairs)


@given(modes=st.tuples(_MODES, _MODES, _MODES))
def test_candidate_selection_is_exact_and_deterministic(modes: tuple[Mode, Mode, Mode]) -> None:
    _check(modes)


def test_all_declared_domain_combinations_against_oracle() -> None:
    modes: tuple[Mode, ...] = ("ABSENT", "UNSUPPORTED", "STRING", "INTEGER")
    for first, second, third in product(modes, repeat=3):
        _check((first, second, third))
