from typing import Annotated

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
)

SimulationIdentifier = Annotated[
    str,
    StringConstraints(
        pattern=r"^[A-Za-z0-9_-]+$",
    ),
]


class ManifestDataset(BaseModel):
    model_config = ConfigDict(
        frozen=True,
        extra="ignore",
    )

    dataset_name: str
    row_count: int = Field(ge=0)
    file_name: str | None = None


class ProducerManifest(BaseModel):
    model_config = ConfigDict(
        frozen=True,
        extra="ignore",
    )

    simulation_id: SimulationIdentifier
    generator_version: str
    reconciliation_passed: bool
    source_datasets: tuple[ManifestDataset, ...]
    internal_datasets: tuple[ManifestDataset, ...]


def index_manifest_entries(
    entries: tuple[ManifestDataset, ...],
) -> dict[str, ManifestDataset]:

    indexed: dict[str, ManifestDataset] = {entry.dataset_name: entry for entry in entries}

    if len(indexed) != len(entries):
        raise ValueError("duplicate manifest dataset identities")

    return indexed
