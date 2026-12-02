from typing import Annotated, Literal, Self

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

from mercatura.discovery.comparison import (
    compare_schemas,
)
from mercatura.discovery.comparison_schema import (
    DatasetComparison,
)
from mercatura.discovery.fingerprint import (
    fingerprint_model,
)
from mercatura.discovery.manifest import (
    SimulationIdentifier,
)
from mercatura.discovery.model import DatasetDefinition
from mercatura.discovery.observed_schema import ObservedSchema
from mercatura.discovery.schema import DeclaredSchema

"""
=================================================================================================

DISCOVERY CATALOGUE METADATA MODEL

=================================================================================================

Each catalogue entry will be a combination of the information collected from a number of
other increments. Specifically, the catalogue dataset is effectively the amalgamation of:

    CatalogueDataset
    ├── DatasetDefinition
    ├── Manifest row count
    ├── DeclaredSchema
    ├── ObservedSchema
    └── DatasetComparison

The consolidation of all these informational constituents provides downstream components
a broadly coherent view of each dataset.

------------------------------------------------------------------------------------------------

Overall, the metadata validation occurs at three distinct levels:

- CatalogueDataset has the validation responsbility for the reconciliation of evidence
  abount an individual dataset

- CataloguePayload is reponsible for the ensurance of identity across the entire catalogue
  and ordering integrity

- DiscoveryCatalogue implements the verification of content fingerprints

The core philosophy at play here is hierarchical invariance, were throughout validation
and transformation, an entity retains validity. In this case, an individual dataset is
to be internally consistent before participation in a valid catalogue. And that catalogue
must then also satisfy the requirements for the entire catalogue collection before its
content identity is trusted.

=================================================================================================
"""


Sha256Digest = Annotated[
    str,
    StringConstraints(
        pattern=r"^[0-9a-f]{64}$",
    ),
]


class CatalogueDataset(BaseModel):
    model_config = ConfigDict(
        frozen=True,
        extra="forbid",
    )

    definition: DatasetDefinition
    manifest_row_count: int = Field(ge=0)
    declared: DeclaredSchema
    observed: ObservedSchema
    comparison: DatasetComparison

    @property
    def qualified_name(self) -> str:
        return self.definition.qualified_name

    @model_validator(mode="after")
    def validate_evidence(self) -> Self:
        identity: str = self.qualified_name

        if self.definition.visibility != "source":
            raise ValueError(f"internal dataset in catalogue: {identity}")

        identities: set[str] = {
            self.declared.qualified_name,
            self.observed.qualified_name,
            self.comparison.qualified_name,
        }

        if identities != {identity}:
            raise ValueError(f"catalogue dataset identity mismatch: {identity}")

        if self.definition.model_name != self.declared.model_name:
            raise ValueError(f"catalogue model identity mismatch: {identity}")

        if self.manifest_row_count != self.observed.row_count:
            raise ValueError(f"manifest row count mismatch: {identity}")

        if self.observed.file_sha256 is None or self.observed.file_size_bytes is None:
            raise ValueError(f"missing source file fingerprint: {identity}")

        expected_file_name: str = f"{self.definition.dataset_name}.jsonl"

        if self.observed.file_name != expected_file_name:
            raise ValueError(f"unexpected source file name: {identity}")

        expected_comparison: DatasetComparison = compare_schemas(
            declared=self.declared,
            observed=self.observed,
        )

        if self.comparison != expected_comparison:
            raise ValueError(f"inconsistent catalogue comparison: {identity}")

        return self


class CataloguePayload(BaseModel):
    model_config = ConfigDict(
        frozen=True,
        extra="forbid",
    )

    schema_version: Literal[1] = 1
    policy_version: Literal["mercatura-jsonl-v1"] = "mercatura-jsonl-v1"
    simulation_id: SimulationIdentifier
    generator_version: str
    registry_sha256: Sha256Digest
    manifest_sha256: Sha256Digest
    datasets: Annotated[
        tuple[CatalogueDataset, ...],
        Field(min_length=1),
    ]

    @model_validator(mode="after")
    def validate_dataset_identities(self) -> Self:
        identities: list[str] = [dataset.qualified_name for dataset in self.datasets]

        if len(set(identities)) != len(identities):
            raise ValueError("duplicate catalogue dataset identities")

        names: list[SimulationIdentifier] = [
            dataset.definition.dataset_name for dataset in self.datasets
        ]

        if len(set(names)) != len(names):
            raise ValueError("duplicate unqualified catalogue dataset names")

        if identities != sorted(identities):
            raise ValueError("catalogue datasets must be sorted by identity")

        return self

    @property
    def dataset_count(self) -> int:
        return len(self.datasets)

    @property
    def row_count(self) -> int:
        return sum(dataset.observed.row_count for dataset in self.datasets)

    @property
    def declared_field_count(self) -> int:
        return sum(dataset.declared.field_count for dataset in self.datasets)

    @property
    def observed_field_count(self) -> int:
        return sum(dataset.observed.field_count for dataset in self.datasets)

    @property
    def compatible_count(self) -> int:
        return sum(dataset.comparison.status == "COMPATIBLE" for dataset in self.datasets)

    @property
    def incompatible_count(self) -> int:
        return sum(dataset.comparison.status == "INCOMPATIBLE" for dataset in self.datasets)

    @property
    def inconclusive_count(self) -> int:
        return sum(dataset.comparison.status == "INCONCLUSIVE" for dataset in self.datasets)

    def get_dataset(
        self,
        qualified_name: str,
    ) -> CatalogueDataset:
        for dataset in self.datasets:
            if dataset.qualified_name == qualified_name:
                return dataset

        raise KeyError(f"unknown catalogue dataset: {qualified_name}")


class DiscoveryCatalogue(BaseModel):
    model_config = ConfigDict(
        frozen=True,
        extra="forbid",
    )

    catalogue_id: Sha256Digest
    created_at: AwareDatetime
    payload: CataloguePayload

    @model_validator(mode="after")
    def validate_fingerprint(self) -> Self:
        expected: str = fingerprint_model(model=self.payload)

        if self.catalogue_id != expected:
            raise ValueError("catalogue fingerprint mismatch")

        return self
