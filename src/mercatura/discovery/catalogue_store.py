import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from mercatura.discovery.catalogue_schema import (
    CataloguePayload,
    DiscoveryCatalogue,
)
from mercatura.discovery.comparison_schema import DatasetComparison


def load_catalogue(
    path: Path,
) -> DiscoveryCatalogue:

    return DiscoveryCatalogue.model_validate_json(json_data=path.read_bytes())


def _atomic_write(
    path: Path,
    content: bytes,
) -> None:

    path.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    temporary_path: Path | None = None

    try:
        with NamedTemporaryFile(
            mode="wb",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as temporary_file:
            temporary_path = Path(temporary_file.name)

            temporary_file.write(content)
            temporary_file.flush()

            os.fsync(fd=temporary_file.fileno())

        os.replace(
            src=temporary_path,
            dst=path,
        )

    finally:
        if temporary_path is not None:
            temporary_path.unlink(
                missing_ok=True,
            )


def publish_catalogue(
    catalogue: DiscoveryCatalogue,
    output_root: Path,
) -> Path:

    destination: Path = (
        output_root / catalogue.payload.simulation_id / catalogue.catalogue_id / "catalogue.json"
    )

    if destination.exists():
        existing: DiscoveryCatalogue = load_catalogue(path=destination)

        if existing.catalogue_id != catalogue.catalogue_id or existing.payload != catalogue.payload:
            raise ValueError("catalogue content-address collision")

        return destination

    content: bytes = (catalogue.model_dump_json(indent=2) + "\n").encode(encoding="utf-8")

    _atomic_write(
        destination,
        content,
    )

    return destination


def render_catalogue_report(
    catalogue: DiscoveryCatalogue,
) -> str:

    payload: CataloguePayload = catalogue.payload

    lines: list[str] = [
        "# Mercatura Source Discovery Report",
        "",
        f"- Simulation: `{payload.simulation_id}`",
        f"- Catalogue: `{catalogue.catalogue_id}`",
        f"- Created: {catalogue.created_at.isoformat()}",
        f"- Schema version: {payload.schema_version}",
        f"- Policy version: `{payload.policy_version}`",
        "",
        "## Summary",
        "",
        "| Metric | Result |",
        "|---|---:|",
        f"| Datasets | {payload.dataset_count} |",
        f"| Records | {payload.row_count:,} |",
        f"| Declared fields | {payload.declared_field_count} |",
        f"| Observed fields | {payload.observed_field_count} |",
        f"| Compatible | {payload.compatible_count} |",
        f"| Incompatible | {payload.incompatible_count} |",
        f"| Inconclusive | {payload.inconclusive_count} |",
        "",
        "## Dataset inventory",
        "",
        "| Dataset | Rows | Declared fields | Observed fields | Errors | Information | Status |",
        "|---|---:|---:|---:|---:|---:|---|",
    ]

    for dataset in payload.datasets:
        comparison: DatasetComparison = dataset.comparison

        lines.append(
            f"| {dataset.qualified_name} "
            f"| {dataset.observed.row_count:,} "
            f"| {dataset.declared.field_count} "
            f"| {dataset.observed.field_count} "
            f"| {comparison.error_count} "
            f"| {comparison.informational_count} "
            f"| {comparison.status} |"
        )

    lines.extend(
        [
            "",
            "## Findings",
            "",
            "| Dataset | Field | Finding | Level | Affected rows |",
            "|---|---|---|---|---:|",
        ]
    )

    for dataset in payload.datasets:
        for finding in dataset.comparison.findings:
            field_name: str = (finding.field_name or "-").replace("|", r"\|").replace("\n", " ")

            lines.append(
                f"| {dataset.qualified_name} "
                f"| {field_name} "
                f"| {finding.code} "
                f"| {finding.level} "
                f"| {finding.affected_rows:,} |"
            )

    lines.extend(
        [
            "",
            "## Interpretation",
            "",
            "This report describes structural "
            "compatibility, not the complete logical or business "
            "contract compliance.",
            "",
        ]
    )

    return "\n".join(lines)
