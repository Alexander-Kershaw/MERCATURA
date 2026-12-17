"""
========================================================================================

Runs a bounded, curated mutation experiment against existing profiling tests.

Each mutation is applied to a temporary
copy, checked by a fresh Python process, and restored before the next run.

========================================================================================
"""

import argparse
import ast
import difflib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from collections import Counter
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DESCRIPTIVE = "mercatura/profiling/descriptive.py"
ENGINE = "mercatura/profiling/engine.py"
MODEL = "mercatura/profiling/model.py"
SCHEMA = "mercatura/profiling/descriptive_schema.py"


@dataclass(frozen=True)
class Mutation:
    name: str
    category: str
    path: str
    before: str
    after: str
    tests: tuple[str, ...]


def descriptive(name: str) -> str:
    return f"tests/unit/profiling/test_descriptive.py::{name}"


def engine(name: str) -> str:
    return f"tests/unit/profiling/test_engine.py::{name}"


def property_test(name: str) -> str:
    return f"tests/unit/profiling/test_profiling_properties.py::{name}"


MUTATIONS = (
    Mutation(
        "scalar_drop_type_identity",
        "sql",
        DESCRIPTIVE,
        """frequencies AS (
    SELECT
        physical_type,
        scalar_text,
        COUNT(*) AS frequency
    FROM extracted
    WHERE physical_type IN (
        'VARCHAR',
        'BIGINT',
        'UBIGINT',
        'DOUBLE',
        'BOOLEAN'
    )
      AND scalar_text IS NOT NULL
    GROUP BY
        physical_type,
        scalar_text
),""",
        """frequencies AS (
    SELECT
        scalar_text,
        COUNT(*) AS frequency
    FROM extracted
    WHERE physical_type IN (
        'VARCHAR',
        'BIGINT',
        'UBIGINT',
        'DOUBLE',
        'BOOLEAN'
    )
      AND scalar_text IS NOT NULL
    GROUP BY
        scalar_text
),""",
        (
            descriptive("test_scalar_equality_preserves_json_type"),
            property_test("test_scalar_distribution_matches_typed_python_counter"),
        ),
    ),
    Mutation(
        "entropy_use_natural_log",
        "sql",
        DESCRIPTIVE,
        "-SUM(probability * LOG2(probability))",
        "-SUM(probability * LN(probability))",
        (descriptive("test_scalar_frequency_and_derived_statistics"),),
    ),
    Mutation(
        "concentration_cube_probabilities",
        "sql",
        DESCRIPTIVE,
        "SUM(probability * probability)",
        "SUM(probability * probability * probability)",
        (descriptive("test_scalar_frequency_and_derived_statistics"),),
    ),
    Mutation(
        "use_sample_variance",
        "sql",
        DESCRIPTIVE,
        """FAVG(
            POWER(y - s.mean_offset, 2)
        ) AS variance_value""",
        "VAR_SAMP(y) AS variance_value",
        (
            descriptive("test_numeric_population_statistics"),
            property_test("test_numeric_distribution_matches_exact_reference"),
        ),
    ),
    Mutation(
        "variance_use_uncentered_raw_moments",
        "sql",
        DESCRIPTIVE,
        """FAVG(
            POWER(y - s.mean_offset, 2)
        ) AS variance_value""",
        "FAVG(POWER(x, 2)) - POWER(FAVG(x), 2) AS variance_value",
        (
            descriptive("test_numeric_moments_are_translation_invariant"),
            property_test("test_numeric_translation_and_reversal_preserve_distribution"),
        ),
    ),
    Mutation(
        "quantiles_drop_interpolation",
        "sql",
        DESCRIPTIVE,
        """(100 - remainder)
            * lower_value::HUGEINT
        + remainder
            * upper_value::HUGEINT""",
        "100 * lower_value::HUGEINT",
        (
            descriptive("test_numeric_population_statistics"),
            descriptive("test_exact_quantiles_at_integer_offsets"),
        ),
    ),
    Mutation(
        "lower_fence_becomes_inclusive",
        "sql",
        DESCRIPTIVE,
        "< 2 * q.q1_100",
        "<= 2 * q.q1_100",
        (descriptive("test_outlier_fences_are_exclusive"),),
    ),
    Mutation(
        "upper_fence_becomes_inclusive",
        "sql",
        DESCRIPTIVE,
        "> 2 * q.q3_100",
        ">= 2 * q.q3_100",
        (descriptive("test_outlier_fences_are_exclusive"),),
    ),
    Mutation(
        "ordinary_instead_of_excess_kurtosis",
        "sql",
        DESCRIPTIVE,
        ") - 3 AS excess_kurtosis",
        ") AS excess_kurtosis",
        (descriptive("test_population_moments_for_asymmetric_distribution"),),
    ),
    Mutation(
        "expand_safe_integer_domain",
        "sql",
        DESCRIPTIVE,
        """-9007199254740991
                AND 9007199254740991""",
        """-9007199254740992
                AND 9007199254740992""",
        (descriptive("test_unsafe_or_non_integer_numeric_values_are_rejected"),),
    ),
    Mutation(
        "presence_conflates_null_and_missing",
        "sql",
        ENGINE,
        "COUNT(*) FILTER (WHERE json_exists(json, ?))",
        "COUNT(*) FILTER (WHERE json_type(json, ?) != 'NULL')",
        (
            engine("test_missing_and_null_are_distinct"),
            property_test("test_jsonl_presence_distinguishes_missing_null_and_value"),
        ),
    ),
    Mutation(
        "presence_accepts_undercounted_population",
        "validator",
        MODEL,
        "if self.present_count + self.missing_count != self.row_count:",
        "if self.present_count + self.missing_count > self.row_count:",
        (
            engine("test_invalid_profile_counts"),
            property_test("test_presence_rejects_impossible_counts"),
        ),
    ),
    Mutation(
        "presence_rejects_valid_all_null_population",
        "validator",
        MODEL,
        "if self.null_count > self.present_count:",
        "if self.null_count >= self.present_count:",
        (
            engine("test_empty_source"),
            property_test("test_presence_partition_rates_and_round_trip"),
        ),
    ),
    Mutation(
        "entropy_accepts_impossible_upper_bound",
        "validator",
        SCHEMA,
        "self.entropy_bits > log2(d) + 1e-9",
        "self.entropy_bits > log2(d) + 1.0",
        (descriptive("test_scalar_model_rejects_inconsistent_evidence"),),
    ),
    Mutation(
        "variance_stddev_reconciliation_disabled",
        "validator",
        SCHEMA,
        """if not isclose(
            self.stddev_pop,
            sqrt(self.variance_pop),
            rel_tol=1e-12,
            abs_tol=0.0,
        ):""",
        "if False:",
        (descriptive("test_numeric_summary_rejects_inconsistent_evidence"),),
    ),
    Mutation(
        "quantile_ordering_disabled",
        "validator",
        SCHEMA,
        "if not (self.minimum <= self.q1 <= self.median <= self.q3 <= self.p95 <= self.maximum):",
        "if False:",
        (descriptive("test_numeric_summary_rejects_inconsistent_evidence"),),
    ),
    Mutation(
        "pearson_moment_lower_bound_weakened",
        "validator",
        SCHEMA,
        "minimum_kurtosis = self.skewness_pop * self.skewness_pop - 2.0",
        "minimum_kurtosis = self.skewness_pop * self.skewness_pop - 3.0",
        (descriptive("test_numeric_summary_rejects_inconsistent_evidence"),),
    ),
    Mutation(
        "outliers_can_exceed_population",
        "validator",
        SCHEMA,
        "if self.summary.outlier_count > self.count:",
        "if self.summary.outlier_count > self.count + 1:",
        (descriptive("test_numeric_profile_rejects_excess_outliers"),),
    ),
)

# Check the actual imported module before passing control to pytest. A mutant
# must not accidentally exercise the editable installation from the real tree.
WORKER = """
import hashlib
import importlib
import json
import sys
from pathlib import Path

shadow = Path(sys.argv[1]).resolve()
expected = json.loads(sys.argv[2])
sys.path.insert(0, str(shadow))

for relative, digest in expected.items():
    name = relative.removesuffix(".py").replace("/", ".")
    module = importlib.import_module(name)
    actual = Path(module.__file__).resolve()
    if actual != (shadow / relative).resolve():
        raise RuntimeError(f"wrong source imported: {name}: {actual}")
    if hashlib.sha256(actual.read_bytes()).hexdigest() != digest:
        raise RuntimeError(f"source digest mismatch: {name}")
    print(f"verified import: {name} {digest}", flush=True)

from hypothesis import settings
import pytest

# Do not persist failing generated examples from deliberately broken code.
settings.register_profile("semantic-mutation", database=None, derandomize=True)
settings.load_profile("semantic-mutation")
raise SystemExit(pytest.main(sys.argv[3:]))
"""


def prepare(source: Path, mutation: Mutation) -> tuple[str, str]:
    original = (source / mutation.path).read_text(encoding="utf-8")
    if original.count(mutation.before) != 1:
        raise ValueError(f"{mutation.name}: expected exactly one matching mutation anchor")
    changed = original.replace(mutation.before, mutation.after, 1)
    if changed == original:
        raise ValueError(f"{mutation.name}: mutation produced no change")
    ast.parse(changed, filename=mutation.path)
    return original, changed


def junit_counts(path: Path) -> dict[str, int]:
    cases = list(ET.parse(path).getroot().iter("testcase"))
    return {
        "tests": len(cases),
        "failures": sum(case.find("failure") is not None for case in cases),
        "errors": sum(case.find("error") is not None for case in cases),
        "skipped": sum(case.find("skipped") is not None for case in cases),
    }


def run_tests(
    source: Path,
    output: Path,
    name: str,
    tests: tuple[str, ...],
    timeout: int,
    original_hashes: dict[str, str],
) -> dict[str, object]:
    xml = output / f"{name}.xml"
    log = output / f"{name}.log"
    hashes = {path: sha256((source / path).read_bytes()).hexdigest() for path in original_hashes}
    env = dict(os.environ, PYTHONPATH=str(source), PYTHONDONTWRITEBYTECODE="1")
    command = [
        sys.executable,
        "-B",
        "-c",
        WORKER,
        str(source),
        json.dumps(hashes),
        "-q",
        "-x",
        "--tb=short",
        "--hypothesis-profile=semantic-mutation",
        "-p",
        "no:cacheprovider",
        f"--junitxml={xml}",
        *tests,
    ]
    start = time.monotonic()
    result: dict[str, object] = {
        "name": name,
        "selectors": list(tests),
        "log": log.name,
        "source_sha256": hashes,
    }
    with log.open("w", encoding="utf-8") as handle:
        try:
            process = subprocess.run(
                command,
                cwd=ROOT,
                env=env,
                stdout=handle,
                stderr=subprocess.STDOUT,
                timeout=timeout,
                check=False,
            )
        except subprocess.TimeoutExpired:
            result.update(status="timeout", duration_seconds=round(time.monotonic() - start, 3))
            return result

    result.update(
        exit_code=process.returncode,
        duration_seconds=round(time.monotonic() - start, 3),
    )
    try:
        counts = junit_counts(xml)
    except (OSError, ET.ParseError):
        result["status"] = "error"
        return result

    result.update(counts)
    if counts["tests"] == 0 or counts["errors"] or counts["skipped"]:
        status = "error"
    elif process.returncode == 0 and counts["failures"] == 0:
        status = "passed" if name == "baseline" else "survived"
    elif process.returncode == 1 and counts["failures"] > 0:
        status = "failed" if name == "baseline" else "killed"
    else:
        status = "error"
    result["status"] = status
    return result


def run_campaign(output: Path, timeout: int) -> int:
    # Preflight every replacement and test selector before creating artifacts.
    real_source = ROOT / "src"
    for mutation in MUTATIONS:
        prepare(real_source, mutation)
        for selector in mutation.tests:
            file_name, test_name = selector.split("::", 1)
            tree = ast.parse((ROOT / file_name).read_text(encoding="utf-8"))
            if not any(
                isinstance(node, ast.FunctionDef) and node.name == test_name for node in tree.body
            ):
                raise ValueError(f"unknown test selector: {selector}")

    output.mkdir(parents=True, exist_ok=False)
    originals = {
        mutation.path: sha256((real_source / mutation.path).read_bytes()).hexdigest()
        for mutation in MUTATIONS
    }
    report: dict[str, object] = {
        "scope": "curated profiling SQL and validator mutations",
        "python": sys.version,
        "source_sha256": originals,
        "planned_mutations": len(MUTATIONS),
    }
    results: list[dict[str, object]] = []
    report["mutations"] = results

    def save_report() -> None:
        report["counts"] = dict(Counter(str(result["status"]) for result in results))
        path = output / "report.json"
        path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    with tempfile.TemporaryDirectory(prefix="mercatura-semantic-mutation-") as directory:
        shadow = Path(directory) / "src"
        shutil.copytree(real_source, shadow, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        selectors = tuple(dict.fromkeys(test for mutation in MUTATIONS for test in mutation.tests))
        print(f"Baseline: {len(selectors)} test selectors", flush=True)
        baseline = run_tests(shadow, output, "baseline", selectors, timeout, originals)
        report["baseline"] = baseline
        save_report()
        if baseline["status"] != "passed":
            print(f"Baseline did not pass: {baseline['status']}. See baseline.log.")
            return 2

        for mutation in MUTATIONS:
            original, changed = prepare(shadow, mutation)
            target = shadow / mutation.path
            patch = "".join(
                difflib.unified_diff(
                    original.splitlines(keepends=True),
                    changed.splitlines(keepends=True),
                    fromfile=f"a/{mutation.path}",
                    tofile=f"b/{mutation.path}",
                )
            )
            (output / f"{mutation.name}.diff").write_text(patch, encoding="utf-8")
            print(f"Running {mutation.name} ...", flush=True)
            original_bytes = target.read_bytes()
            try:
                target.write_text(changed, encoding="utf-8")
                result = run_tests(
                    shadow, output, mutation.name, mutation.tests, timeout, originals
                )
                result.update(category=mutation.category, path=mutation.path)
                results.append(result)
                print(f"  {result['status']} ({result['duration_seconds']}s)", flush=True)
                save_report()
            finally:
                target.write_bytes(original_bytes)

    unchanged = all(
        sha256((real_source / path).read_bytes()).hexdigest() == digest
        for path, digest in originals.items()
    )
    report["original_sources_unchanged"] = unchanged
    save_report()
    print(json.dumps(report["counts"], indent=2))
    print(f"Report: {output / 'report.json'}")
    if not unchanged or any(result["status"] in ("error", "timeout") for result in results):
        return 2
    return 0 if all(result["status"] == "killed" for result in results) else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--list", action="store_true", help="list the planned mutations")
    parser.add_argument(
        "--output",
        type=Path,
        default=ROOT / "artifacts" / "mutation" / "h4d2",
        help="new directory for logs, diffs and report.json",
    )
    parser.add_argument("--timeout", type=int, default=180, help="seconds per test subprocess")
    args = parser.parse_args()
    if args.timeout <= 0:
        parser.error("--timeout must be positive")
    if args.list:
        for mutation in MUTATIONS:
            print(f"{mutation.category:9} {mutation.name}")
        return 0
    return run_campaign(args.output.resolve(), args.timeout)


if __name__ == "__main__":
    raise SystemExit(main())
