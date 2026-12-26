from _hashlib import HASH
from collections import Counter
from dataclasses import dataclass, field
from hashlib import sha256
from pathlib import Path
from sys import getsizeof

from mercatura.discovery.catalogue_schema import CatalogueDataset, DiscoveryCatalogue
from mercatura.discovery.observed import classify_json_value, parse_jsonl_record
from mercatura.discovery.observed_schema import JsonKind, ObservedField, ObservedSchema
from mercatura.discovery.schema import DeclaredField
from mercatura.profiling.dependency_schema import (
    DependencySnapshot,
    FunctionalDependencyCounts,
    FunctionalDependencyProfile,
    FunctionalDependencyRequest,
)
from mercatura.profiling.key_engine import (
    MAX_JSONL_RECORD_BYTES,
    KeyScanLimits,
    KeyScanResourceLimitError,
    _resolve_key_kind,
)
from mercatura.profiling.key_schema import KeyColumn, KeyKind

Value = str | int
Determinant = tuple[Value, ...]


@dataclass(slots=True)
class _DependencyBudget:
    limits: KeyScanLimits
    entries: int = 0
    key_object_bytes: int = 0

    def reserve(self, *, entries: int, charge: int) -> None:
        if self.entries + entries > self.limits.max_distinct_values:
            raise KeyScanResourceLimitError("dependency distinct entry budget exceeded")

        if self.key_object_bytes + charge > self.limits.max_key_object_bytes:
            raise KeyScanResourceLimitError("dependency key object byte budget exceeded")

        self.entries += entries
        self.key_object_bytes += charge


@dataclass(slots=True)
class _DeterminantGroup:
    first_dependent: Value
    rows: int = 1
    other_dependents: set[Value] | None = None

    def observe(self, value: Value, budget: _DependencyBudget) -> None:
        if value != self.first_dependent:
            others: set[str | int] | None = self.other_dependents
            if others is None or value not in others:
                budget.reserve(entries=1, charge=getsizeof(value))
                if others is None:
                    self.other_dependents = {value}
                else:
                    others.add(value)

        self.rows += 1

    @property
    def distinct_dependents(self) -> int:
        return 1 + (len(self.other_dependents) if self.other_dependents is not None else 0)


@dataclass(slots=True)
class _ComponentState:
    column: KeyColumn
    type_counts: Counter[JsonKind] = field(default_factory=Counter)


@dataclass(slots=True)
class _PopulationState:
    components: tuple[_ComponentState, ...]
    groups: dict[Determinant, _DeterminantGroup] = field(default_factory=dict)
    rows: int = 0
    missing: int = 0
    nulls: int = 0
    mismatch: int = 0
    eligible: int = 0

    def observe(self, record: dict[str, object], budget: _DependencyBudget) -> None:
        self.rows += 1
        missing = False
        nulls = False
        mismatch = False
        values: list[Value] = []

        for component in self.components:
            name = component.column.name
            if name not in record:
                missing = True
                continue

            value = record[name]
            component.type_counts[classify_json_value(value)] += 1
            if value is None:
                nulls = True
            elif component.column.kind == "string" and isinstance(value, str):
                values.append(value)
            elif (
                component.column.kind == "integer"
                and isinstance(value, int)
                and not isinstance(value, bool)
            ):
                values.append(value)
            else:
                mismatch = True

        if missing:
            self.missing += 1
        elif nulls:
            self.nulls += 1
        elif mismatch:
            self.mismatch += 1
        else:
            self._observe_eligible(tuple(values[:-1]), values[-1], budget)

    def _observe_eligible(
        self, key: Determinant, dependent: Value, budget: _DependencyBudget
    ) -> None:
        previous: _DeterminantGroup | None = self.groups.get(key)
        if previous is None:
            charge: int = (
                getsizeof(key) + sum(getsizeof(value) for value in key) + getsizeof(dependent)
            )
            budget.reserve(entries=2, charge=charge)
            self.groups[key] = _DeterminantGroup(first_dependent=dependent)
        else:
            previous.observe(dependent, budget)

        self.eligible += 1

    def finish(self) -> FunctionalDependencyCounts:
        repeated = 0
        combined = 0
        violating = 0
        affected = 0
        for group in self.groups.values():
            distinct = group.distinct_dependents
            combined += distinct
            if group.rows > 1:
                repeated += 1

            if distinct > 1:
                violating += 1
                affected += group.rows

        return FunctionalDependencyCounts(
            row_count=self.rows,
            missing_row_count=self.missing,
            null_row_count=self.nulls,
            physical_mismatch_row_count=self.mismatch,
            eligible_row_count=self.eligible,
            distinct_determinant_count=len(self.groups),
            repeated_determinant_group_count=repeated,
            distinct_combined_tuple_count=combined,
            violating_group_count=violating,
            violating_row_count=affected,
        )


def _resolve_column(dataset: CatalogueDataset, name: str) -> KeyColumn:
    declared: DeclaredField = dataset.declared.get_field(name)
    kind = _resolve_key_kind(declared.data_type)
    if kind is None:
        raise ValueError("dependency column declaration is unsupported")

    return KeyColumn(name=name, kind=kind)


def _snapshot(catalogue: DiscoveryCatalogue, dataset: CatalogueDataset) -> DependencySnapshot:
    observation: ObservedSchema = dataset.observed
    if observation.file_sha256 is None or observation.file_size_bytes is None:
        raise ValueError("dependency source fingerprint missing")

    return DependencySnapshot(
        catalogue_id=catalogue.catalogue_id,
        simulation_id=catalogue.payload.simulation_id,
        qualified_name=dataset.qualified_name,
        source_sha256=observation.file_sha256,
        file_size_bytes=observation.file_size_bytes,
        row_count=observation.row_count,
    )


def _validate_component_evidence(dataset: CatalogueDataset, state: _PopulationState) -> None:
    observed: dict[str, ObservedField] = {item.name: item for item in dataset.observed.fields}
    for component in state.components:
        item: ObservedField | None = observed.get(component.column.name)
        actual = component.type_counts
        if item is None:
            if actual:
                raise ValueError("dependency component evidence differs from catalogue")

            continue

        present: int = sum(actual.values())
        expected: tuple[tuple[str, int], ...] = tuple(
            sorted((count.kind, count.count) for count in item.type_counts)
        )
        if (
            present != item.present_count
            or state.rows - present != item.missing_count
            or actual["null"] != item.null_count
            or tuple(sorted(actual.items())) != expected
        ):
            raise ValueError("dependency component evidence differs from catalogue")


def _scan_population(
    dataset: CatalogueDataset,
    snapshot: DependencySnapshot,
    path: Path,
    columns: tuple[KeyColumn, ...],
    budget: _DependencyBudget,
) -> FunctionalDependencyCounts:
    expected_names: set[str] = {item.name for item in dataset.observed.fields} | {
        item.name for item in dataset.declared.fields
    }
    state = _PopulationState(tuple(_ComponentState(column) for column in columns))
    digest: HASH = sha256()
    size = 0

    with path.open(mode="rb") as stream:
        while line := stream.readline(MAX_JSONL_RECORD_BYTES + 1):
            if len(line) > MAX_JSONL_RECORD_BYTES:
                raise KeyScanResourceLimitError("dependency JSONL record exceeds execution limit")

            digest.update(line)
            size += len(line)
            record = parse_jsonl_record(line, path=path, line_number=state.rows + 1)
            if record.keys() - expected_names:
                raise ValueError("dependency scan encountered field outside catalogue")

            state.observe(record, budget)

    if digest.hexdigest() != snapshot.source_sha256 or size != snapshot.file_size_bytes:
        raise ValueError("source fingerprint mismatch during dependency profiling")

    if state.rows != snapshot.row_count:
        raise ValueError("dependency scan row count differs from catalogue")

    _validate_component_evidence(dataset, state)
    return state.finish()


def profile_functional_dependency(
    catalogue: DiscoveryCatalogue,
    *,
    estate_directory: Path,
    request: FunctionalDependencyRequest,
    limits: KeyScanLimits | None = None,
) -> FunctionalDependencyProfile:

    if estate_directory.name != catalogue.payload.simulation_id:
        raise ValueError("estate directory does not match catalogue simulation")

    if limits is None:
        limits = KeyScanLimits()

    dataset: CatalogueDataset = catalogue.payload.get_dataset(qualified_name=request.qualified_name)
    determinants: tuple[KeyColumn, ...] = tuple(
        _resolve_column(dataset, name) for name in request.determinant_columns
    )
    dependent: KeyColumn = _resolve_column(dataset=dataset, name=request.dependent_column)
    kinds: tuple[KeyKind, ...] = tuple(column.kind for column in determinants)
    snapshot: DependencySnapshot = _snapshot(catalogue, dataset)
    counts: FunctionalDependencyCounts = _scan_population(
        dataset,
        snapshot,
        path=estate_directory / "data" / dataset.observed.file_name,
        columns=(*determinants, dependent),
        budget=_DependencyBudget(limits),
    )
    return FunctionalDependencyProfile(
        request=request,
        snapshot=snapshot,
        determinant_kinds=kinds,
        dependent_kind=dependent.kind,
        counts=counts,
    )
