import json
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

import pytest

from mercatura.discovery import catalogue as catalogue_module
from mercatura.discovery import cli
from mercatura.discovery.declared import inspect_declared_schema
from mercatura.discovery.model import SourceRegistry
from mercatura.discovery.schema import DeclaredSchema


@dataclass(frozen=True)
class ExampleOrder:
    order_id: str
    amount: Decimal


@pytest.fixture
def cli_inputs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[Path, Path, Path, Path]:
    registry_path = tmp_path / "registry.json"
    source_root = tmp_path / "source"
    estate = tmp_path / "sim_cli_test"
    output_root = tmp_path / "discovery"

    source_root.mkdir()

    data_directory = estate / "data"
    data_directory.mkdir(parents=True)

    registry_path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "datasets": [
                    {
                        "dataset_name": "orders",
                        "source_system": "oms",
                        "model_name": "ExampleOrder",
                        "grain": "One order",
                        "visibility": "source",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    (estate / "manifest.json").write_text(
        json.dumps(
            {
                "simulation_id": "sim_cli_test",
                "generator_version": "0.1.0",
                "reconciliation_passed": True,
                "source_datasets": [
                    {
                        "dataset_name": "orders",
                        "row_count": 1,
                        "file_name": "orders.jsonl",
                    }
                ],
                "internal_datasets": [],
            }
        ),
        encoding="utf-8",
    )

    (data_directory / "orders.jsonl").write_text(
        '{"order_id":"A","amount":"19.99"}\n',
        encoding="utf-8",
    )

    def fake_declared_discovery(
        registry: SourceRegistry,
        source_root: Path,
    ) -> tuple[DeclaredSchema, ...]:
        return (
            inspect_declared_schema(
                registry.get_dataset("orders"),
                ExampleOrder,
            ),
        )

    monkeypatch.setattr(
        catalogue_module,
        "discover_declared_schemas",
        fake_declared_discovery,
    )

    monkeypatch.setattr(
        cli,
        "discover_declared_schemas",
        fake_declared_discovery,
    )

    return (
        registry_path,
        source_root,
        estate,
        output_root,
    )


def _build_args(
    inputs: tuple[Path, Path, Path, Path],
) -> list[str]:
    registry, source_root, estate, output_root = inputs

    return [
        "build",
        "--registry",
        str(registry),
        "--source-root",
        str(source_root),
        "--estate",
        str(estate),
        "--output-root",
        str(output_root),
        "--format",
        "json",
    ]


def _publish(
    inputs: tuple[Path, Path, Path, Path],
    capsys: pytest.CaptureFixture[str],
) -> Path:
    assert cli.main(_build_args(inputs)) == 0

    captured = capsys.readouterr()

    assert captured.err == ""

    document = json.loads(captured.out)

    return Path(document["catalogue_path"])


def _verify_args(
    inputs: tuple[Path, Path, Path, Path],
    catalogue_path: Path,
) -> list[str]:
    registry, source_root, estate, _ = inputs

    return [
        "verify",
        "--catalogue",
        str(catalogue_path),
        "--registry",
        str(registry),
        "--source-root",
        str(source_root),
        "--estate",
        str(estate),
        "--format",
        "json",
    ]


def test_help(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit) as exc:
        cli.main(["--help"])

    assert exc.value.code == 0

    captured = capsys.readouterr()

    assert "build" in captured.out
    assert "inspect" in captured.out
    assert "verify" in captured.out
    assert "report" in captured.out


def test_missing_required_arguments(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit) as exc:
        cli.main(["build"])

    assert exc.value.code == 2

    captured = capsys.readouterr()

    assert captured.out == ""
    assert "--estate" in captured.err


def test_build_json_output(
    cli_inputs: tuple[Path, Path, Path, Path],
    capsys: pytest.CaptureFixture[str],
) -> None:
    result = cli.main(_build_args(cli_inputs))

    captured = capsys.readouterr()
    document = json.loads(captured.out)

    assert result == 0
    assert captured.err == ""
    assert document["dataset_count"] == 1
    assert document["row_count"] == 1
    assert document["compatible_count"] == 1

    assert Path(document["catalogue_path"]).is_file()


def test_build_incompatible_catalogue(
    cli_inputs: tuple[Path, Path, Path, Path],
    capsys: pytest.CaptureFixture[str],
) -> None:
    source = cli_inputs[2] / "data" / "orders.jsonl"

    source.write_text(
        '{"order_id":"A","amount":19.99}\n',
        encoding="utf-8",
    )

    result = cli.main(_build_args(cli_inputs))

    captured = capsys.readouterr()
    document = json.loads(captured.out)

    assert result == 3
    assert document["incompatible_count"] == 1

    assert Path(document["catalogue_path"]).is_file()


def test_inspect_catalogue(
    cli_inputs: tuple[Path, Path, Path, Path],
    capsys: pytest.CaptureFixture[str],
) -> None:
    path = _publish(cli_inputs, capsys)

    result = cli.main(
        [
            "inspect",
            "--catalogue",
            str(path),
            "--format",
            "json",
        ]
    )

    captured = capsys.readouterr()
    document = json.loads(captured.out)

    assert result == 0
    assert captured.err == ""
    assert document["dataset_count"] == 1


def test_inspect_selected_dataset(
    cli_inputs: tuple[Path, Path, Path, Path],
    capsys: pytest.CaptureFixture[str],
) -> None:
    path = _publish(cli_inputs, capsys)

    result = cli.main(
        [
            "inspect",
            "--catalogue",
            str(path),
            "--dataset",
            "oms.orders",
            "--format",
            "json",
        ]
    )

    captured = capsys.readouterr()
    document = json.loads(captured.out)

    assert result == 0
    assert document["status"] == "COMPATIBLE"

    assert document["dataset"]["definition"]["dataset_name"] == "orders"


def test_inspect_without_source_files(
    cli_inputs: tuple[Path, Path, Path, Path],
    capsys: pytest.CaptureFixture[str],
) -> None:
    path = _publish(cli_inputs, capsys)

    (cli_inputs[2] / "data" / "orders.jsonl").unlink()

    result = cli.main(
        [
            "inspect",
            "--catalogue",
            str(path),
            "--dataset",
            "oms.orders",
        ]
    )

    captured = capsys.readouterr()

    assert result == 0
    assert "oms.orders" in captured.out
    assert "COMPATIBLE" in captured.out


def test_unknown_dataset(
    cli_inputs: tuple[Path, Path, Path, Path],
    capsys: pytest.CaptureFixture[str],
) -> None:
    path = _publish(cli_inputs, capsys)

    result = cli.main(
        [
            "inspect",
            "--catalogue",
            str(path),
            "--dataset",
            "oms.unknown",
            "--format",
            "json",
        ]
    )

    captured = capsys.readouterr()

    assert result == 1
    assert captured.out == ""

    error = json.loads(captured.err)

    assert error["error_type"] == "KeyError"


def test_verify_catalogue(
    cli_inputs: tuple[Path, Path, Path, Path],
    capsys: pytest.CaptureFixture[str],
) -> None:
    path = _publish(cli_inputs, capsys)

    result = cli.main(_verify_args(cli_inputs, path))

    captured = capsys.readouterr()

    assert result == 0, captured.err
    assert captured.err == ""

    document = json.loads(captured.out)

    assert document["verification"] == "PASS"

    assert document["checks"]["current_declared_schemas"] == "PASS"


def test_verify_modified_delivery(
    cli_inputs: tuple[Path, Path, Path, Path],
    capsys: pytest.CaptureFixture[str],
) -> None:
    path = _publish(cli_inputs, capsys)

    source = cli_inputs[2] / "data" / "orders.jsonl"

    source.write_text(
        '{"order_id":"A","amount":"29.99"}\n',
        encoding="utf-8",
    )

    result = cli.main(_verify_args(cli_inputs, path))

    captured = capsys.readouterr()

    assert result == 1
    assert captured.out == ""

    error = json.loads(captured.err)

    assert "fingerprint mismatch" in error["message"]


def test_verify_changed_declarations(
    cli_inputs: tuple[Path, Path, Path, Path],
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = _publish(cli_inputs, capsys)

    def changed_discovery(
        registry: SourceRegistry,
        source_root: Path,
    ) -> tuple[DeclaredSchema, ...]:
        original: DeclaredSchema = inspect_declared_schema(
            definition=registry.get_dataset(dataset_name="orders"),
            model=ExampleOrder,
        )

        changed: DeclaredSchema = original.model_copy(
            update={"fields": tuple(field for field in original.fields if field.name != "amount")}
        )

        return (changed,)

    monkeypatch.setattr(
        cli,
        "discover_declared_schemas",
        changed_discovery,
    )

    result = cli.main(_verify_args(cli_inputs, path))

    captured = capsys.readouterr()

    assert result == 1
    assert captured.out == ""

    error = json.loads(captured.err)

    assert "current declared schemas do not match" in error["message"]


def test_report_markdown(
    cli_inputs: tuple[Path, Path, Path, Path],
    capsys: pytest.CaptureFixture[str],
) -> None:
    path = _publish(cli_inputs, capsys)

    result = cli.main(
        [
            "report",
            "--catalogue",
            str(path),
        ]
    )

    captured = capsys.readouterr()

    assert result == 0
    assert captured.err == ""

    assert "# Mercatura Source Discovery Report" in captured.out

    assert "oms.orders" in captured.out
