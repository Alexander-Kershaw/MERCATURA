import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Literal, LiteralString

from pydantic import ValidationError

from mercatura.discovery.catalogue import (
    build_discovery_catalogue,
    verify_catalogue_inputs,
)
from mercatura.discovery.catalogue_schema import (
    CatalogueDataset,
    CataloguePayload,
    DiscoveryCatalogue,
)
from mercatura.discovery.catalogue_store import (
    load_catalogue,
    publish_catalogue,
    render_catalogue_report,
)
from mercatura.discovery.comparison import expected_json_types
from mercatura.discovery.comparison_schema import DatasetComparison
from mercatura.discovery.declared import discover_declared_schemas
from mercatura.discovery.model import SourceRegistry
from mercatura.discovery.observed_schema import ObservedField
from mercatura.discovery.registry import load_source_registry
from mercatura.discovery.schema import DeclaredField, DeclaredSchema

DEFAULT_REGISTRY = Path("configs/discovery/source_registry.json")

DEFAULT_SOURCE_ROOT = Path("src/mercatura/source")

DEFAULT_OUTPUT_ROOT = Path("artifacts/discovery")

EXIT_SUCCESS = 0
EXIT_FAILURE = 1
EXIT_INCOMPATIBLE = 3


def _add_output_format(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--format",
        dest="output_format",
        choices=("text", "json"),
        default="text",
        help="Output representation.",
    )


def _add_catalogue_argument(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--catalogue",
        type=Path,
        required=True,
        help="Path to a published catalogue.json.",
    )


def _add_source_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--estate",
        type=Path,
        required=True,
        help="Source estate directory containing manifest.json.",
    )

    parser.add_argument(
        "--registry",
        type=Path,
        default=DEFAULT_REGISTRY,
        help="Source registry JSON path.",
    )

    parser.add_argument(
        "--source-root",
        type=Path,
        default=DEFAULT_SOURCE_ROOT,
        help="Trusted Mercatura source package directory.",
    )


def create_parser() -> argparse.ArgumentParser:

    parser = argparse.ArgumentParser(
        prog="mercatura-discovery",
        description=("Discover, reconcile and inspect Mercatura operational source metadata."),
    )

    commands: argparse._SubParsersAction = parser.add_subparsers(
        dest="command",
        required=True,
    )

    build_parser = commands.add_parser(
        name="build",
        help="Build and publish a discovery catalogue.",
    )

    _add_source_arguments(parser=build_parser)
    _add_output_format(parser=build_parser)

    build_parser.add_argument(
        "--output-root",
        type=Path,
        default=DEFAULT_OUTPUT_ROOT,
        help="Discovery catalogue output directory.",
    )

    inspect_parser = commands.add_parser(
        name="inspect",
        help="Inspect persisted discovery metadata.",
    )

    _add_catalogue_argument(parser=inspect_parser)
    _add_output_format(parser=inspect_parser)

    inspect_parser.add_argument(
        "--dataset",
        help="Qualified dataset identity, such as oms.orders.",
    )

    verify_parser = commands.add_parser(
        name="verify",
        help="Verify delivery inputs and declared schemas.",
    )

    _add_catalogue_argument(parser=verify_parser)
    _add_source_arguments(parser=verify_parser)
    _add_output_format(parser=verify_parser)

    report_parser = commands.add_parser(
        name="report",
        help="Render a catalogue as Markdown.",
    )

    _add_catalogue_argument(parser=report_parser)

    return parser


def _emit(payload: dict[str, object], *, output_format: str, text: str) -> None:

    if output_format == "json":
        print(
            json.dumps(
                obj=payload,
                ensure_ascii=False,
                allow_nan=False,
                indent=2,
            )
        )
        return

    print(text)


def _catalogue_summary(catalogue: DiscoveryCatalogue, path: Path) -> dict[str, object]:

    payload: CataloguePayload = catalogue.payload

    return {
        "catalogue_id": catalogue.catalogue_id,
        "catalogue_path": str(object=path),
        "simulation_id": payload.simulation_id,
        "created_at": catalogue.created_at.isoformat(),
        "schema_version": payload.schema_version,
        "policy_version": payload.policy_version,
        "dataset_count": payload.dataset_count,
        "row_count": payload.row_count,
        "declared_field_count": payload.declared_field_count,
        "observed_field_count": payload.observed_field_count,
        "compatible_count": payload.compatible_count,
        "incompatible_count": payload.incompatible_count,
        "inconclusive_count": payload.inconclusive_count,
    }


def _summary_text(catalogue: DiscoveryCatalogue, path: Path) -> str:

    payload: CataloguePayload = catalogue.payload

    return "\n".join(
        [
            "=" * 100,
            "MERCATURA DISCOVERY CATALOGUE",
            "=" * 100,
            f"Catalogue: {catalogue.catalogue_id}",
            f"Simulation: {payload.simulation_id}",
            f"Path: {path}",
            f"Created: {catalogue.created_at.isoformat()}",
            "=" * 100,
            "",
            f"Datasets: {payload.dataset_count}",
            f"Records: {payload.row_count:,}",
            f"Declared fields: {payload.declared_field_count}",
            f"Observed fields: {payload.observed_field_count}",
            "=" * 100,
            "",
            f"Compatible: {payload.compatible_count}",
            f"Incompatible: {payload.incompatible_count}",
            f"Inconclusive: {payload.inconclusive_count}",
            "=" * 100,
        ]
    )


def _dataset_text(dataset: CatalogueDataset) -> str:

    comparison: DatasetComparison = dataset.comparison

    lines: list[str] = [
        "=" * 100,
        f"DATASET: {dataset.qualified_name}",
        "=" * 100,
        f"Grain: {dataset.definition.grain}",
        f"Model: {dataset.declared.model_name}",
        f"Module: {dataset.declared.model_module}",
        f"Records: {dataset.observed.row_count:,}",
        f"File: {dataset.observed.file_name}",
        f"SHA-256: {dataset.observed.file_sha256}",
        f"Status: {comparison.status}",
        "=" * 100,
        "",
        (f"{'FIELD':<28}{'EXPECTED':<22}{'OBSERVED':<22}{'NULLS':>12}{'MISSING':>12}"),
        "=" * 100,
    ]

    declared_fields: dict[str, DeclaredField] = {
        field.name: field for field in dataset.declared.fields
    }

    observed_fields: dict[str, ObservedField] = {
        field.name: field for field in dataset.observed.fields
    }

    field_names: list[str] = sorted(set(declared_fields) | set(observed_fields))

    for name in field_names:
        declared: DeclaredField | None = declared_fields.get(name)
        observed: ObservedField | None = observed_fields.get(name)

        expected: LiteralString | Literal["-"] = (
            ", ".join(expected_json_types(descriptor=declared.data_type))
            if declared is not None
            else "-"
        )

        actual: LiteralString | Literal["-"] = (
            ", ".join(observed.observed_types) if observed is not None else "-"
        )

        nulls: str = f"{observed.null_count:,}" if observed is not None else "-"

        missing: int = (
            observed.missing_count if observed is not None else dataset.observed.row_count
        )

        lines.append(f"{name:<28}{expected:<22}{actual:<22}{nulls:>12}{missing:>12,}")

    lines.extend(
        [
            "",
            "=" * 100,
            "FINDINGS",
            "-" * 100,
        ]
    )

    if not comparison.findings:
        lines.append("No structural findings.")

    for finding in comparison.findings:
        lines.append(
            f"{finding.level}: {finding.code} | "
            f"{finding.field_name or '-'} | "
            f"Affected rows: {finding.affected_rows:,}"
        )

    return "\n".join(lines)


def _build_command(args: argparse.Namespace) -> int:
    catalogue: DiscoveryCatalogue = build_discovery_catalogue(
        registry_path=args.registry,
        source_root=args.source_root,
        estate_directory=args.estate,
    )

    path: Path = publish_catalogue(
        catalogue,
        output_root=args.output_root,
    )

    published: DiscoveryCatalogue = load_catalogue(path)

    _emit(
        payload=_catalogue_summary(published, path),
        output_format=args.output_format,
        text=_summary_text(published, path),
    )

    if published.payload.incompatible_count > 0:
        return EXIT_INCOMPATIBLE

    return EXIT_SUCCESS


def _inspect_command(args: argparse.Namespace) -> int:
    catalogue: DiscoveryCatalogue = load_catalogue(path=args.catalogue)

    if args.dataset is None:
        _emit(
            payload=_catalogue_summary(
                catalogue,
                path=args.catalogue,
            ),
            output_format=args.output_format,
            text=_summary_text(
                catalogue,
                path=args.catalogue,
            ),
        )

        return EXIT_SUCCESS

    dataset: CatalogueDataset = catalogue.payload.get_dataset(qualified_name=args.dataset)

    _emit(
        payload={
            "catalogue_id": catalogue.catalogue_id,
            "dataset": dataset.model_dump(mode="json"),
            "status": dataset.comparison.status,
            "error_count": dataset.comparison.error_count,
            "informational_count": (dataset.comparison.informational_count),
        },
        output_format=args.output_format,
        text=_dataset_text(dataset),
    )

    return EXIT_SUCCESS


def _verify_command(args: argparse.Namespace) -> int:
    catalogue: DiscoveryCatalogue = load_catalogue(path=args.catalogue)

    verify_catalogue_inputs(
        catalogue,
        registry_path=args.registry,
        estate_directory=args.estate,
    )

    registry: SourceRegistry = load_source_registry(path=args.registry)

    current_schemas: tuple[DeclaredSchema, ...] = discover_declared_schemas(
        registry,
        source_root=args.source_root,
    )

    current: dict[str, DeclaredSchema] = {
        schema.qualified_name: schema for schema in current_schemas
    }

    persisted: dict[str, DeclaredSchema] = {
        dataset.qualified_name: dataset.declared for dataset in catalogue.payload.datasets
    }

    if current != persisted:
        changed: list[str] = sorted(
            name
            for name in set(current) | set(persisted)
            if current.get(name) != persisted.get(name)
        )

        raise ValueError("current declared schemas do not match catalogue: " + ", ".join(changed))

    checks: dict[str, str] = {
        "catalogue_integrity": "PASS",
        "registry_fingerprint": "PASS",
        "manifest_fingerprint": "PASS",
        "delivery_file_coverage": "PASS",
        "source_file_sizes": "PASS",
        "source_file_fingerprints": "PASS",
        "current_declared_schemas": "PASS",
    }

    lines: list[str] = [
        "=" * 100,
        "MERCATURA CATALOGUE VERIFICATION",
        "=" * 100,
        f"Catalogue: {catalogue.catalogue_id}",
        "=" * 100,
        "",
    ]

    lines.extend(f"{name}: {status}" for name, status in checks.items())

    _emit(
        payload={
            "catalogue_id": catalogue.catalogue_id,
            "verification": "PASS",
            "checks": checks,
        },
        output_format=args.output_format,
        text="\n".join(lines),
    )

    return EXIT_SUCCESS


def _report_command(args: argparse.Namespace) -> int:
    catalogue: DiscoveryCatalogue = load_catalogue(path=args.catalogue)

    report: str = render_catalogue_report(catalogue)

    print(report, end="" if report.endswith("\n") else "\n")

    return EXIT_SUCCESS


def _emit_error(exc: Exception, *, output_format: str) -> None:

    if isinstance(exc, ValidationError):
        message: str = f"Metadata validation failed ({exc.error_count()} errors)."

        details = [
            {
                "location": [str(object=component) for component in error["loc"]],
                "type": error["type"],
            }
            for error in exc.errors(
                include_input=False,
                include_context=False,
                include_url=False,
            )
        ]

    else:
        message = str(object=exc)
        details = []

    if output_format == "json":
        print(
            json.dumps(
                obj={
                    "error_type": type(exc).__name__,
                    "message": message,
                    "details": details,
                },
                ensure_ascii=False,
            ),
            file=sys.stderr,
        )

    else:
        print(
            f"ERROR [{type(exc).__name__}]: {message}",
            file=sys.stderr,
        )

        for detail in details:
            print(
                f"  {detail['location']}: {detail['type']}",
                file=sys.stderr,
            )


def main(argv: Sequence[str] | None = None) -> int:

    parser: argparse.ArgumentParser = create_parser()
    args: argparse.Namespace = parser.parse_args(args=argv)

    output_format: str = getattr(
        args,
        "output_format",
        "text",
    )

    try:
        if args.command == "build":
            return _build_command(args)

        if args.command == "inspect":
            return _inspect_command(args)

        if args.command == "verify":
            return _verify_command(args)

        if args.command == "report":
            return _report_command(args)

        raise ValueError(f"unsupported command: {args.command}")

    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        ImportError,
        SyntaxError,
    ) as exc:
        _emit_error(exc, output_format=output_format)

        return EXIT_FAILURE
