"""Local tests of the platform entry points and their external-service boundaries."""

import json
import runpy
from contextlib import redirect_stdout
from datetime import UTC, datetime
from importlib.metadata import PackageNotFoundError
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

from mercatura.platform import catalog_smoke, smoke


def _spark_responses() -> tuple[Mock, list[Mock]]:
    context = SimpleNamespace(catalog=catalog_smoke.CATALOG, schema=catalog_smoke.SCHEMA)
    responses = [
        Mock(),
        Mock(),
        Mock(first=Mock(return_value=context)),
        Mock(),
    ]
    spark = Mock()
    spark.sql.side_effect = responses
    return spark, responses


def test_platform_smoke_prints_valid_json_with_installed_version() -> None:
    output = StringIO()

    with (
        patch.object(smoke, "version", return_value="0.1.0+ci.test") as installed_version,
        redirect_stdout(output),
    ):
        smoke.main()

    installed_version.assert_called_once_with(distribution_name="mercatura")
    report = json.loads(output.getvalue())
    assert report["application"] == "mercatura"
    assert report["version"] == "0.1.0+ci.test"
    assert report["status"] == "ok"
    assert datetime.fromisoformat(report["executed_at_utc"]).utcoffset() == UTC.utcoffset(None)


def test_platform_module_entry_point_executes() -> None:
    assert smoke.__file__ is not None
    output = StringIO()

    with (
        patch("importlib.metadata.version", return_value="0.1.0+ci.test"),
        redirect_stdout(output),
    ):
        runpy.run_path(smoke.__file__, run_name="__main__")

    assert json.loads(output.getvalue())["version"] == "0.1.0+ci.test"


def test_platform_smoke_does_not_report_success_if_package_metadata_is_missing() -> None:
    output = StringIO()
    with (
        patch.object(smoke, "version", side_effect=PackageNotFoundError("mercatura")),
        redirect_stdout(output),
        pytest.raises(PackageNotFoundError),
    ):
        smoke.main()

    assert output.getvalue() == ""


def test_spark_session_is_loaded_lazily() -> None:
    session = Mock()
    builder = Mock()
    builder.getOrCreate.return_value = session
    module = SimpleNamespace(SparkSession=SimpleNamespace(builder=builder))

    with patch.object(catalog_smoke, "import_module", return_value=module) as importer:
        assert catalog_smoke.get_spark_session() is session

    importer.assert_called_once_with(name="pyspark.sql")
    builder.getOrCreate.assert_called_once_with()


def test_spark_import_failure_propagates() -> None:
    with (
        patch.object(catalog_smoke, "import_module", side_effect=ModuleNotFoundError("pyspark")),
        pytest.raises(ModuleNotFoundError),
    ):
        catalog_smoke.get_spark_session()


@pytest.mark.parametrize("entry_count", [0, 2])
def test_catalog_smoke_reports_valid_context_and_readable_volume(
    tmp_path: Path, entry_count: int
) -> None:
    for index in range(entry_count):
        (tmp_path / f"source-{index}.jsonl").write_text("{}\n", encoding="utf-8")

    spark, responses = _spark_responses()

    with (
        patch.object(catalog_smoke, "get_spark_session", return_value=spark),
        patch.object(catalog_smoke, "VOLUME_PATH", tmp_path),
    ):
        report = catalog_smoke.build_catalog_smoke_test_report()

    assert report == {
        "status": "ok",
        "catalog": catalog_smoke.CATALOG,
        "schema": catalog_smoke.SCHEMA,
        "volume": catalog_smoke.VOLUME,
        "volume_path": str(tmp_path),
        "volume_readable": True,
        "volume_entry_count": entry_count,
    }
    queries = [" ".join(call.args[0].split()) for call in spark.sql.call_args_list]
    assert queries == [
        f"USE CATALOG {catalog_smoke.CATALOG}",
        f"USE SCHEMA {catalog_smoke.SCHEMA}",
        "SELECT current_catalog() AS catalog, current_schema() AS schema",
        f"DESCRIBE VOLUME {catalog_smoke.CATALOG}.{catalog_smoke.SCHEMA}.{catalog_smoke.VOLUME}",
    ]
    responses[2].first.assert_called_once_with()
    responses[3].collect.assert_called_once_with()


@pytest.mark.parametrize(
    ("context", "expected_error"),
    [
        (None, "did not return a Spark context"),
        (
            SimpleNamespace(catalog="wrong_catalog", schema=catalog_smoke.SCHEMA),
            "unexpected catalog or schema",
        ),
        (
            SimpleNamespace(catalog=catalog_smoke.CATALOG, schema="wrong_schema"),
            "unexpected catalog or schema",
        ),
    ],
)
def test_catalog_smoke_rejects_incorrect_execution_context(
    tmp_path: Path, context: SimpleNamespace | None, expected_error: str
) -> None:
    spark, responses = _spark_responses()
    responses[2].first.return_value = context

    with (
        patch.object(catalog_smoke, "get_spark_session", return_value=spark),
        patch.object(catalog_smoke, "VOLUME_PATH", tmp_path),
        pytest.raises(RuntimeError, match=expected_error),
    ):
        catalog_smoke.build_catalog_smoke_test_report()

    assert spark.sql.call_count == 3
    responses[3].collect.assert_not_called()


@pytest.mark.parametrize("failed_query", [0, 1, 2, 3])
def test_catalog_smoke_propagates_sql_errors(tmp_path: Path, failed_query: int) -> None:
    spark, responses = _spark_responses()
    responses_with_failure: list[Mock | Exception] = list(responses)
    responses_with_failure[failed_query] = RuntimeError("simulated SQL failure")
    spark.sql.side_effect = responses_with_failure

    with (
        patch.object(catalog_smoke, "get_spark_session", return_value=spark),
        patch.object(catalog_smoke, "VOLUME_PATH", tmp_path),
        pytest.raises(RuntimeError, match="simulated SQL failure"),
    ):
        catalog_smoke.build_catalog_smoke_test_report()

    assert spark.sql.call_count == failed_query + 1


def test_catalog_smoke_propagates_spark_context_read_failure(tmp_path: Path) -> None:
    spark, responses = _spark_responses()
    responses[2].first.side_effect = RuntimeError("context read failed")

    with (
        patch.object(catalog_smoke, "get_spark_session", return_value=spark),
        patch.object(catalog_smoke, "VOLUME_PATH", tmp_path),
        pytest.raises(RuntimeError, match="context read failed"),
    ):
        catalog_smoke.build_catalog_smoke_test_report()

    responses[3].collect.assert_not_called()


def test_catalog_smoke_propagates_volume_metadata_failure(tmp_path: Path) -> None:
    spark, responses = _spark_responses()
    responses[3].collect.side_effect = RuntimeError("volume metadata failed")

    with (
        patch.object(catalog_smoke, "get_spark_session", return_value=spark),
        patch.object(catalog_smoke, "VOLUME_PATH", tmp_path),
        pytest.raises(RuntimeError, match="volume metadata failed"),
    ):
        catalog_smoke.build_catalog_smoke_test_report()


def test_catalog_smoke_rejects_missing_volume_directory(tmp_path: Path) -> None:
    spark, _ = _spark_responses()

    with (
        patch.object(catalog_smoke, "get_spark_session", return_value=spark),
        patch.object(catalog_smoke, "VOLUME_PATH", tmp_path / "missing"),
        pytest.raises(FileNotFoundError),
    ):
        catalog_smoke.build_catalog_smoke_test_report()


def test_catalog_smoke_does_not_report_success_on_volume_permission_error() -> None:
    spark, _ = _spark_responses()
    inaccessible_path = Mock(spec=Path)
    inaccessible_path.iterdir.side_effect = PermissionError("volume permission denied")
    output = StringIO()

    with (
        patch.object(catalog_smoke, "get_spark_session", return_value=spark),
        patch.object(catalog_smoke, "VOLUME_PATH", inaccessible_path),
        redirect_stdout(output),
        pytest.raises(PermissionError, match="volume permission denied"),
    ):
        catalog_smoke.main()

    assert output.getvalue() == ""


def test_catalog_smoke_main_prints_json_report(tmp_path: Path) -> None:
    spark, _ = _spark_responses()
    output = StringIO()

    with (
        patch.object(catalog_smoke, "get_spark_session", return_value=spark),
        patch.object(catalog_smoke, "VOLUME_PATH", tmp_path),
        redirect_stdout(output),
    ):
        catalog_smoke.main()

    report = json.loads(output.getvalue())
    assert report["status"] == "ok"
    assert report["volume_entry_count"] == 0
    assert report["catalog"] == catalog_smoke.CATALOG
