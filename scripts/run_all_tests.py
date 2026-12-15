#!/usr/bin/env python3
"""Unified test & metadata verification runner for all Verified Agent Skills.

Usage:
    python scripts/run_all_tests.py [--json] [--strict-deps]

Runs every Python test file (with PYTHONDONTWRITEBYTECODE=1 so no __pycache__ is left behind)
and every Node.js test (*.test.mjs) across skills/*/scripts/, plus validates SKILL.md frontmatter.
Exits 0 if all runnable suites and metadata checks pass, 1 otherwise.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKILLS_DIR = ROOT / "skills"
OPTIONAL_DEPS = {"fitz", "docx", "reportlab", "openpyxl", "pypdf", "pdfplumber"}


def check_frontmatter(skill_dir: Path) -> list[str]:
    skill_md = skill_dir / "SKILL.md"
    if not skill_md.is_file():
        return ["missing SKILL.md"]
    text = skill_md.read_text(encoding="utf-8", errors="replace")
    match = re.match(r"^---\r?\n(.*?)\r?\n---", text, flags=re.DOTALL)
    if not match:
        return ["missing YAML frontmatter"]
    fm = match.group(1)
    errors: list[str] = []
    for field in ("name", "version", "description"):
        if not re.search(rf"(?m)^{field}:\s*\S+", fm):
            errors.append(f"missing frontmatter field: {field}")
    return errors


def discover_test_files(scripts_dir: Path) -> list[Path]:
    if not scripts_dir.is_dir():
        return []
    py_candidates = sorted(scripts_dir.glob("test_*.py"))
    # Exclude tool scripts that happen to start with test_ (e.g. test_regex.py when test_test_regex.py exists)
    names = {p.name for p in py_candidates}
    py_tests = [p for p in py_candidates if f"test_{p.name}" not in names]
    mjs_tests = sorted(scripts_dir.glob("*.test.mjs"))
    return py_tests + mjs_tests


def run_test_file(test_file: Path, env: dict[str, str]) -> dict:
    start = time.monotonic()
    if test_file.suffix == ".py":
        cmd = [sys.executable, "-B", str(test_file)]
        timeout_sec = 90
    elif test_file.name.endswith(".test.mjs"):
        cmd = ["node", "--test", str(test_file)]
        timeout_sec = 180
    else:
        return {"file": str(test_file), "status": "skipped", "durationSec": 0.0}

    try:
        proc = subprocess.run(
            cmd,
            cwd=str(test_file.parent),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_sec,
            check=False,
        )
        duration = round(time.monotonic() - start, 2)
        output = (proc.stdout + "\n" + proc.stderr).strip()
        if proc.returncode == 0:
            status = "passed"
            missing_dep = None
        else:
            dep_match = re.search(r"ModuleNotFoundError:\s+No module named '([^']+)'", output)
            if dep_match and dep_match.group(1).split(".")[0] in OPTIONAL_DEPS:
                status = "skipped_dep"
                missing_dep = dep_match.group(1)
            else:
                status = "failed"
                missing_dep = None
        return {
            "file": str(test_file.relative_to(ROOT)).replace("\\", "/"),
            "status": status,
            "missingDep": missing_dep,
            "exitCode": proc.returncode,
            "durationSec": duration,
            "outputTail": output[-800:] if status == "failed" else "",
        }
    except Exception as exc:
        return {
            "file": str(test_file.relative_to(ROOT)).replace("\\", "/"),
            "status": "failed",
            "missingDep": None,
            "exitCode": -1,
            "durationSec": round(time.monotonic() - start, 2),
            "outputTail": str(exc),
        }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Verify all skill suites.")
    parser.add_argument("--json", action="store_true", help="Print JSON summary instead of table")
    parser.add_argument(
        "--strict-deps",
        action="store_true",
        help="Fail when optional third-party Python libraries (fitz, docx, reportlab) are missing",
    )
    args = parser.parse_args(argv)

    if not SKILLS_DIR.is_dir():
        print(f"Skills directory not found: {SKILLS_DIR}", file=sys.stderr)
        return 1

    env = os.environ.copy()
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"

    skill_dirs = sorted(p for p in SKILLS_DIR.iterdir() if p.is_dir())
    results: list[dict] = []
    all_ok = True

    for skill_dir in skill_dirs:
        fm_errors = check_frontmatter(skill_dir)
        test_files = discover_test_files(skill_dir / "scripts")
        suite_runs = [run_test_file(tf, env) for tf in test_files]

        has_fail = any(r["status"] == "failed" for r in suite_runs)
        has_dep_skip = any(r["status"] == "skipped_dep" for r in suite_runs)
        if fm_errors or not suite_runs or has_fail or (args.strict_deps and has_dep_skip):
            skill_status = "FAIL"
            all_ok = False
        elif has_dep_skip:
            skill_status = "SKIP_DEP"
        else:
            skill_status = "PASS"

        results.append(
            {
                "skill": skill_dir.name,
                "status": skill_status,
                "frontmatterErrors": fm_errors,
                "testFiles": len(suite_runs),
                "runs": suite_runs,
            }
        )

    summary = {
        "skillsTotal": len(results),
        "skillsPassed": sum(1 for r in results if r["status"] == "PASS"),
        "skillsSkippedDep": sum(1 for r in results if r["status"] == "SKIP_DEP"),
        "skillsFailed": sum(1 for r in results if r["status"] == "FAIL"),
        "testFilesTotal": sum(r["testFiles"] for r in results),
        "allOk": all_ok,
        "results": results,
    }

    if args.json:
        print(json.dumps(summary, indent=2))
    else:
        print(
            f"Verified Agent Skills Verification: "
            f"{summary['skillsPassed']} PASS, {summary['skillsSkippedDep']} SKIP_DEP, {summary['skillsFailed']} FAIL "
            f"(total {summary['skillsTotal']} skills, {summary['testFilesTotal']} suites)"
        )
        print("-" * 78)
        for r in results:
            dur = sum(run["durationSec"] for run in r["runs"])
            deps = sorted({run["missingDep"] for run in r["runs"] if run.get("missingDep")})
            extra = f" [missing optional: {', '.join(deps)}]" if deps else ""
            print(f"  [{r['status']:<8}] {r['skill']:<30} ({r['testFiles']} suite(s), {dur:.2f}s){extra}")
            for err in r["frontmatterErrors"]:
                print(f"             metadata error: {err}")
            for run in r["runs"]:
                if run["status"] == "failed":
                    print(f"             FAILED {run['file']} (exit {run['exitCode']}):")
                    for line in run["outputTail"].splitlines()[-10:]:
                        print(f"               {line}")
        print("-" * 78)
        print(f"Result: {'ALL OK' if all_ok else 'FAILED'}")

    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
