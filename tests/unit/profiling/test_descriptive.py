import json
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from math import log2, sqrt
from pathlib import Path

import duckdb
import pytest
from pydantic import ValidationError

from mercatura.discovery.catalogue_schema import (
    CatalogueDataset,
    CataloguePayload,
    DiscoveryCatalogue,
)
from mercatura.discovery.comparison import compare_schemas
from mercatura.discovery.declared import inspect_declared_schema
from mercatura.discovery.fingerprint import fingerprint_model
from mercatura.discovery.model import DatasetDefinition
from mercatura.discovery.observed import inspect_jsonl
from mercatura.profiling import descriptive
from mercatura.profiling.descriptive import (
    describe_dataset,
    materialize_records,
    measure_numeric_distribution,
    measure_scalar_distribution,
)
from mercatura.profiling.descriptive_schema import (
    DescriptiveFieldProfile,
    DescriptivePolicy,
    DescriptiveProfile,
    NumericProfile,
    NumericSummary,
    ScalarFrequencyProfile,
)
from mercatura.profiling.model import ProfilingPolicy


def _write_jsonl(path: Path, rows: list[dict[str, object]]) -> None:
    path.write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows),
        encoding="utf-8",
    )


def _scalar(
    tmp_path: Path,
    rows: list[dict[str, object]],
    expected: int,
    field_name: str = "value",
) -> ScalarFrequencyProfile:
    path = tmp_path / "scalar.jsonl"
    _write_jsonl(path, rows)
    with duckdb.connect(":memory:") as connection:
        assert materialize_records(connection, path) == len(rows)
        return measure_scalar_distribution(connection, field_name, expected_non_null_count=expected)


def _numeric(
    tmp_path: Path,
    rows: list[dict[str, object]],
    expected: int,
) -> NumericProfile:
    path = tmp_path / "numeric.jsonl"
    _write_jsonl(path, rows)
    with duckdb.connect(":memory:") as connection:
        assert materialize_records(connection, path) == len(rows)
        return measure_numeric_distribution(connection, "value", expected_non_null_count=expected)


@dataclass(frozen=True)
class ExampleRecord:
    record_id: str
    quantity: int
    category: str
    amount: Decimal
    reference: str | None = None
    nullable_quantity: int | None = None
    description: str | None = None
    details: dict[str, int] | None = None


def _make_catalogue(
    tmp_path: Path, rows: list[dict[str, object]]
) -> tuple[DiscoveryCatalogue, Path]:
    estate = tmp_path / "sim_descriptive_test"
    directory = estate / "data"
    directory.mkdir(parents=True)
    path = directory / "records.jsonl"
    _write_jsonl(path, rows)

    definition = DatasetDefinition(
        dataset_name="records",
        source_system="example",
        model_name="ExampleRecord",
        grain="One example record",
        visibility="source",
    )
    declared = inspect_declared_schema(definition, ExampleRecord)
    observed = inspect_jsonl(definition, path)
    dataset = CatalogueDataset(
        definition=definition,
        manifest_row_count=len(rows),
        declared=declared,
        observed=observed,
        comparison=compare_schemas(declared, observed),
    )
    payload = CataloguePayload(
        simulation_id=estate.name,
        generator_version="test",
        registry_sha256="0" * 64,
        manifest_sha256="0" * 64,
        datasets=(dataset,),
    )
    catalogue = DiscoveryCatalogue(
        catalogue_id=fingerprint_model(payload),
        created_at=datetime.now(UTC),
        payload=payload,
    )
    return catalogue, estate


@pytest.fixture
def example_catalogue(tmp_path: Path) -> tuple[DiscoveryCatalogue, Path]:
    return _make_catalogue(
        tmp_path,
        [
            {
                "record_id": "A",
                "quantity": 1,
                "category": "A",
                "amount": "19.9900",
                "reference": None,
                "details": {"units": 1},
                "extra_flag": True,
            },
            {"record_id": "B", "quantity": 2, "category": "A", "amount": "19.99"},
            {"record_id": "C", "quantity": 3, "category": "B", "amount": "10.00"},
            {
                "record_id": "D",
                "quantity": 4,
                "category": "C",
                "amount": "10.00",
                "details": "unexpected scalar",
            },
        ],
    )


def _describe(
    inputs: tuple[DiscoveryCatalogue, Path],
    policy: DescriptivePolicy | None = None,
) -> DescriptiveProfile:
    catalogue, estate = inputs
    return describe_dataset(
        catalogue,
        estate_directory=estate,
        qualified_name="example.records",
        policy=policy,
    )


def test_materialize_empty_file(tmp_path: Path) -> None:
    path = tmp_path / "empty.jsonl"
    path.touch()
    with duckdb.connect(":memory:") as connection:
        assert materialize_records(connection, path) == 0
        result = connection.execute("SELECT COUNT(*) FROM profile_records").fetchone()
    assert result == (0,)


def test_materialize_missing_file(tmp_path: Path) -> None:
    with duckdb.connect(":memory:") as connection, pytest.raises(FileNotFoundError):
        materialize_records(connection, tmp_path / "missing.jsonl")


def test_materialize_rejects_glob_path(tmp_path: Path) -> None:
    path = tmp_path / "records[1].jsonl"
    _write_jsonl(path, [{"value": 1}])
    with (
        duckdb.connect(":memory:") as connection,
        pytest.raises(ValueError, match="glob characters"),
    ):
        materialize_records(connection, path)


def test_scalar_frequency_and_derived_statistics(
    tmp_path: Path,
) -> None:

    records: list[dict[str, object]] = [{"value": v} for v in ("A", "A", "A", "B", "B", "C", "D")]
    records.extend(
        [
            {"value": None},
            {},
        ]
    )
    profile: ScalarFrequencyProfile = _scalar(
        tmp_path,
        records,
        expected=7,
    )

    probabilities = (3 / 7, 2 / 7, 1 / 7, 1 / 7)
    expected_entropy = -sum(p * log2(p) for p in probabilities)

    assert profile.non_null_count == 7
    assert profile.distinct_count == 4
    assert profile.singleton_count == 2
    assert profile.max_frequency == 3
    assert profile.entropy_bits == pytest.approx(expected_entropy)
    assert profile.concentration == pytest.approx(15 / 49)
    assert profile.relative_cardinality == pytest.approx(4 / 7)
    assert profile.singleton_rate == pytest.approx(2 / 7)
    assert profile.duplicate_excess == 3
    assert profile.duplicate_participating_rows == 5
    assert profile.dominance_rate == pytest.approx(3 / 7)
    assert profile.normalized_entropy == pytest.approx(expected_entropy / 2)


def test_uniform_distribution(tmp_path: Path) -> None:
    profile = _scalar(tmp_path, [{"value": v} for v in "ABCDABCD"], 8)
    assert profile.distinct_count == 4
    assert profile.singleton_count == 0
    assert profile.entropy_bits == pytest.approx(2.0)
    assert profile.normalized_entropy == pytest.approx(1.0)
    assert profile.concentration == pytest.approx(0.25)
    assert profile.dominance_rate == pytest.approx(0.25)


def test_constant_distribution(tmp_path: Path) -> None:
    profile = _scalar(tmp_path, [{"value": "A"}] * 4, 4)
    assert profile.distinct_count == 1
    assert profile.singleton_count == 0
    assert profile.max_frequency == 4
    assert profile.entropy_bits == pytest.approx(0.0)
    assert profile.concentration == pytest.approx(1.0)
    assert profile.dominance_rate == 1.0
    assert profile.normalized_entropy is None


def test_unique_distribution(tmp_path: Path) -> None:
    profile = _scalar(tmp_path, [{"value": v} for v in "ABCD"], 4)
    assert profile.distinct_count == profile.singleton_count == 4
    assert profile.max_frequency == 1
    assert profile.relative_cardinality == profile.singleton_rate == 1.0
    assert profile.duplicate_excess == profile.duplicate_participating_rows == 0
    assert profile.entropy_bits == pytest.approx(2.0)


@pytest.mark.parametrize("rows", [[], [{"value": None}, {}]])
def test_empty_scalar_population(tmp_path: Path, rows: list[dict[str, object]]) -> None:
    profile = _scalar(tmp_path, rows, 0)
    assert profile.non_null_count == 0
    assert profile.distinct_count == profile.singleton_count == profile.max_frequency == 0
    assert profile.entropy_bits is None
    assert profile.concentration is None
    assert profile.relative_cardinality is None
    assert profile.singleton_rate is None
    assert profile.dominance_rate is None
    assert profile.normalized_entropy is None
    assert profile.duplicate_excess == profile.duplicate_participating_rows == 0


def test_scalar_equality_preserves_json_type(tmp_path: Path) -> None:
    values: tuple[object, ...] = (1, "1", 1.0, True, "true", 1)
    profile = _scalar(tmp_path, [{"value": v} for v in values], 6)
    assert profile.distinct_count == 5
    assert profile.singleton_count == 4
    assert profile.max_frequency == 2


def test_text_representation_is_not_logical_decimal_equality(tmp_path: Path) -> None:
    profile = _scalar(
        tmp_path,
        [{"value": v} for v in ("19.99", "19.9900", "19.99", "0012", "12", "", " ")],
        7,
    )
    assert profile.distinct_count == 6
    assert profile.singleton_count == 5
    assert profile.max_frequency == 2


def test_scalar_unicode_and_escaped_property_name(tmp_path: Path) -> None:
    profile = _scalar(
        tmp_path,
        [{"a/~b": "東京"}, {"a/~b": "東京"}, {"a/~b": "München"}],
        3,
        field_name="a/~b",
    )
    assert profile.distinct_count == 2
    assert profile.max_frequency == 2


def test_scalar_population_mismatch(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="scalar population mismatch"):
        _scalar(tmp_path, [{"value": "A"}, {"value": [1]}], 2)


def test_numeric_population_statistics(tmp_path: Path) -> None:
    profile = _numeric(tmp_path, [{"value": v} for v in (1, 2, 3, 4)], 4)
    assert profile.count == 4
    summary = profile.summary
    assert summary is not None
    assert summary.minimum == 1
    assert summary.maximum == 4
    assert summary.mean == pytest.approx(2.5)
    assert summary.variance_pop == pytest.approx(1.25)
    assert summary.stddev_pop == pytest.approx(sqrt(1.25))
    assert summary.q1 == Decimal(value="1.75")
    assert summary.median == Decimal(value="2.5")
    assert summary.q3 == Decimal(value="3.25")
    assert summary.p95 == Decimal(value="3.85")
    assert summary.skewness_pop == pytest.approx(0.0, abs=1e-12)
    assert summary.excess_kurtosis_pop == pytest.approx(-1.36)
    assert summary.interquartile_range == Decimal(value="1.5")
    assert summary.lower_fence == Decimal(value="-0.5")
    assert summary.upper_fence == Decimal(value="5.5")
    assert summary.outlier_count == 0
    assert profile.outlier_rate == 0.0


def test_population_moments_for_asymmetric_distribution(tmp_path: Path) -> None:
    values = (0, 0, 0, 4)
    profile = _numeric(tmp_path, [{"value": v} for v in values], 4)
    summary = profile.summary
    assert summary is not None
    assert summary.skewness_pop == pytest.approx(2 / sqrt(3))
    assert summary.excess_kurtosis_pop == pytest.approx(-2 / 3)


def test_numeric_outliers_in_both_tails(tmp_path: Path) -> None:
    values = (-100, 0, 0, 0, 1, 1, 1, 100)
    profile = _numeric(tmp_path, [{"value": v} for v in values], 8)
    summary = profile.summary
    assert summary is not None
    assert summary.q1 == pytest.approx(0)
    assert summary.q3 == pytest.approx(1)
    assert summary.lower_fence == pytest.approx(-1.5)
    assert summary.upper_fence == pytest.approx(2.5)
    assert summary.lower_outlier_count == 1
    assert summary.upper_outlier_count == 1
    assert summary.outlier_count == 2
    assert profile.outlier_rate == pytest.approx(0.25)


def test_outlier_fences_are_exclusive(tmp_path: Path) -> None:
    values = (-3, 0, 0, 1, 2, 2, 5)
    profile = _numeric(tmp_path, [{"value": v} for v in values], 7)
    summary = profile.summary
    assert summary is not None
    assert summary.lower_fence == -3
    assert summary.upper_fence == 5
    assert summary.outlier_count == 0


@pytest.mark.parametrize("values", [(7,), (7, 7, 7)])
def test_constant_numeric_population(tmp_path: Path, values: tuple[int, ...]) -> None:
    profile = _numeric(tmp_path, [{"value": v} for v in values], len(values))
    summary = profile.summary
    assert summary is not None
    assert summary.minimum == summary.maximum == summary.mean == 7
    assert summary.variance_pop == summary.stddev_pop == 0
    assert summary.q1 == summary.median == summary.q3 == summary.p95 == 7
    assert summary.skewness_pop is None
    assert summary.excess_kurtosis_pop is None
    assert summary.outlier_count == 0
    assert profile.outlier_rate == 0


@pytest.mark.parametrize("rows", [[], [{"value": None}, {}]])
def test_empty_numeric_population(tmp_path: Path, rows: list[dict[str, object]]) -> None:
    profile = _numeric(tmp_path, rows, 0)
    assert profile.count == 0
    assert profile.summary is None
    assert profile.outlier_rate is None


def test_numeric_null_and_missing_are_excluded(tmp_path: Path) -> None:
    profile = _numeric(tmp_path, [{"value": -2}, {}, {"value": None}, {"value": 4}], 2)
    assert profile.count == 2
    assert profile.summary is not None
    assert profile.summary.mean == pytest.approx(1.0)


@pytest.mark.parametrize("value", [-(2**53 - 1), 2**53 - 1])
def test_safe_integer_boundaries(tmp_path: Path, value: int) -> None:
    profile = _numeric(tmp_path, [{"value": value}], 1)
    assert profile.summary is not None
    assert profile.summary.minimum == value
    assert profile.summary.maximum == value


@pytest.mark.parametrize("value", [-(2**53), 2**53, 2**63, "12", 1.5, True])
def test_unsafe_or_non_integer_numeric_values_are_rejected(tmp_path: Path, value: object) -> None:
    with pytest.raises(ValueError, match="numeric values cannot be represented safely"):
        _numeric(tmp_path, [{"value": 1}, {"value": value}], 2)


def _frequency_data() -> dict[str, object]:
    return {
        "non_null_count": 4,
        "distinct_count": 2,
        "singleton_count": 0,
        "max_frequency": 2,
        "entropy_bits": 1.0,
        "concentration": 0.5,
    }


@pytest.mark.parametrize(
    ("updates", "message"),
    [
        ({"non_null_count": 0}, "invalid empty scalar distribution"),
        ({"distinct_count": 0}, "invalid distinct count"),
        ({"distinct_count": 5}, "invalid distinct count"),
        ({"singleton_count": 3}, "invalid singleton count"),
        ({"max_frequency": 4}, "invalid maximum frequency"),
        ({"max_frequency": 1}, "maximum frequency cannot explain population"),
        ({"distinct_count": 3}, "singleton counts cannot explain population"),
        ({"entropy_bits": None}, "non-empty distribution requires statistics"),
        ({"entropy_bits": 2.0}, "entropy exceeds theoretical maximum"),
        ({"concentration": 0.1}, "concentration below theoretical minimum"),
        (
            {
                "non_null_count": 4,
                "distinct_count": 2,
                "singleton_count": 2,
                "max_frequency": 2,
            },
            "all singleton distribution cannot explain population",
        ),
        (
            {
                "non_null_count": 8,
                "distinct_count": 4,
                "singleton_count": 2,
                "max_frequency": 2,
            },
            "repeated population is inconsistent with maximum frequency counts",
        ),
        (
            {
                "non_null_count": 7,
                "distinct_count": 4,
                "singleton_count": 1,
                "max_frequency": 4,
            },
            "repeated population is inconsistent with maximum frequency counts",
        ),
    ],
)
def test_scalar_model_rejects_inconsistent_evidence(
    updates: dict[str, object], message: str
) -> None:
    with pytest.raises(ValidationError, match=message):
        ScalarFrequencyProfile.model_validate(_frequency_data() | updates)


def _summary_data() -> dict[str, object]:
    return {
        "minimum": 1.0,
        "maximum": 4.0,
        "mean": 2.5,
        "variance_pop": 1.25,
        "stddev_pop": sqrt(1.25),
        "q1": 1.75,
        "median": 2.5,
        "q3": 3.25,
        "p95": 3.85,
        "skewness_pop": 0.0,
        "excess_kurtosis_pop": -1.36,
        "lower_outlier_count": 0,
        "upper_outlier_count": 0,
    }


@pytest.mark.parametrize(
    ("updates", "message"),
    [
        ({"median": 5.0}, "invalid quantile ordering"),
        ({"stddev_pop": 0.0}, "standardized moments undefined for zero variance"),
        ({"skewness_pop": None}, "non-constant population requires standardized moments"),
        ({"mean": 100.0}, "mean outside population bounds"),
        ({"mean": -100.0}, "mean outside population bounds"),
        ({"variance_pop": 100.0}, "variance and standard deviation are inconsistent"),
        (
            {
                "variance_pop": 0.0,
                "stddev_pop": 0.0,
                "skewness_pop": None,
                "excess_kurtosis_pop": None,
            },
            "population range and variance are inconsistent",
        ),
        ({"excess_kurtosis_pop": -2.1}, "population moments violate Pearson's inequality"),
        (
            {
                "skewness_pop": 2.0,
                "excess_kurtosis_pop": 1.0,
            },
            "population moments violate Pearson's inequality",
        ),
    ],
)
def test_numeric_summary_rejects_inconsistent_evidence(
    updates: dict[str, object], message: str
) -> None:
    with pytest.raises(ValidationError, match=message):
        NumericSummary.model_validate(_summary_data() | updates)


def _constant_summary_data() -> dict[str, object]:
    return {
        "minimum": 7.0,
        "maximum": 7.0,
        "mean": 7.0,
        "variance_pop": 0.0,
        "stddev_pop": 0.0,
        "q1": Decimal("7"),
        "median": Decimal("7"),
        "q3": Decimal("7"),
        "p95": Decimal("7"),
        "skewness_pop": None,
        "excess_kurtosis_pop": None,
        "lower_outlier_count": 0,
        "upper_outlier_count": 0,
    }


def test_constant_summary_rejects_positive_variance() -> None:
    data = _constant_summary_data() | {
        "variance_pop": 1.0,
        "stddev_pop": 1.0,
        "skewness_pop": 0.0,
        "excess_kurtosis_pop": -2.0,
    }

    with pytest.raises(
        ValidationError,
        match="population range and variance are inconsistent",
    ):
        NumericSummary.model_validate(data)


@pytest.mark.parametrize(
    "field",
    ["lower_outlier_count", "upper_outlier_count"],
)
def test_constant_summary_rejects_outliers(
    field: str,
) -> None:
    data = _constant_summary_data() | {field: 1}

    with pytest.raises(
        ValidationError,
        match="constant population cannot contain outliers",
    ):
        NumericSummary.model_validate(data)


def test_singleton_profile_rejects_nonconstant_summary() -> None:
    summary = NumericSummary.model_validate(_summary_data())

    with pytest.raises(
        ValidationError,
        match="singleton population has inconsistent bounds",
    ):
        NumericProfile(
            count=1,
            summary=summary,
        )


def test_pearson_inequality_allows_rounding_error() -> None:
    data = _summary_data() | {
        "skewness_pop": 0.0,
        "excess_kurtosis_pop": -2.0 - 1e-14,
    }

    summary = NumericSummary.model_validate(data)

    assert summary.excess_kurtosis_pop is not None


@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
def test_numeric_summary_rejects_non_finite_values(value: float) -> None:
    with pytest.raises(ValidationError):
        NumericSummary.model_validate(_summary_data() | {"mean": value})


def test_numeric_profile_requires_summary_for_nonempty_population() -> None:
    with pytest.raises(ValidationError, match="non-empty numerical population lacks a summary"):
        NumericProfile(count=1, summary=None)


def test_numeric_profile_rejects_summary_for_empty_population() -> None:
    with pytest.raises(ValidationError, match="empty numerical population has a summary"):
        NumericProfile(count=0, summary=NumericSummary.model_validate(_summary_data()))


def test_numeric_profile_rejects_excess_outliers() -> None:
    summary = NumericSummary.model_validate(_summary_data() | {"upper_outlier_count": 5})
    with pytest.raises(ValidationError, match="outlier count exceeds population"):
        NumericProfile(count=4, summary=summary)


def test_duplicate_numeric_policy_fields() -> None:
    with pytest.raises(ValidationError, match="duplicate numerical profiling fields"):
        DescriptivePolicy(numeric_fields=("quantity", "quantity"))


def test_missing_scalar_requires_skip_reason() -> None:
    with pytest.raises(ValidationError, match="missing scalar profile requires a skip reason"):
        DescriptiveFieldProfile(name="value")


def test_measured_scalar_cannot_have_skip_reason() -> None:
    with pytest.raises(ValidationError, match="measured scalar field cannot have a skip reason"):
        DescriptiveFieldProfile(
            name="value",
            scalar=ScalarFrequencyProfile.model_validate(_frequency_data()),
            scalar_skip_reason="NON_SCALAR_OBSERVED",
        )


def test_non_scalar_field_cannot_have_numeric_profile() -> None:
    with pytest.raises(ValidationError, match="non-scalar field cannot have numerical statistics"):
        DescriptiveFieldProfile(
            name="value",
            scalar_skip_reason="NON_SCALAR_OBSERVED",
            numeric=NumericProfile(count=0, summary=None),
        )


def test_catalogue_driven_descriptive_profile(
    example_catalogue: tuple[DiscoveryCatalogue, Path],
) -> None:
    catalogue, _ = example_catalogue
    policy = DescriptivePolicy(
        numeric_fields=("quantity",), presence_policy=ProfilingPolicy(threads=1)
    )
    profile = _describe(example_catalogue, policy)
    assert profile.qualified_name == "example.records"
    assert profile.row_count == 4
    assert profile.field_count == 9
    assert profile.policy == policy
    assert profile.presence.catalogue_id == catalogue.catalogue_id
    assert profile.presence.policy == policy.presence_policy
    assert profile.presence.source_sha256 == catalogue.payload.datasets[0].observed.file_sha256
    assert {field.name for field in profile.fields} == {
        field.name for field in profile.presence.fields
    }

    quantity = profile.get_field("quantity")
    assert quantity.numeric is not None
    assert quantity.numeric.count == 4
    assert quantity.numeric.summary is not None
    assert quantity.numeric.summary.mean == pytest.approx(2.5)
    assert quantity.scalar is not None
    assert quantity.scalar.distinct_count == 4

    category = profile.get_field("category")
    assert category.numeric is None
    assert category.scalar is not None
    assert category.scalar.distinct_count == 3
    assert category.scalar.entropy_bits == pytest.approx(1.5)
    assert category.scalar.concentration == pytest.approx(0.375)

    amount = profile.get_field("amount")
    assert amount.numeric is None
    assert amount.scalar is not None
    assert amount.scalar.distinct_count == 3


def test_numeric_statistics_are_opt_in(example_catalogue: tuple[DiscoveryCatalogue, Path]) -> None:
    profile = _describe(example_catalogue)
    assert all(field.numeric is None for field in profile.fields)
    assert profile.get_field("quantity").scalar is not None


def test_non_scalar_mixed_field_is_skipped_entirely(
    example_catalogue: tuple[DiscoveryCatalogue, Path],
) -> None:
    profile = _describe(example_catalogue)
    details = profile.get_field("details")
    assert details.scalar is None
    assert details.numeric is None
    assert details.scalar_skip_reason == "NON_SCALAR_OBSERVED"
    assert profile.presence.get_field("details").non_null_count == 2


def test_missing_null_and_undeclared_fields_are_retained(
    example_catalogue: tuple[DiscoveryCatalogue, Path],
) -> None:
    profile = _describe(example_catalogue)
    for name in ("description", "reference"):
        field = profile.get_field(name)
        assert field.scalar is not None
        assert field.scalar.non_null_count == 0
        assert field.scalar.entropy_bits is None
    assert profile.presence.get_field("description").missing_count == 4
    assert profile.presence.get_field("reference").null_count == 1
    assert profile.presence.get_field("reference").missing_count == 3
    extra = profile.get_field("extra_flag")
    assert extra.scalar is not None
    assert extra.scalar.non_null_count == extra.scalar.distinct_count == 1


@pytest.mark.parametrize("rows", [[], [{"record_id": "A", "quantity": None}]])
def test_catalogue_empty_numeric_population(tmp_path: Path, rows: list[dict[str, object]]) -> None:
    profile = _describe(
        _make_catalogue(tmp_path, rows), DescriptivePolicy(numeric_fields=("quantity",))
    )
    field = profile.get_field("quantity")
    assert field.numeric is not None
    assert field.numeric.count == 0
    assert field.numeric.summary is None


@pytest.mark.parametrize(
    ("name", "message"),
    [
        ("nonexistent", "unknown declared numerical field"),
        ("extra_flag", "unknown declared numerical field"),
        ("amount", "currently requires a declared integer field"),
        ("category", "currently requires a declared integer field"),
        ("nullable_quantity", "currently requires a declared integer field"),
    ],
)
def test_numeric_policy_rejects_unsupported_fields(
    example_catalogue: tuple[DiscoveryCatalogue, Path], name: str, message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        _describe(example_catalogue, DescriptivePolicy(numeric_fields=(name,)))


def test_numeric_policy_rejects_observed_type_drift(tmp_path: Path) -> None:
    inputs = _make_catalogue(tmp_path, [{"quantity": "12"}])
    with pytest.raises(ValueError, match="incompatible observed numerical types"):
        _describe(inputs, DescriptivePolicy(numeric_fields=("quantity",)))


def test_changed_source_is_rejected_before_profiling(
    example_catalogue: tuple[DiscoveryCatalogue, Path],
) -> None:
    _, estate = example_catalogue
    path = estate / "data" / "records.jsonl"
    original = path.read_bytes()
    modified = original.replace(b'"19.9900"', b'"29.9900"')
    assert modified != original and len(modified) == len(original)
    path.write_bytes(modified)
    with pytest.raises(ValueError, match="source file fingerprint mismatch"):
        _describe(example_catalogue)


def test_source_change_after_materialization_is_detected(
    example_catalogue: tuple[DiscoveryCatalogue, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    original_materialize = descriptive.materialize_records

    def mutate_after_materializing(connection: duckdb.DuckDBPyConnection, path: Path) -> int:
        count = original_materialize(connection, path)
        original = path.read_bytes()
        modified = original.replace(b'"19.9900"', b'"29.9900"')
        assert modified != original and len(modified) == len(original)
        path.write_bytes(modified)
        return count

    monkeypatch.setattr(descriptive, "materialize_records", mutate_after_materializing)
    with pytest.raises(
        ValueError, match="source file fingerprint changed during descriptive profiling"
    ):
        _describe(example_catalogue)


def test_materialized_row_count_mismatch_is_detected(
    example_catalogue: tuple[DiscoveryCatalogue, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    original_materialize = descriptive.materialize_records

    def wrong_count(connection: duckdb.DuckDBPyConnection, path: Path) -> int:
        return original_materialize(connection, path) + 1

    monkeypatch.setattr(descriptive, "materialize_records", wrong_count)
    with pytest.raises(ValueError, match="descriptive materialized row count differs"):
        _describe(example_catalogue)


def test_descriptive_serialization_round_trip(
    example_catalogue: tuple[DiscoveryCatalogue, Path],
) -> None:
    original = _describe(example_catalogue, DescriptivePolicy(numeric_fields=("quantity",)))
    restored = DescriptiveProfile.model_validate_json(original.model_dump_json())
    assert restored == original
    assert restored.get_field("quantity").numeric == original.get_field("quantity").numeric
    with pytest.raises(KeyError, match="unknown descriptive field"):
        restored.get_field("nonexistent")


@pytest.fixture
def measured_profile(example_catalogue: tuple[DiscoveryCatalogue, Path]) -> DescriptiveProfile:
    return _describe(example_catalogue, DescriptivePolicy(numeric_fields=("quantity",)))


def test_profile_rejects_presence_policy_mismatch(measured_profile: DescriptiveProfile) -> None:
    document = measured_profile.model_dump(mode="json")
    document["policy"]["presence_policy"]["threads"] = 3
    with pytest.raises(ValidationError, match="presence execution policy mismatch"):
        DescriptiveProfile.model_validate(document)


def test_profile_rejects_duplicate_field_names(measured_profile: DescriptiveProfile) -> None:
    document = measured_profile.model_dump(mode="json")
    document["fields"].append(document["fields"][0])
    with pytest.raises(ValidationError, match="duplicate descriptive field names"):
        DescriptiveProfile.model_validate(document)


def test_profile_rejects_missing_field_coverage(measured_profile: DescriptiveProfile) -> None:
    document = measured_profile.model_dump(mode="json")
    document["fields"].pop()
    with pytest.raises(ValidationError, match="descriptive field coverage mismatch"):
        DescriptiveProfile.model_validate(document)


def test_profile_rejects_numeric_policy_mismatch(measured_profile: DescriptiveProfile) -> None:
    document = measured_profile.model_dump(mode="json")
    document["policy"]["numeric_fields"] = []
    with pytest.raises(ValidationError, match="numerical profiling policy mismatch"):
        DescriptiveProfile.model_validate(document)


def test_profile_rejects_scalar_population_mismatch(measured_profile: DescriptiveProfile) -> None:
    document = measured_profile.model_dump(mode="json")
    field = next(field for field in document["fields"] if field["name"] == "category")
    field["scalar"] = _frequency_data() | {
        "non_null_count": 2,
        "distinct_count": 2,
        "singleton_count": 2,
        "max_frequency": 1,
    }
    with pytest.raises(ValidationError, match="scalar population mismatch: category"):
        DescriptiveProfile.model_validate(document)


def test_profile_rejects_numeric_population_mismatch(measured_profile: DescriptiveProfile) -> None:
    document = measured_profile.model_dump(mode="json")
    field = next(field for field in document["fields"] if field["name"] == "quantity")
    field["numeric"]["count"] = 5
    with pytest.raises(ValidationError, match="numerical population mismatch: quantity"):
        DescriptiveProfile.model_validate(document)


@pytest.mark.parametrize(
    "offset",
    [
        0,
        10**9,
        10**15,
        2**53 - 2,
        -(2**53 - 1),
    ],
)
def test_numeric_moments_are_translation_invariant(
    tmp_path: Path,
    offset: int,
) -> None:
    values = [offset, offset + 1]

    profile = _numeric(
        tmp_path,
        [{"value": value} for value in values],
        len(values),
    )

    summary = profile.summary

    assert summary is not None

    assert summary.variance_pop == pytest.approx(0.25)
    assert summary.stddev_pop == pytest.approx(0.5)
    assert summary.skewness_pop == pytest.approx(0.0)
    assert summary.excess_kurtosis_pop == pytest.approx(-2.0)


@pytest.mark.parametrize(
    "reverse",
    [False, True],
)
def test_boundary_moments_are_permutation_invariant(
    tmp_path: Path,
    reverse: bool,
) -> None:
    values = [
        2**53 - 2,
        2**53 - 1,
    ]

    if reverse:
        values.reverse()

    profile = _numeric(
        tmp_path,
        [{"value": value} for value in values],
        len(values),
    )

    summary = profile.summary

    assert summary is not None

    assert summary.variance_pop == pytest.approx(0.25)
    assert summary.stddev_pop == pytest.approx(0.5)
    assert summary.skewness_pop == pytest.approx(0.0)
    assert summary.excess_kurtosis_pop == pytest.approx(-2.0)


def test_numeric_moments_across_safe_integer_domain(
    tmp_path: Path,
) -> None:
    boundary = 2**53 - 1

    values = [
        -boundary,
        boundary,
    ]

    profile = _numeric(
        tmp_path,
        [{"value": value} for value in values],
        len(values),
    )

    summary = profile.summary

    assert summary is not None

    assert summary.mean == pytest.approx(0.0)
    assert summary.variance_pop == pytest.approx(boundary**2)
    assert summary.stddev_pop == pytest.approx(boundary)
    assert summary.skewness_pop == pytest.approx(0.0)
    assert summary.excess_kurtosis_pop == pytest.approx(-2.0)


@pytest.mark.parametrize(
    "offset",
    [
        0,
        10**9,
        10**15,
        2**53 - 2,
        -(2**53 - 1),
    ],
)
@pytest.mark.parametrize("reverse", [False, True])
def test_exact_quantiles_at_integer_offsets(
    tmp_path: Path,
    offset: int,
    reverse: bool,
) -> None:
    values = [offset, offset + 1]

    if reverse:
        values.reverse()

    profile = _numeric(
        tmp_path,
        [{"value": value} for value in values],
        len(values),
    )

    summary = profile.summary

    assert summary is not None

    origin = Decimal(offset)

    assert summary.q1 == origin + Decimal("0.25")
    assert summary.median == origin + Decimal("0.50")
    assert summary.q3 == origin + Decimal("0.75")
    assert summary.p95 == origin + Decimal("0.95")
    assert summary.interquartile_range == Decimal("0.50")
    assert summary.lower_fence == origin - Decimal("0.50")
    assert summary.upper_fence == origin + Decimal("1.50")
    assert summary.lower_outlier_count == 0
    assert summary.upper_outlier_count == 0


@pytest.mark.parametrize(
    "offset",
    [
        0,
        10**15,
        2**53 - 11,
        -(2**53 - 1),
    ],
)
def test_exact_outlier_classification_is_translation_invariant(
    tmp_path: Path,
    offset: int,
) -> None:
    values = [offset + value for value in (0, 1, 1, 2, 10)]

    profile = _numeric(
        tmp_path,
        [{"value": value} for value in values],
        len(values),
    )

    summary = profile.summary

    assert summary is not None
    origin = Decimal(offset)
    assert summary.q1 == origin + Decimal(1)
    assert summary.median == origin + Decimal(1)
    assert summary.q3 == origin + Decimal(2)
    assert summary.interquartile_range == Decimal(1)
    assert summary.lower_fence == origin - Decimal("0.5")
    assert summary.upper_fence == origin + Decimal("3.5")
    assert summary.lower_outlier_count == 0
    assert summary.upper_outlier_count == 1
    assert profile.outlier_rate == pytest.approx(0.2)


def test_exact_quantiles_across_safe_integer_domain(
    tmp_path: Path,
) -> None:
    boundary = 2**53 - 1

    profile = _numeric(
        tmp_path,
        [
            {"value": -boundary},
            {"value": boundary},
        ],
        2,
    )

    summary = profile.summary

    assert summary is not None

    b = Decimal(boundary)

    assert summary.q1 == -b / 2
    assert summary.median == Decimal(0)
    assert summary.q3 == b / 2
    assert summary.p95 == b * Decimal("0.9")
    assert summary.interquartile_range == b
    assert summary.lower_fence == -2 * b
    assert summary.upper_fence == 2 * b
    assert summary.outlier_count == 0
