from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SOURCE_ROOT = ROOT / "src" / "mercatura"

COVERAGE_FLOORS = {
    "overall": (91, 81),
    "discovery": (96, 90),
    "profiling": (98, 95),
    "platform": (95, 85),
    "source": (90, 79),
}
MUTATION_FLOOR = 95
MUTATION_ANOMALIES = (
    "no_tests",
    "skipped",
    "suspicious",
    "timeout",
    "check_was_interrupted_by_user",
    "segfault",
)


class EvidenceError(ValueError):
    """Missing, malformed or insufficient verification evidence."""


def count(data: dict[str, Any], key: str) -> int:
    value = data.get(key)
    if type(value) is not int or value < 0:
        raise EvidenceError(f"invalid count: {key}={value!r}")
    return value


@dataclass(frozen=True)
class Counts:
    covered_lines: int
    num_statements: int
    covered_branches: int
    num_branches: int

    @classmethod
    def read(cls, summary: dict[str, Any]) -> Counts:
        result = cls(
            count(summary, "covered_lines"),
            count(summary, "num_statements"),
            count(summary, "covered_branches"),
            count(summary, "num_branches"),
        )
        if (
            result.covered_lines > result.num_statements
            or result.covered_branches > result.num_branches
        ):
            raise EvidenceError("covered count exceeds available opportunities")
        return result

    def __add__(self, other: Counts) -> Counts:
        return Counts(
            self.covered_lines + other.covered_lines,
            self.num_statements + other.num_statements,
            self.covered_branches + other.covered_branches,
            self.num_branches + other.num_branches,
        )


def sum_counts(values: list[Counts]) -> Counts:
    total = Counts(0, 0, 0, 0)
    for value in values:
        total += value
    return total


def check_ratio(
    label: str,
    covered: int,
    available: int,
    floor: int,
    violations: list[str],
) -> None:
    if available <= 0:
        raise EvidenceError(f"{label}: no measurement opportunities")
    percentage = 100 * covered / available
    print(f"{label}: {percentage:.2f}% ({covered}/{available}); minimum {floor}%")
    # Compare integer counts so that display rounding cannot affect the gate.
    if 100 * covered < floor * available:
        violations.append(f"{label} below {floor}% ({percentage:.2f}%)")


def check_coverage(report: dict[str, Any], source_root: Path) -> None:
    if report["meta"]["branch_coverage"] is not True:
        raise EvidenceError("branch coverage must be enabled")
    files = report["files"]
    if not isinstance(files, dict) or not files:
        raise EvidenceError("coverage report has no files")

    source_root = source_root.resolve()
    repo_root = source_root.parent.parent
    if not source_root.is_dir():
        raise EvidenceError(f"source directory does not exist: {source_root}")
    expected = {
        path.relative_to(repo_root).as_posix()
        for path in source_root.rglob("*.py")
        if path.is_file()
    }
    if not expected:
        raise EvidenceError("source inventory is empty")

    measured: dict[str, Counts] = {}
    for filename, record in files.items():
        path = Path(filename)
        if not path.is_absolute():
            path = repo_root / path
        relative = path.resolve().relative_to(repo_root).as_posix()
        if relative in measured:
            raise EvidenceError(f"duplicate coverage file: {relative}")
        measured[relative] = Counts.read(record["summary"])

    missing = sorted(expected - measured.keys())
    unexpected = sorted(measured.keys() - expected)
    if missing or unexpected:
        raise EvidenceError(
            f"coverage source inventory mismatch; missing={missing}; unexpected={unexpected}"
        )

    overall = sum_counts(list(measured.values()))
    if overall != Counts.read(report["totals"]):
        raise EvidenceError("coverage totals do not reconcile with file summaries")

    violations: list[str] = []
    for group, (line_floor, branch_floor) in COVERAGE_FLOORS.items():
        if group == "overall":
            totals = overall
        else:
            prefix = f"src/mercatura/{group}/"
            totals = sum_counts(
                [value for name, value in measured.items() if name.startswith(prefix)]
            )
        check_ratio(
            f"{group} statement coverage",
            totals.covered_lines,
            totals.num_statements,
            line_floor,
            violations,
        )
        check_ratio(
            f"{group} branch coverage",
            totals.covered_branches,
            totals.num_branches,
            branch_floor,
            violations,
        )
    if violations:
        raise EvidenceError("; ".join(violations))


def check_mutation(report: dict[str, Any]) -> None:
    total = count(report, "total")
    killed = count(report, "killed")
    survived = count(report, "survived")
    anomalies = {key: count(report, key) for key in MUTATION_ANOMALIES}
    if any(anomalies.values()):
        raise EvidenceError(f"incomplete or anomalous mutation results: {anomalies}")
    if total == 0 or killed + survived != total:
        raise EvidenceError("mutation counts do not reconcile or campaign is empty")
    violations: list[str] = []
    check_ratio("raw mutation score", killed, total, MUTATION_FLOOR, violations)
    if violations:
        raise EvidenceError("; ".join(violations))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kind", choices=("coverage", "mutation"))
    parser.add_argument("report", type=Path)
    parser.add_argument("--source-root", type=Path, default=SOURCE_ROOT)
    args = parser.parse_args()
    try:
        report = json.loads(args.report.read_text(encoding="utf-8"))
        if not isinstance(report, dict):
            raise EvidenceError("report must be a JSON object")
        if args.kind == "coverage":
            check_coverage(report, args.source_root)
        else:
            check_mutation(report)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        print(f"Quality gate failed: {error}", file=sys.stderr)
        return 1
    print("Quality gate passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
