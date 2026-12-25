from _hashlib import HASH
from dataclasses import dataclass, field
from hashlib import sha256
from pathlib import Path
from sys import getsizeof

from mercatura.discovery.catalogue_schema import CatalogueDataset, DiscoveryCatalogue
from mercatura.discovery.observed import parse_jsonl_record
from mercatura.discovery.observed_schema import ObservedField, ObservedSchema
from mercatura.discovery.schema import DeclaredField
from mercatura.profiling.key_engine import (
    MAX_JSONL_RECORD_BYTES,
    KeyScanLimits,
    KeyScanResourceLimitError,
    _resolve_key_kind,
)
from mercatura.profiling.key_schema import KeyColumn, KeyCounts, KeyKind
from mercatura.profiling.relationship_schema import (
    RelationshipMapping,
    RelationshipProfile,
    RelationshipSnapshot,
)

KeyTuple = tuple[str | int, ...]


@dataclass(slots=True)
class _RelationshipBudget:
    limits: KeyScanLimits
    entries: int = 0
    key_object_bytes: int = 0

    def reserve(self, key: KeyTuple) -> None:
        charge: int = getsizeof(key) + sum(getsizeof(value) for value in key)
        if self.entries >= self.limits.max_distinct_values:
            raise KeyScanResourceLimitError("relationship distinct entry budget exceeded")

        if self.key_object_bytes + charge > self.limits.max_key_object_bytes:
            raise KeyScanResourceLimitError("relationship key object byte budget exceeded")

        self.entries += 1
        self.key_object_bytes += charge


@dataclass(slots=True)
class _ComponentState:
    column: KeyColumn
    present: int = 0
    nulls: int = 0
    eligible: int = 0


@dataclass(slots=True)
class _PopulationState:
    components: tuple[_ComponentState, ...]
    groups: dict[KeyTuple, bool] = field(default_factory=dict)
    rows: int = 0
    missing: int = 0
    nulls: int = 0
    mismatch: int = 0
    eligible: int = 0
    duplicate_groups: int = 0
    matched_rows: int = 0
    matched_distinct: int = 0

    def observe(
        self,
        record: dict[str, object],
        budget: _RelationshipBudget,
        target_groups: dict[KeyTuple, bool] | None,
    ) -> None:
        self.rows += 1
        missing = False
        nulls = False
        mismatch = False
        values: list[str | int] = []
        for component in self.components:
            name: str = component.column.name
            if name not in record:
                missing = True
                continue

            component.present += 1
            value = record[name]
            if value is None:
                nulls = True
                component.nulls += 1
            elif component.column.kind == "string" and isinstance(value, str):
                values.append(value)
                component.eligible += 1
            elif (
                component.column.kind == "integer"
                and isinstance(value, int)
                and not isinstance(value, bool)
            ):
                values.append(value)
                component.eligible += 1
            else:
                mismatch = True

        if missing:
            self.missing += 1
        elif nulls:
            self.nulls += 1
        elif mismatch:
            self.mismatch += 1
        else:
            key: tuple[str | int, ...] = tuple(values)
            previous: bool | None = self.groups.get(key)
            matched: bool = target_groups is not None and key in target_groups
            if previous is None:
                budget.reserve(key)
                self.groups[key] = False
                if matched:
                    self.matched_distinct += 1
            elif not previous:
                self.groups[key] = True
                self.duplicate_groups += 1

            self.eligible += 1
            if matched:
                self.matched_rows += 1

    def finish(self) -> KeyCounts:
        return KeyCounts(
            row_count=self.rows,
            missing_row_count=self.missing,
            null_row_count=self.nulls,
            physical_mismatch_row_count=self.mismatch,
            eligible_row_count=self.eligible,
            distinct_tuple_count=len(self.groups),
            duplicate_group_count=self.duplicate_groups,
        )


def _resolve_column(dataset: CatalogueDataset, name: str) -> KeyColumn:
    declared: DeclaredField = dataset.declared.get_field(name)
    kind = _resolve_key_kind(declared.data_type)
    if kind is None:
        raise ValueError("relationship column declaration is unsupported")

    return KeyColumn(name=name, kind=kind)


def _snapshot(catalogue: DiscoveryCatalogue, dataset: CatalogueDataset) -> RelationshipSnapshot:
    observation: ObservedSchema = dataset.observed
    if observation.file_sha256 is None or observation.file_size_bytes is None:
        raise ValueError("relationship source fingerprint missing")

    return RelationshipSnapshot(
        catalogue_id=catalogue.catalogue_id,
        simulation_id=catalogue.payload.simulation_id,
        qualified_name=dataset.qualified_name,
        source_sha256=observation.file_sha256,
        file_size_bytes=observation.file_size_bytes,
        row_count=observation.row_count,
    )


def _scan_population(
    dataset: CatalogueDataset,
    snapshot: RelationshipSnapshot,
    path: Path,
    columns: tuple[KeyColumn, ...],
    budget: _RelationshipBudget,
    target_groups: dict[KeyTuple, bool] | None = None,
) -> _PopulationState:
    observed: dict[str, ObservedField] = {item.name: item for item in dataset.observed.fields}
    expected_names: set[str] = set(observed) | {item.name for item in dataset.declared.fields}
    state = _PopulationState(components=tuple(_ComponentState(column) for column in columns))
    digest: HASH = sha256()
    size = 0

    with path.open(mode="rb") as stream:
        while line := stream.readline(MAX_JSONL_RECORD_BYTES + 1):
            if len(line) > MAX_JSONL_RECORD_BYTES:
                raise KeyScanResourceLimitError("relationship JSONL record exceeds execution limit")

            digest.update(line)
            size += len(line)
            record: dict[str, object] = parse_jsonl_record(
                line, path=path, line_number=state.rows + 1
            )
            if record.keys() - expected_names:
                raise ValueError("relationship scan encountered field outside catalogue")

            state.observe(record, budget, target_groups)

    if digest.hexdigest() != snapshot.source_sha256 or size != snapshot.file_size_bytes:
        raise ValueError("source fingerprint mismatch during relationship profiling")

    if state.rows != snapshot.row_count:
        raise ValueError("relationship scan row count differs from catalogue")

    for component in state.components:
        item: ObservedField | None = observed.get(component.column.name)
        present: int = item.present_count if item is not None else 0
        nulls: int = item.null_count if item is not None else 0
        eligible: int = (
            sum(count.count for count in item.type_counts if count.kind == component.column.kind)
            if item is not None
            else 0
        )
        if (
            component.present != present
            or component.nulls != nulls
            or component.eligible != eligible
        ):
            raise ValueError("relationship component evidence differs from catalogue")

    return state


def profile_relationship(
    catalogue: DiscoveryCatalogue,
    *,
    estate_directory: Path,
    mapping: RelationshipMapping,
    limits: KeyScanLimits | None = None,
) -> RelationshipProfile:

    if estate_directory.name != catalogue.payload.simulation_id:
        raise ValueError("estate directory does not match catalogue simulation")

    if limits is None:
        limits = KeyScanLimits()

    source: CatalogueDataset = catalogue.payload.get_dataset(qualified_name=mapping.source_dataset)
    target: CatalogueDataset = catalogue.payload.get_dataset(qualified_name=mapping.target_dataset)
    source_columns: tuple[KeyColumn, ...] = tuple(
        _resolve_column(dataset=source, name=pair.source) for pair in mapping.pairs
    )
    target_columns: tuple[KeyColumn, ...] = tuple(
        _resolve_column(dataset=target, name=pair.target) for pair in mapping.pairs
    )
    kinds: tuple[KeyKind, ...] = tuple(column.kind for column in source_columns)
    if kinds != tuple(column.kind for column in target_columns):
        raise ValueError("relationship component domains differ")

    source_snapshot: RelationshipSnapshot = _snapshot(catalogue, dataset=source)
    target_snapshot: RelationshipSnapshot = _snapshot(catalogue, dataset=target)
    budget = _RelationshipBudget(limits)
    target_state: _PopulationState = _scan_population(
        dataset=target,
        snapshot=target_snapshot,
        path=estate_directory / "data" / target.observed.file_name,
        columns=target_columns,
        budget=budget,
    )
    source_state: _PopulationState = _scan_population(
        dataset=source,
        snapshot=source_snapshot,
        path=estate_directory / "data" / source.observed.file_name,
        columns=source_columns,
        budget=budget,
        target_groups=target_state.groups,
    )
    return RelationshipProfile(
        mapping=mapping,
        component_kinds=kinds,
        source_snapshot=source_snapshot,
        target_snapshot=target_snapshot,
        source_counts=source_state.finish(),
        target_counts=target_state.finish(),
        matched_source_rows=source_state.matched_rows,
        matched_distinct_tuples=source_state.matched_distinct,
    )
