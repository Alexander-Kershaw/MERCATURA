from pathlib import Path

import pytest

from mercatura.discovery.resolver import (
    find_model_modules,
)


def _write_source(
    root: Path,
    relative_path: str,
    content: str,
) -> None:
    path: Path = root / relative_path

    path.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    path.write_text(
        data=content,
        encoding="utf-8",
    )


def test_find_model_module(
    tmp_path: Path,
) -> None:
    _write_source(
        root=tmp_path,
        relative_path="systems/oms/model.py",
        content="class Order:\n    pass\n",
    )

    result: dict[str, str] = find_model_modules(
        source_root=tmp_path,
        model_names=["Order"],
    )

    assert result == {"Order": "mercatura.source.systems.oms.model"}


def test_find_multiple_models_in_one_module(
    tmp_path: Path,
) -> None:
    _write_source(
        root=tmp_path,
        relative_path="systems/oms/model.py",
        content=("class Order:\n    pass\n\nclass OrderItem:\n    pass\n"),
    )

    result: dict[str, str] = find_model_modules(
        source_root=tmp_path,
        model_names=["Order", "OrderItem"],
    )

    assert result == {
        "Order": "mercatura.source.systems.oms.model",
        "OrderItem": "mercatura.source.systems.oms.model",
    }


def test_init_module_name(
    tmp_path: Path,
) -> None:
    _write_source(
        root=tmp_path,
        relative_path="systems/oms/__init__.py",
        content="class Order:\n    pass\n",
    )

    result: dict[str, str] = find_model_modules(
        source_root=tmp_path,
        model_names=["Order"],
    )

    assert result == {"Order": "mercatura.source.systems.oms"}


def test_missing_model_is_rejected(
    tmp_path: Path,
) -> None:
    with pytest.raises(
        expected_exception=ValueError,
        match="missing source models: Order",
    ):
        find_model_modules(
            source_root=tmp_path,
            model_names=["Order"],
        )


def test_ambiguous_model_is_rejected(
    tmp_path: Path,
) -> None:
    _write_source(
        root=tmp_path,
        relative_path="systems/crm/model.py",
        content="class Customer:\n    pass\n",
    )

    _write_source(
        root=tmp_path,
        relative_path="systems/legacy_crm/model.py",
        content="class Customer:\n    pass\n",
    )

    with pytest.raises(
        expected_exception=ValueError,
        match="ambiguous source model Customer",
    ):
        find_model_modules(
            source_root=tmp_path,
            model_names=["Customer"],
        )


def test_static_discovery_does_not_execute_source(
    tmp_path: Path,
) -> None:
    _write_source(
        root=tmp_path,
        relative_path="model.py",
        content=("raise RuntimeError('must not execute')\n\nclass Order:\n    pass\n"),
    )

    result: dict[str, str] = find_model_modules(
        source_root=tmp_path,
        model_names=["Order"],
    )

    assert result == {"Order": "mercatura.source.model"}


def test_nested_class_is_not_discovered(
    tmp_path: Path,
) -> None:
    _write_source(
        root=tmp_path,
        relative_path="model.py",
        content=("class Container:\n    class Order:\n        pass\n"),
    )

    with pytest.raises(
        expected_exception=ValueError,
        match="missing source models",
    ):
        find_model_modules(
            source_root=tmp_path,
            model_names=["Order"],
        )


def test_missing_source_root(
    tmp_path: Path,
) -> None:
    with pytest.raises(
        expected_exception=FileNotFoundError,
        match="source package directory not found",
    ):
        find_model_modules(
            source_root=tmp_path / "missing",
            model_names=["Order"],
        )
