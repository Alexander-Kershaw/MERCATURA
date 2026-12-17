import json
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

ROOT = Path(__file__).resolve().parents[3]
GATE = ROOT / "scripts" / "check_quality_evidence.py"
GROUPS = ("discovery", "profiling", "platform", "source")


class TestQualityEvidence(TestCase):
    def setUp(self) -> None:
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.source = self.root / "src" / "mercatura"
        self.report_path = self.root / "report.json"

    def coverage(self) -> dict:
        files = {}
        for group in GROUPS:
            relative = f"src/mercatura/{group}/example.py"
            path = self.root / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("# synthetic inventory fixture\n", encoding="utf-8")
            files[relative] = {
                "summary": {
                    "covered_lines": 100,
                    "num_statements": 100,
                    "covered_branches": 100,
                    "num_branches": 100,
                }
            }
        return {
            "meta": {"branch_coverage": True},
            "files": files,
            "totals": {
                key: sum(file["summary"][key] for file in files.values())
                for key in next(iter(files.values()))["summary"]
            },
        }

    def mutation(self) -> dict[str, int]:
        return {
            "total": 296,
            "killed": 286,
            "survived": 10,
            "no_tests": 0,
            "skipped": 0,
            "suspicious": 0,
            "timeout": 0,
            "check_was_interrupted_by_user": 0,
            "segfault": 0,
        }

    def run_gate(self, kind: str, report: dict) -> subprocess.CompletedProcess[str]:
        self.report_path.write_text(json.dumps(report), encoding="utf-8")
        return subprocess.run(
            [
                sys.executable,
                str(GATE),
                kind,
                str(self.report_path),
                "--source-root",
                str(self.source),
            ],
            capture_output=True,
            text=True,
            check=False,
        )

    def test_coverage_passes_with_complete_evidence(self) -> None:
        result = self.run_gate("coverage", self.coverage())
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_group_statement_floor_is_independent_of_overall(self) -> None:
        report = self.coverage()
        report["files"]["src/mercatura/profiling/example.py"]["summary"]["covered_lines"] = 97
        report["totals"]["covered_lines"] -= 3
        result = self.run_gate("coverage", report)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("profiling statement coverage below 98%", result.stderr)

    def test_branch_floor_is_independent_of_statement_coverage(self) -> None:
        report = self.coverage()
        report["files"]["src/mercatura/profiling/example.py"]["summary"]["covered_branches"] = 94
        report["totals"]["covered_branches"] -= 6
        result = self.run_gate("coverage", report)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("profiling branch coverage below 95%", result.stderr)

    def test_missing_source_file_fails(self) -> None:
        report = self.coverage()
        (self.source / "profiling" / "untested.py").write_text("x = 1\n", encoding="utf-8")
        result = self.run_gate("coverage", report)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("untested.py", result.stderr)

    def test_disabled_branch_coverage_fails(self) -> None:
        report = self.coverage()
        report["meta"]["branch_coverage"] = False
        self.assertNotEqual(self.run_gate("coverage", report).returncode, 0)

    def test_inconsistent_totals_fail(self) -> None:
        report = self.coverage()
        report["totals"]["covered_lines"] -= 1
        self.assertNotEqual(self.run_gate("coverage", report).returncode, 0)

    def test_malformed_count_fails(self) -> None:
        report = self.coverage()
        report["files"]["src/mercatura/profiling/example.py"]["summary"]["covered_lines"] = True
        self.assertNotEqual(self.run_gate("coverage", report).returncode, 0)

    def test_mutation_passes_at_measured_baseline(self) -> None:
        result = self.run_gate("mutation", self.mutation())
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_mutation_below_floor_fails(self) -> None:
        report = self.mutation() | {"killed": 280, "survived": 16}
        result = self.run_gate("mutation", report)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("raw mutation score below 95%", result.stderr)

    def test_incomplete_mutation_campaign_fails(self) -> None:
        report = self.mutation() | {"no_tests": 1, "killed": 285}
        self.assertNotEqual(self.run_gate("mutation", report).returncode, 0)

    def test_empty_mutation_campaign_fails(self) -> None:
        report = self.mutation() | {"total": 0, "killed": 0, "survived": 0}
        self.assertNotEqual(self.run_gate("mutation", report).returncode, 0)
