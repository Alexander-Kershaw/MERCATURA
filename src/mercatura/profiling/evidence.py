from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, model_validator

from mercatura.discovery.catalogue_schema import (
    CatalogueDataset,
    DiscoveryCatalogue,
    Sha256Digest,
)
from mercatura.discovery.fingerprint import fingerprint_model
from mercatura.discovery.observed_schema import ObservedField
from mercatura.profiling.descriptive_schema import (
    DescriptiveProfile,
    ScalarFrequencyProfile,
    validate_numeric_policy,
)
from mercatura.profiling.logical import validate_logical_scope
from mercatura.profiling.logical_schema import LogicalProfile
from mercatura.profiling.model import DatasetProfile
from mercatura.profiling.structural import StructuralProfile, validate_structural_profile


def _validate_presence(
    catalogue: DiscoveryCatalogue, dataset: CatalogueDataset, presence: DatasetProfile
) -> None:
    if (
        presence.qualified_name != dataset.qualified_name
        or presence.catalogue_id != catalogue.catalogue_id
        or presence.simulation_id != catalogue.payload.simulation_id
        or presence.source_sha256 != dataset.observed.file_sha256
        or presence.row_count != dataset.observed.row_count
    ):
        raise ValueError(f"profiling snapshot differs from catalogue: {dataset.qualified_name}")

    observed: dict[str, ObservedField] = {item.name: item for item in dataset.observed.fields}
    expected_names: set[str] = set(observed) | {item.name for item in dataset.declared.fields}
    if {item.name for item in presence.fields} != expected_names:
        raise ValueError(f"profiling presence field scope differs: {dataset.qualified_name}")

    for field in presence.fields:
        item: ObservedField | None = observed.get(field.name)
        present: int = item.present_count if item is not None else 0
        nulls: int = item.null_count if item is not None else 0
        if (
            field.present_count != present
            or field.null_count != nulls
            or field.missing_count != presence.row_count - present
        ):
            raise ValueError(
                f"profiling presence counts differ: {dataset.qualified_name}.{field.name}"
            )


class DatasetEvidence(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    descriptive: DescriptiveProfile
    logical: LogicalProfile

    @property
    def qualified_name(self) -> str:
        return self.descriptive.qualified_name


class ProfilingEvidencePayload(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    schema_version: Literal[1] = 1
    policy_version: Literal["mercatura-profiling-evidence-v1"] = "mercatura-profiling-evidence-v1"
    catalogue: DiscoveryCatalogue
    datasets: tuple[DatasetEvidence, ...]
    structural: StructuralProfile

    @model_validator(mode="after")
    def validate_evidence(self) -> Self:
        catalogue: DiscoveryCatalogue = self.catalogue
        names: tuple[str, ...] = tuple(item.qualified_name for item in catalogue.payload.datasets)
        if tuple(item.qualified_name for item in self.datasets) != names:
            raise ValueError(
                "profiling evidence must cover the complete catalogue in canonical order"
            )

        validate_structural_profile(catalogue=catalogue, report=self.structural)

        for dataset, evidence, grain in zip(
            catalogue.payload.datasets, self.datasets, self.structural.grains, strict=True
        ):
            for presence in (
                evidence.descriptive.presence,
                evidence.logical.presence,
                grain.key_search.profile.presence,
            ):
                _validate_presence(catalogue, dataset, presence)

            validate_numeric_policy(dataset=dataset, policy=evidence.descriptive.policy)
            observed: dict[str, ObservedField] = {
                item.name: item for item in dataset.observed.fields
            }
            for descriptive in evidence.descriptive.fields:
                item: ObservedField | None = observed.get(descriptive.name)
                non_scalar: bool = item is not None and bool(
                    {"array", "object"} & set(item.non_null_types)
                )
                if (descriptive.scalar is None) != non_scalar:
                    raise ValueError(f"descriptive scalar scope differs: {descriptive.name}")

            validate_logical_scope(dataset=dataset, report=evidence.logical)

            for key in grain.key_search.profile.assessments:
                if len(key.columns) != 1 or key.columns[0].kind != "string":
                    continue
                name: str = key.columns[0].name
                observation: ObservedField | None = observed.get(name)
                if observation is None or observation.non_null_types != ("string",):
                    continue
                scalar: ScalarFrequencyProfile | None = evidence.descriptive.get_field(name).scalar
                if scalar is None or (
                    scalar.non_null_count != key.counts.eligible_row_count
                    or scalar.distinct_count != key.counts.distinct_tuple_count
                    or scalar.singleton_count != key.counts.singleton_group_count
                ):
                    raise ValueError(f"string distribution differs from singleton key: {name}")

        return self

    def get_dataset(self, qualified_name: str) -> DatasetEvidence:
        for dataset in self.datasets:
            if dataset.qualified_name == qualified_name:
                return dataset

        raise KeyError(f"unknown profiling evidence dataset: {qualified_name}")


class ProfilingEvidence(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    evidence_id: Sha256Digest
    payload: ProfilingEvidencePayload

    @model_validator(mode="after")
    def validate_fingerprint(self) -> Self:
        if fingerprint_model(model=self.payload) != self.evidence_id:
            raise ValueError("profiling evidence fingerprint mismatch")

        return self


def consolidate_profiling_evidence(
    catalogue: DiscoveryCatalogue,
    *,
    descriptive_profiles: tuple[DescriptiveProfile, ...],
    logical_profiles: tuple[LogicalProfile, ...],
    structural: StructuralProfile,
) -> ProfilingEvidence:
    names: tuple[str, ...] = tuple(item.qualified_name for item in catalogue.payload.datasets)
    descriptive: dict[str, DescriptiveProfile] = {
        item.qualified_name: item for item in descriptive_profiles
    }
    logical: dict[str, LogicalProfile] = {item.qualified_name: item for item in logical_profiles}
    if (
        len(descriptive_profiles) != len(names)
        or len(logical_profiles) != len(names)
        or set(descriptive) != set(names)
        or set(logical) != set(names)
    ):
        raise ValueError("profiling inputs must cover every catalogue dataset exactly once")

    payload = ProfilingEvidencePayload(
        catalogue=catalogue,
        datasets=tuple(
            DatasetEvidence(descriptive=descriptive[name], logical=logical[name]) for name in names
        ),
        structural=structural,
    )
    return ProfilingEvidence(evidence_id=fingerprint_model(model=payload), payload=payload)
