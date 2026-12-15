#!/usr/bin/env python3
"""Zero-dependency git diff risk triage helper for disciplined code reviews.

Usage:
    python triage_diff.py [--repo <path>] [--base <ref>] [--staged]

Inspects changed files and line counts via `git diff --numstat`, ranks files by
review risk (auth/security, migrations/DB, CI/deploy, billing, large diffs),
flags missing test changes, and recommends specialist skill handoffs.
Prints a JSON report to stdout. Exits 0 on success, 1 on error.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path

SOURCE_EXTENSIONS = {
    ".ts",
    ".tsx",
    ".js",
    ".jsx",
    ".mjs",
    ".cjs",
    ".py",
    ".go",
    ".rs",
    ".java",
    ".kt",
    ".cs",
    ".rb",
    ".php",
}

TEST_FILE_RE = re.compile(
    r"(?:^|/)(?:__tests__|tests?|spec|e2e)(?:/|$)|\.(?:test|spec)\.[^.]+$|_test\.go$|(?:^|/)test_[^/]+\.py$",
    re.IGNORECASE,
)

HIGH_RISK_CATEGORIES: tuple[tuple[str, re.Pattern[str], str | None], ...] = (
    (
        "auth-security",
        re.compile(
            r"(?:^|/)(?:auth|login|session|token|jwt|oauth|permission|rbac|acl|security|crypto|secret|middleware)(?:[./_-]|$)",
            re.IGNORECASE,
        ),
        "auth-authorization-review",
    ),
    (
        "database-migration",
        re.compile(
            r"(?:^|/)(?:migrations?|migrate|alembic|prisma|schema)(?:/|$)|\.sql$",
            re.IGNORECASE,
        ),
        "database-migration-safety",
    ),
    (
        "ci-deploy-infra",
        re.compile(
            r"(?:^|/)(?:\.github/workflows/|dockerfile|docker-compose|terraform|k8s|helm|deploy/)",
            re.IGNORECASE,
        ),
        None,
    ),
    (
        "billing-payments",
        re.compile(
            r"(?:^|/)(?:billing|payment|stripe|checkout|invoice|subscription)(?:[./_-]|$)",
            re.IGNORECASE,
        ),
        None,
    ),
)

DEPENDENCY_MANIFEST_RE = re.compile(
    r"(?:^|/)(?:package\.json|package-lock\.json|pnpm-lock\.yaml|yarn\.lock|requirements[^/]*\.txt|pyproject\.toml|poetry\.lock|go\.mod|go\.sum|Cargo\.toml|Cargo\.lock)$",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class FileChange:
    path: str
    added: int
    deleted: int
    binary: bool = False


def parse_numstat(output: str) -> list[FileChange]:
    changes: list[FileChange] = []
    for raw_line in output.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        parts = line.split("\t", 2)
        if len(parts) != 3:
            continue
        add_s, del_s, path = parts
        normalized_path = path.replace("\\", "/")
        if add_s == "-" or del_s == "-":
            changes.append(FileChange(path=normalized_path, added=0, deleted=0, binary=True))
        else:
            changes.append(
                FileChange(
                    path=normalized_path,
                    added=int(add_s),
                    deleted=int(del_s),
                    binary=False,
                )
            )
    return changes


def triage_changes(changes: list[FileChange]) -> dict:
    ranked: list[dict] = []
    handoffs: set[str] = set()
    prod_source_files: list[str] = []
    test_files: list[str] = []

    for ch in changes:
        is_test = bool(TEST_FILE_RE.search(ch.path))
        ext = Path(ch.path).suffix.lower()
        if is_test:
            test_files.append(ch.path)
        elif ext in SOURCE_EXTENSIONS:
            prod_source_files.append(ch.path)

        reasons: list[str] = []
        risk = "low"

        if not is_test:
            for category, pattern, handoff in HIGH_RISK_CATEGORIES:
                if pattern.search(ch.path):
                    risk = "high"
                    reasons.append(f"sensitive-area:{category}")
                    if handoff:
                        handoffs.add(handoff)

        if DEPENDENCY_MANIFEST_RE.search(ch.path):
            if risk == "low":
                risk = "medium"
            reasons.append("dependency-manifest")
            handoffs.add("dependency-vulnerability-scan")

        churn = ch.added + ch.deleted
        if churn >= 200:
            if risk == "low":
                risk = "medium"
            reasons.append(f"large-diff:{churn}-lines")
        if ch.deleted >= 100:
            if risk == "low":
                risk = "medium"
            reasons.append(f"heavy-deletion:{ch.deleted}-lines")

        ranked.append(
            {
                **asdict(ch),
                "isTest": is_test,
                "risk": risk,
                "reasons": reasons,
            }
        )

    risk_order = {"high": 0, "medium": 1, "low": 2}
    ranked.sort(
        key=lambda item: (
            risk_order.get(item["risk"], 9),
            -(item["added"] + item["deleted"]),
            item["path"],
        )
    )

    warnings: list[dict] = []
    if prod_source_files and not test_files:
        warnings.append(
            {
                "code": "missing-test-changes",
                "severity": "warning",
                "message": f"{len(prod_source_files)} production source file(s) changed with 0 test files in diff",
                "files": prod_source_files[:10],
            }
        )

    return {
        "filesChanged": len(changes),
        "totalAdded": sum(c.added for c in changes),
        "totalDeleted": sum(c.deleted for c in changes),
        "highRiskCount": sum(1 for r in ranked if r["risk"] == "high"),
        "mediumRiskCount": sum(1 for r in ranked if r["risk"] == "medium"),
        "testFilesCount": len(test_files),
        "recommendedHandoffs": sorted(handoffs),
        "warnings": warnings,
        "files": ranked,
    }


def run_git_diff(repo: Path, base: str | None = None, staged: bool = False) -> tuple[str | None, str | None]:
    cmd = ["git", "-C", str(repo), "diff", "--numstat"]
    if staged:
        cmd.append("--cached")
    elif base:
        cmd.append(f"{base}...HEAD")

    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=15,
            check=False,
        )
    except OSError as exc:
        return None, f"Failed to execute git: {exc}"
    except subprocess.TimeoutExpired:
        return None, "git diff timed out after 15s"

    if proc.returncode != 0:
        err = proc.stderr.strip() or f"git diff exited with code {proc.returncode}"
        return None, err
    return proc.stdout, None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Rank git diff files by review risk and detect missing test coverage."
    )
    parser.add_argument("--repo", type=Path, default=Path("."), help="Git repository path")
    parser.add_argument("--base", type=str, default=None, help="Base git ref (runs <base>...HEAD)")
    parser.add_argument("--staged", action="store_true", help="Inspect staged (--cached) changes")
    args = parser.parse_args(argv)

    if not args.repo.exists():
        print(json.dumps({"error": f"Repository path not found: {args.repo}"}, indent=2))
        return 1

    output, err = run_git_diff(args.repo, base=args.base, staged=args.staged)
    if err is not None:
        print(json.dumps({"error": err}, indent=2))
        return 1

    changes = parse_numstat(output or "")
    report = triage_changes(changes)
    report["repo"] = str(args.repo)
    report["mode"] = "staged" if args.staged else (f"base:{args.base}" if args.base else "working-tree")
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
