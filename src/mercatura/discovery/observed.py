import json
from _hashlib import HASH
from collections import Counter, defaultdict
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from pathlib import Path
from typing import cast

from mercatura.discovery.model import (
    DatasetDefinition,
    SourceRegistry,
)
from mercatura.discovery.observed_schema import (
    JsonKind,
    ObservedField,
    ObservedSchema,
    ObservedTypeCount,
)


class ObservedSchemaError(ValueError):
    """
    Raised when source data cannot be inspected reliably.
    """


def classify_json_value(value: object) -> JsonKind:

    if value is None:
        return "null"

    if isinstance(value, bool):
        return "boolean"

    if isinstance(value, int):
        return "integer"

    if isinstance(value, (float, Decimal)):
        return "number"

    if isinstance(value, str):
        return "string"

    if isinstance(value, list):
        return "array"

    if isinstance(value, dict):
        return "object"

    raise TypeError(f"unsupported JSON value type: {type(value).__name__}")


def _reject_constant(value: str) -> object:

    raise ValueError("non-standard JSON numeric constant")


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:

    result: dict[str, object] = {}

    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON object key")

        result[key] = value

    return result


def parse_jsonl_record(line: bytes, *, path: Path, line_number: int) -> dict[str, object]:

    location = f"{path.name}:{line_number}"

    if not line.strip():
        raise ObservedSchemaError(f"{location}: blank JSONL record")

    try:
        text: str = line.decode(encoding="utf-8")

    except UnicodeDecodeError:
        raise ObservedSchemaError(f"{location}: invalid UTF-8") from None

    try:
        record: object = json.loads(
            s=text,
            parse_float=Decimal,
            parse_constant=_reject_constant,
            object_pairs_hook=_unique_object,
        )

    except (ValueError, InvalidOperation, RecursionError) as exc:
        raise ObservedSchemaError(
            f"{location}: invalid JSON record ({type(exc).__name__})"
        ) from None

    if not isinstance(record, dict):
        raise ObservedSchemaError(f"{location}: expected a JSON object")

    return cast(dict[str, object], record)


def inspect_jsonl(definition: DatasetDefinition, path: Path) -> ObservedSchema:

    if definition.visibility != "source":
        raise ValueError("cannot inspect an internal simulator dataset")

    row_count = 0

    digest: HASH = sha256()
    file_size_bytes = 0

    field_counts: defaultdict[str, Counter[JsonKind]] = defaultdict(Counter)

    with path.open(mode="rb") as source_file:
        for line_number, line in enumerate(
            iterable=source_file,
            start=1,
        ):
            digest.update(line)
            file_size_bytes += len(line)

            record: dict[str, object] = parse_jsonl_record(
                line,
                path=path,
                line_number=line_number,
            )

            row_count += 1

            for name, value in record.items():
                kind = classify_json_value(value)

                field_counts[name][kind] += 1

    observed_fields: list[ObservedField] = []

    for name in sorted(field_counts):
        counts = field_counts[name]

        present_count: int = sum(counts.values())

        missing_count: int = row_count - present_count

        type_counts: tuple[ObservedTypeCount, ...] = tuple(
            ObservedTypeCount(
                kind=kind,
                count=count,
            )
            for kind, count in sorted(counts.items())
        )

        observed_fields.append(
            ObservedField(
                name=name,
                present_count=present_count,
                missing_count=missing_count,
                null_count=counts["null"],
                type_counts=type_counts,
            )
        )

    return ObservedSchema(
        dataset_name=definition.dataset_name,
        source_system=definition.source_system,
        file_name=path.name,
        file_sha256=digest.hexdigest(),
        file_size_bytes=file_size_bytes,
        row_count=row_count,
        fields=tuple(observed_fields),
    )


def discover_observed_schemas(
    registry: SourceRegistry, data_directory: Path
) -> tuple[ObservedSchema, ...]:

    if not data_directory.is_dir():
        raise FileNotFoundError(f"source data directory not found: {data_directory}")

    return tuple(
        inspect_jsonl(
            definition,
            data_directory / f"{definition.dataset_name}.jsonl",
        )
        for definition in registry.source_datasets
    )
