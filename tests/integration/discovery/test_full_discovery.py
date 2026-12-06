import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from mercatura.discovery.catalogue_schema import (
    CatalogueDataset,
    CataloguePayload,
    DiscoveryCatalogue,
)
from mercatura.discovery.catalogue_store import (
    load_catalogue,
    render_catalogue_report,
)
from mercatura.discovery.model import RegistryIdentifier
from mercatura.discovery.observed_schema import ObservedField
from mercatura.discovery.schema import DeclaredField

PROJECT_ROOT: Path = Path(__file__).resolve().parents[3]

SIMULATION_ID = "sim_v1_92d882c0b48f27782fa1"

EXPECTED_CATALOGUE_ID = "5c9d4692e7bd6fc1fca35f16ffdfde0ce56ceb1133f36fccfa4d89063a123963"

REGISTRY_PATH: Path = PROJECT_ROOT / "configs/discovery/source_registry.json"

SOURCE_ROOT: Path = PROJECT_ROOT / "src/mercatura/source"

ESTATE_DIRECTORY: Path = PROJECT_ROOT / "artifacts/source-estate" / SIMULATION_ID

EXPECTED_INFORMATIONAL_FINDINGS: set[tuple[str, str, str, int]] = {
    (
        "fulfilment.inventory_reservations",
        "released_date",
        "NO_NON_NULL_EVIDENCE",
        191850,
    ),
    (
        "store.stores",
        "closed_at",
        "NO_NON_NULL_EVIDENCE",
        66,
    ),
    (
        "wms.warehouses",
        "closed_at",
        "NO_NON_NULL_EVIDENCE",
        31,
    ),
}

EXPECTED_VERIFICATION_CHECKS: set[str] = {
    "catalogue_integrity",
    "registry_fingerprint",
    "manifest_fingerprint",
    "delivery_file_coverage",
    "source_file_sizes",
    "source_file_fingerprints",
    "current_declared_schemas",
}


pytestmark: pytest.MarkDecorator = pytest.mark.skipif(
    condition=os.environ.get(key="MERCATURA_RUN_FULL_DISCOVERY") != "1",
    reason="Full-estate discovery is opt-in.",
)


def _run_cli(*arguments: str) -> subprocess.CompletedProcess[str]:

    return subprocess.run(
        args=[
            sys.executable,
            "-m",
            "mercatura.discovery",
            *arguments,
        ],
        cwd=PROJECT_ROOT,
        capture_output=True,
        encoding="utf-8",
        check=False,
    )


def test_canonical_discovery_workflow(tmp_path: Path) -> None:

    assert ESTATE_DIRECTORY.is_dir(), f"Canonical source estate unavailable: {ESTATE_DIRECTORY}"

    assert REGISTRY_PATH.is_file()
    assert SOURCE_ROOT.is_dir()

    output_root: Path = tmp_path / "discovery"

    build: subprocess.CompletedProcess[str] = _run_cli(
        "build",
        "--estate",
        str(object=ESTATE_DIRECTORY),
        "--registry",
        str(object=REGISTRY_PATH),
        "--source-root",
        str(object=SOURCE_ROOT),
        "--output-root",
        str(object=output_root),
        "--format",
        "json",
    )

    assert build.returncode == 0, build.stderr

    summary = json.loads(build.stdout)

    assert summary["simulation_id"] == SIMULATION_ID

    assert summary["catalogue_id"] == EXPECTED_CATALOGUE_ID

    assert summary["dataset_count"] == 30
    assert summary["row_count"] == 2_967_839

    assert summary["declared_field_count"] == 369
    assert summary["observed_field_count"] == 369

    assert summary["compatible_count"] == 27
    assert summary["incompatible_count"] == 0
    assert summary["inconclusive_count"] == 3

    catalogue_path = Path(summary["catalogue_path"])

    expected_path: Path = output_root / SIMULATION_ID / EXPECTED_CATALOGUE_ID / "catalogue.json"

    assert catalogue_path == expected_path
    assert catalogue_path.is_file()

    catalogue: DiscoveryCatalogue = load_catalogue(path=catalogue_path)

    payload: CataloguePayload = catalogue.payload

    assert catalogue.catalogue_id == EXPECTED_CATALOGUE_ID

    assert payload.schema_version == 1

    assert payload.policy_version == "mercatura-jsonl-v1"

    assert payload.dataset_count == 30
    assert payload.row_count == 2_967_839

    source_systems: set[RegistryIdentifier] = {
        dataset.definition.source_system for dataset in payload.datasets
    }

    assert len(source_systems) == 14

    for dataset in payload.datasets:
        assert dataset.definition.visibility == "source"

        assert dataset.manifest_row_count == dataset.observed.row_count

        assert dataset.declared.field_count == dataset.observed.field_count

        declared_names: set[str] = {field.name for field in dataset.declared.fields}

        observed_names: set[str] = {field.name for field in dataset.observed.fields}

        assert declared_names == observed_names

        assert dataset.comparison.error_count == 0

        assert dataset.observed.file_sha256 is not None

        assert dataset.observed.file_size_bytes is not None

        assert dataset.observed.heterogeneous_field_count == 0

        assert dataset.observed.missing_field_count == 0

    informational_findings: list[tuple[str, str | None, str, int]] = [
        (
            dataset.qualified_name,
            finding.field_name,
            finding.code,
            finding.affected_rows,
        )
        for dataset in payload.datasets
        for finding in dataset.comparison.findings
        if finding.level == "INFO"
    ]

    assert len(informational_findings) == 3

    assert set(informational_findings) == EXPECTED_INFORMATIONAL_FINDINGS

    inspect: subprocess.CompletedProcess[str] = _run_cli(
        "inspect",
        "--catalogue",
        str(catalogue_path),
        "--dataset",
        "payments.payment_attempts",
        "--format",
        "json",
    )

    assert inspect.returncode == 0, inspect.stderr

    inspection = json.loads(inspect.stdout)

    assert inspection["status"] == "COMPATIBLE"
    assert inspection["error_count"] == 0

    payment: CatalogueDataset = payload.get_dataset(qualified_name="payments.payment_attempts")

    assert payment.observed.row_count == 240_837

    declared_amount: DeclaredField = payment.declared.get_field(name="amount")

    observed_amount: ObservedField = payment.observed.get_field(name="amount")

    assert declared_amount.data_type.kind == "decimal"
    assert declared_amount.nullable is False

    assert observed_amount.observed_types == ("string",)

    assert observed_amount.present_count == 240_837
    assert observed_amount.null_count == 0
    assert observed_amount.missing_count == 0

    verify: subprocess.CompletedProcess[str] = _run_cli(
        "verify",
        "--catalogue",
        str(object=catalogue_path),
        "--estate",
        str(object=ESTATE_DIRECTORY),
        "--registry",
        str(object=REGISTRY_PATH),
        "--source-root",
        str(object=SOURCE_ROOT),
        "--format",
        "json",
    )

    assert verify.returncode == 0, verify.stderr

    verification = json.loads(verify.stdout)

    assert verification["verification"] == "PASS"

    checks = verification["checks"]

    assert set(checks) == EXPECTED_VERIFICATION_CHECKS

    assert all(status == "PASS" for status in checks.values())

    report: subprocess.CompletedProcess[str] = _run_cli(
        "report",
        "--catalogue",
        str(object=catalogue_path),
    )

    assert report.returncode == 0, report.stderr

    assert "# Mercatura Source Discovery Report" in report.stdout

    assert EXPECTED_CATALOGUE_ID in report.stdout

    assert "payments.payment_attempts" in report.stdout

    assert "NO_NON_NULL_EVIDENCE" in report.stdout

    assert report.stdout.rstrip() == render_catalogue_report(catalogue).rstrip()
