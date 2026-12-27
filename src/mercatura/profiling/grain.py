from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from mercatura.discovery.catalogue_schema import CatalogueDataset, DiscoveryCatalogue
from mercatura.discovery.fingerprint import fingerprint_model
from mercatura.discovery.model import DatasetDefinition
from mercatura.discovery.observed_schema import ObservedField
from mercatura.profiling.key_engine import SingleColumnKeyPlan, plan_single_column_keys
from mercatura.profiling.key_schema import KeyColumn, KeyEvidence
from mercatura.profiling.key_search import KeySearchProfile, PrunedKeySet
from mercatura.profiling.model import DatasetProfile

GrainColumnName = Annotated[str, Field(strict=True, min_length=1)]
Rationale = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
GrainStatus = Literal[
    "EMPTY_POPULATION",
    "NO_SUPPORTED_COLUMNS",
    "NO_OBSERVED_MINIMAL_KEY",
    "ONE_OBSERVED_MINIMAL_KEY",
    "MULTIPLE_OBSERVED_MINIMAL_KEYS",
]
UnassessedReason = Literal["UNSUPPORTED_DECLARATION", "OUTSIDE_SEARCH_WIDTH"]
HypothesisStatus = Literal[
    "OBSERVED_UNIQUE",
    "PROVEN_NONMINIMAL_UNIQUE",
    "DUPLICATE",
    "INCOMPLETE",
    "EMPTY_POPULATION",
    "PROVEN_DUPLICATE_BY_BOUND",
    "PROVEN_INCOMPLETE",
    "UNASSESSED_UNSUPPORTED_DECLARATION",
    "UNASSESSED_OUTSIDE_SEARCH_WIDTH",
]


class GrainHypothesis(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    columns: Annotated[tuple[GrainColumnName, ...], Field(min_length=1)]
    rationale: Rationale

    @model_validator(mode="after")
    def validate_columns(self) -> Self:
        if self.columns != tuple(sorted(set(self.columns))):
            raise ValueError("grain hypothesis columns must be unique and sorted")

        return self


class GrainHypothesisAssessment(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    hypothesis: GrainHypothesis
    evidence: KeyEvidence | PrunedKeySet | UnassessedReason

    @model_validator(mode="after")
    def validate_identity(self) -> Self:
        if (
            isinstance(self.evidence, (KeyEvidence, PrunedKeySet))
            and self.evidence.column_names != self.hypothesis.columns
        ):
            raise ValueError("grain hypothesis and assessment column sets differ")

        return self

    @property
    def basis(self) -> Literal["EXACT_MEASUREMENT", "SEARCH_PRUNING", "OUTSIDE_SCOPE"]:
        if isinstance(self.evidence, KeyEvidence):
            return "EXACT_MEASUREMENT"

        if isinstance(self.evidence, PrunedKeySet):
            return "SEARCH_PRUNING"

        return "OUTSIDE_SCOPE"

    @property
    def status(self) -> HypothesisStatus:
        if isinstance(self.evidence, KeyEvidence):
            return self.evidence.counts.status

        if isinstance(self.evidence, PrunedKeySet):
            if self.evidence.reason == "UNIQUE_PROPER_SUBSET":
                return "PROVEN_NONMINIMAL_UNIQUE"

            if self.evidence.reason == "CARDINALITY_UPPER_BOUND":
                return "PROVEN_DUPLICATE_BY_BOUND"

            if self.evidence.reason == "INCOMPLETE_SINGLETON":
                return "PROVEN_INCOMPLETE"

            return "EMPTY_POPULATION"

        if self.evidence == "UNSUPPORTED_DECLARATION":
            return "UNASSESSED_UNSUPPORTED_DECLARATION"

        return "UNASSESSED_OUTSIDE_SEARCH_WIDTH"


class GrainProfile(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    schema_version: Literal[1] = 1
    policy_version: Literal["mercatura-grain-v1"] = "mercatura-grain-v1"
    definition: DatasetDefinition
    key_search: KeySearchProfile
    hypotheses: tuple[GrainHypothesis, ...] = ()

    @model_validator(mode="after")
    def validate_scope(self) -> Self:
        presence: DatasetProfile = self.key_search.profile.presence
        if (
            self.definition.visibility != "source"
            or self.definition.source_system != presence.source_system
            or self.definition.dataset_name != presence.dataset_name
        ):
            raise ValueError("grain definition differs from key search dataset")

        declared: set[str] = {column.name for column in self.key_search.supported_columns} | {
            item.name
            for item in self.key_search.skipped_fields
            if item.reason == "UNSUPPORTED_DECLARATION"
        }
        order: tuple[tuple[int, tuple[GrainColumnName, ...]], ...] = tuple(
            (len(item.columns), item.columns) for item in self.hypotheses
        )
        if order != tuple(sorted(set(order))):
            raise ValueError("grain hypotheses must be unique and sorted by width and columns")

        for hypothesis in self.hypotheses:
            if not set(hypothesis.columns) <= declared:
                raise ValueError("grain hypothesis references a field outside the declared schema")

        return self

    @property
    def key_search_id(self) -> str:
        return fingerprint_model(model=self.key_search)

    @property
    def minimal_keys(self) -> tuple[KeyEvidence, ...]:
        return self.key_search.minimal_keys

    @property
    def status(self) -> GrainStatus:
        if self.key_search.profile.presence.row_count == 0:
            return "EMPTY_POPULATION"

        if not self.key_search.supported_columns:
            return "NO_SUPPORTED_COLUMNS"

        count: int = len(self.minimal_keys)
        if count == 0:
            return "NO_OBSERVED_MINIMAL_KEY"

        if count == 1:
            return "ONE_OBSERVED_MINIMAL_KEY"

        return "MULTIPLE_OBSERVED_MINIMAL_KEYS"

    @property
    def assessments(self) -> tuple[GrainHypothesisAssessment, ...]:
        measured: dict[tuple[str, ...], KeyEvidence] = {
            item.column_names: item for item in self.key_search.profile.assessments
        }
        pruned: dict[tuple[str, ...], PrunedKeySet] = {
            item.column_names: item for item in self.key_search.pruned
        }
        supported: set[str] = {column.name for column in self.key_search.supported_columns}
        max_width: int = self.key_search.profile.policy.max_key_width
        results: list[GrainHypothesisAssessment] = []
        for hypothesis in self.hypotheses:
            names: tuple[GrainColumnName, ...] = hypothesis.columns
            evidence: KeyEvidence | PrunedKeySet | UnassessedReason
            if not set(names) <= supported:
                evidence = "UNSUPPORTED_DECLARATION"
            elif len(names) > max_width:
                evidence = "OUTSIDE_SEARCH_WIDTH"
            elif names in measured:
                evidence = measured[names]
            else:
                evidence = pruned[names]

            results.append(GrainHypothesisAssessment(hypothesis=hypothesis, evidence=evidence))

        return tuple(results)


def validate_grain_profile(catalogue: DiscoveryCatalogue, report: GrainProfile) -> None:
    dataset: CatalogueDataset = catalogue.payload.get_dataset(
        qualified_name=report.definition.qualified_name
    )
    search: KeySearchProfile = report.key_search
    presence: DatasetProfile = search.profile.presence
    if (
        report.definition != dataset.definition
        or presence.catalogue_id != catalogue.catalogue_id
        or presence.simulation_id != catalogue.payload.simulation_id
        or presence.source_sha256 != dataset.observed.file_sha256
        or presence.row_count != dataset.observed.row_count
    ):
        raise ValueError("grain profile snapshot or declared definition differs from catalogue")

    plan: SingleColumnKeyPlan = plan_single_column_keys(dataset, policy=search.profile.policy)
    if search.supported_columns != plan.columns or search.skipped_fields != plan.skipped:
        raise ValueError("grain key search field scope differs from catalogue")

    observed: dict[str, ObservedField] = {item.name: item for item in dataset.observed.fields}
    for field in presence.fields:
        item: ObservedField | None = observed.get(field.name)
        present: int = item.present_count if item is not None else 0
        nulls: int = item.null_count if item is not None else 0
        if (
            field.present_count != present
            or field.null_count != nulls
            or field.missing_count != presence.row_count - present
        ):
            raise ValueError("grain key search presence differs from catalogue")

    for assessment in search.profile.assessments:
        if len(assessment.columns) != 1:
            continue

        column: KeyColumn = assessment.columns[0]
        item = observed.get(column.name)
        eligible: int = (
            sum(count.count for count in item.type_counts if count.kind == column.kind)
            if item is not None
            else 0
        )
        if assessment.counts.eligible_row_count != eligible:
            raise ValueError("grain singleton eligibility differs from catalogue")


def interpret_dataset_grain(
    catalogue: DiscoveryCatalogue,
    *,
    qualified_name: str,
    key_search: KeySearchProfile,
    hypotheses: tuple[GrainHypothesis, ...] = (),
) -> GrainProfile:
    dataset: CatalogueDataset = catalogue.payload.get_dataset(qualified_name)
    ordered: tuple[GrainHypothesis, ...] = tuple(
        sorted(hypotheses, key=lambda item: (len(item.columns), item.columns))
    )
    report = GrainProfile(definition=dataset.definition, key_search=key_search, hypotheses=ordered)
    validate_grain_profile(catalogue, report)
    return report
