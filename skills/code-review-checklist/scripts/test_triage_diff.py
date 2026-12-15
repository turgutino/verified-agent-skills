#!/usr/bin/env python3
"""Unit tests for triage_diff.py."""

from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path

from triage_diff import FileChange, main, parse_numstat, triage_changes


class TestTriageDiff(unittest.TestCase):
    def test_parse_numstat_handles_text_and_binary(self) -> None:
        raw = "12\t4\tsrc/auth/login.ts\n-\t-\tassets/logo.png\n"
        changes = parse_numstat(raw)
        self.assertEqual(len(changes), 2)
        self.assertEqual(changes[0], FileChange("src/auth/login.ts", 12, 4, False))
        self.assertEqual(changes[1], FileChange("assets/logo.png", 0, 0, True))

    def test_triage_ranks_sensitive_files_and_flags_missing_tests(self) -> None:
        changes = [
            FileChange("README.md", 10, 2),
            FileChange("src/auth/middleware.ts", 45, 5),
            FileChange("migrations/004_users.sql", 20, 0),
            FileChange("package.json", 3, 1),
        ]
        report = triage_changes(changes)
        self.assertEqual(report["highRiskCount"], 2)
        self.assertEqual(report["mediumRiskCount"], 1)
        self.assertEqual(
            report["recommendedHandoffs"],
            [
                "auth-authorization-review",
                "database-migration-safety",
                "dependency-vulnerability-scan",
            ],
        )
        self.assertEqual(len(report["warnings"]), 1)
        self.assertEqual(report["warnings"][0]["code"], "missing-test-changes")
        self.assertEqual(report["files"][0]["risk"], "high")

    def test_triage_clears_warning_when_test_file_present(self) -> None:
        changes = [
            FileChange("src/utils/calc.ts", 30, 5),
            FileChange("src/utils/calc.test.ts", 50, 0),
        ]
        report = triage_changes(changes)
        self.assertEqual(report["warnings"], [])
        self.assertEqual(report["testFilesCount"], 1)

    def test_cli_on_temp_git_repo(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
            subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=repo, check=True)
            subprocess.run(["git", "config", "user.name", "Test User"], cwd=repo, check=True)
            target = repo / "auth.py"
            target.write_text("def login():\n    return True\n", encoding="utf-8")
            subprocess.run(["git", "add", "auth.py"], cwd=repo, check=True)
            subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=repo, check=True)
            target.write_text("def login():\n    return False\n", encoding="utf-8")

            exit_code = main(["--repo", str(repo)])
            self.assertEqual(exit_code, 0)


if __name__ == "__main__":
    unittest.main()
