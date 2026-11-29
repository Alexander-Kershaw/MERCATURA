import ast
from collections.abc import Iterable
from dataclasses import is_dataclass
from importlib import import_module
from pathlib import Path
from typing import Any

"""
===================================================================================================

SOURCE DISCOVERY RESOLVER

===================================================================================================

In order to do source discovery, the actual source system modules need to be found.

How this script works:

- The resolver encounters a source system file path e.g src/mercature/source/systems/oms/model.py

- The resolver derives the relative paths e.g systems/oms/model.py

- Then the file extention is removed e.g systems/oms/model

- Then the module name is contructed e.g mercatura.source.systems.oms.model

If its AST contains a class definition such as class Order, the rsolver produces a mapping 
such as:

        {
            "Order": "mercatura.source.systems.oms.model"
        }

After checking that every class has one declaration, the corresponding modules are 
dynamically imported.

--------------------------------------------------------------------------------------------------

NOTES:

Ambiguous declarations are rejected. For instance if a future source estate contains: 

          systems/crm/model.py
              Customer

          systems/legacy_crm/model.py
              Customer

Since the current source registry only specifies Customer, choosing either class in this case
would be unsafe. So, the discovery engine fails loudly with ambiguous class declarations.
===================================================================================================
"""

SOURCE_PACKAGE = "mercatura.source"


def _module_name(path: Path, source_root: Path) -> str:

    relative_path: Path = path.relative_to(source_root)

    parts: tuple[str, ...] = relative_path.with_suffix(suffix="").parts

    if parts[-1] == "__init__":
        parts = parts[:-1]

    return ".".join((SOURCE_PACKAGE, *parts))


def find_model_modules(source_root: Path, model_names: Iterable[str]) -> dict[str, str]:

    if not source_root.is_dir():
        raise FileNotFoundError(f"source package directory not found: {source_root}")

    requested_names: set[str] = set(model_names)

    candidates: dict[str, list[str]] = {name: [] for name in requested_names}

    for path in sorted(source_root.rglob(pattern="*.py")):
        source: str = path.read_text(
            encoding="utf-8",
        )

        tree: ast.Module = ast.parse(
            source,
            filename=str(object=path),
        )

        module_name: str = _module_name(
            path,
            source_root,
        )

        for node in tree.body:
            if not isinstance(node, ast.ClassDef):
                continue

            if node.name in requested_names:
                candidates[node.name].append(module_name)

    missing: list[str] = sorted(name for name, modules in candidates.items() if not modules)

    ambiguous: dict[str, list[str]] = {
        name: modules for name, modules in sorted(candidates.items()) if len(modules) > 1
    }

    if missing or ambiguous:
        messages: list[str] = []

        if missing:
            messages.append("missing source models: " + ", ".join(missing))

        for name, modules in ambiguous.items():
            messages.append(f"ambiguous source model {name}: " + ", ".join(modules))

        raise ValueError("; ".join(messages))

    return {name: candidates[name][0] for name in sorted(requested_names)}


def resolve_source_models(
    source_root: Path,
    model_names: Iterable[str],
) -> dict[str, type[object]]:

    module_names: dict[str, str] = find_model_modules(
        source_root,
        model_names,
    )

    resolved: dict[str, type[object]] = {}

    for model_name, module_name in module_names.items():
        module = import_module(name=module_name)

        module_file: Any | None = getattr(
            module,
            "__file__",
            None,
        )

        if not isinstance(module_file, str) or not Path(module_file).resolve().is_relative_to(
            source_root.resolve()
        ):
            raise ValueError(f"model module resolved outside source root: {module_name}")

        candidate: object = getattr(
            module,
            model_name,
        )

        if not isinstance(candidate, type):
            raise TypeError(f"{module_name}.{model_name} is not a class")

        if not is_dataclass(candidate):
            raise TypeError(f"{module_name}.{model_name} is not a dataclass")

        if candidate.__module__ != module_name:
            raise ValueError(f"model declaration mismatch: {module_name}.{model_name}")

        resolved[model_name] = candidate

    return resolved
