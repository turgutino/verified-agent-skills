#!/usr/bin/env python3
"""Static security scanner combining regex rules, Python AST analysis, Express/Next.js
route auth-gap heuristics, and an optional SAST bridge (semgrep / bandit).

Usage:
    python scan_auth_risks.py <file_or_directory> [--include-tests] [--max-findings 200] [--sast off|auto|semgrep|bandit]

Prints a JSON report of findings to stdout.
Exit codes:
    0 - clean scan (no high-severity findings)
    2 - high-severity findings exist
    1 - invalid input path
"""

from __future__ import annotations

import argparse
import ast
import json
import os
import re
import shutil
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path

CODE_EXTENSIONS = {".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".py", ".go"}
SKIP_DIRS = {
    ".git",
    "node_modules",
    ".next",
    "dist",
    "build",
    "out",
    "coverage",
    "venv",
    ".venv",
    "__pycache__",
    "vendor",
}
TEST_FILE_RE = re.compile(
    r"(?:^|[\\/])(?:__tests__|tests?|fixtures?)(?:[\\/]|$)|\.(?:test|spec)\.[^.]+$|_test\.go$|^test_.*\.py$",
    re.IGNORECASE,
)

PUBLIC_ROUTE_RE = re.compile(
    r"(?:^|/)(?:health|healthz|ready|ping|status|login|signin|sign-in|signup|sign-up|register|logout|public|docs|openapi|metrics|webhook)(?:/|$)",
    re.IGNORECASE,
)
AUTH_DECORATOR_KEYWORDS = (
    "auth",
    "login",
    "jwt",
    "token",
    "perm",
    "role",
    "admin",
    "guard",
    "protect",
    "session",
    "verified",
    "csrf",
)
ROUTE_DECORATOR_ATTRS = {"route", "get", "post", "put", "delete", "patch"}


@dataclass(frozen=True)
class Rule:
    id: str
    severity: str
    message: str
    pattern: re.Pattern[str]


RULES: tuple[Rule, ...] = (
    Rule(
        id="hardcoded-provider-key",
        severity="high",
        message="Possible hardcoded API key or private key literal",
        pattern=re.compile(
            r"(?:sk-[A-Za-z0-9]{20,}|ghp_[A-Za-z0-9]{30,}|AKIA[0-9A-Z]{16}|-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----)"
        ),
    ),
    Rule(
        id="hardcoded-secret-assignment",
        severity="high",
        message="Possible hardcoded secret/password/JWT key literal",
        pattern=re.compile(
            r"""(?i)\b(?:jwt_secret|api_secret|client_secret|db_password|admin_password|signing_key)\b\s*[:=]\s*["'][^"'\s]{8,}["']"""
        ),
    ),
    Rule(
        id="privilege-mass-assignment",
        severity="high",
        message="Privileged field (role/isAdmin/permissions) assigned directly from request input",
        pattern=re.compile(
            r"""(?i)\b(?:role|is_?admin|is_?superuser|permissions?)\b\s*[:=]\s*(?:req|request)\.(?:body|json|form|query|params)\b"""
        ),
    ),
    Rule(
        id="tls-verification-disabled",
        severity="high",
        message="TLS certificate verification disabled",
        pattern=re.compile(
            r"""(?:\brejectUnauthorized\s*:\s*false\b|\bverify\s*=\s*False\b|\bInsecureSkipVerify\s*:\s*true\b)"""
        ),
    ),
    Rule(
        id="sql-string-interpolation",
        severity="high",
        message="Possible SQL query built via string interpolation",
        pattern=re.compile(
            r"""(?i)(?:`[^`]*(?:SELECT|INSERT|UPDATE|DELETE)\b[^`]*\$\{|f["'][^"']*(?:SELECT|INSERT|UPDATE|DELETE)\b[^"']*\{)"""
        ),
    ),
    Rule(
        id="dangerous-code-execution",
        severity="medium",
        message="Dynamic code or shell execution; verify input is strictly trusted",
        pattern=re.compile(
            r"""(?:\beval\s*\(|\bnew\s+Function\s*\(|\bshell\s*=\s*True\b)"""
        ),
    ),
    Rule(
        id="raw-html-injection",
        severity="medium",
        message="Raw HTML injection sink; verify content is sanitized",
        pattern=re.compile(r"""(?:\bdangerouslySetInnerHTML\b|\.innerHTML\s*=)"""),
    ),
)


@dataclass
class Finding:
    file: str
    line: int
    rule: str
    severity: str
    message: str
    snippet: str
    source: str = "regex"


def is_test_path(path: Path) -> bool:
    return bool(TEST_FILE_RE.search(str(path)))


def iter_source_files(target: Path, include_tests: bool) -> list[Path]:
    if target.is_file():
        return [target] if target.suffix.lower() in CODE_EXTENSIONS else []
    files: list[Path] = []
    for root, dirs, filenames in os.walk(target):
        dirs[:] = [d for d in sorted(dirs) if d not in SKIP_DIRS]
        for filename in sorted(filenames):
            file_path = Path(root) / filename
            if file_path.suffix.lower() not in CODE_EXTENSIONS:
                continue
            if not include_tests and is_test_path(file_path):
                continue
            files.append(file_path)
    return files


def _expr_name(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        parent = _expr_name(node.value)
        return f"{parent}.{node.attr}" if parent else node.attr
    if isinstance(node, ast.Call):
        return _expr_name(node.func)
    return ""


def _decorator_mentions_auth(dec: ast.AST) -> bool:
    name = _expr_name(dec).lower()
    if any(kw in name for kw in AUTH_DECORATOR_KEYWORDS):
        return True
    if isinstance(dec, ast.Call):
        for kw in dec.keywords:
            if kw.arg == "dependencies":
                return True
    return False


def _func_has_fastapi_auth_dependency(func: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    all_defaults = list(func.args.defaults) + [d for d in func.args.kw_defaults if d is not None]
    for default in all_defaults:
        if isinstance(default, ast.Call) and _expr_name(default.func).endswith("Depends"):
            if default.args:
                dep_name = _expr_name(default.args[0]).lower()
                if any(kw in dep_name for kw in AUTH_DECORATOR_KEYWORDS + ("user", "current")):
                    return True
            else:
                return True
    return False


def scan_python_ast(file_path: Path, text: str) -> list[Finding]:
    """Zero-dependency Python AST analysis for route auth gaps and unsafe deserialization/shell."""
    try:
        tree = ast.parse(text, filename=str(file_path))
    except SyntaxError:
        return []

    raw_lines = text.splitlines()
    findings: list[Finding] = []

    def _snippet(line_no: int) -> str:
        return raw_lines[line_no - 1].strip()[:140] if 1 <= line_no <= len(raw_lines) else ""

    for node in ast.walk(tree):
        # 1. Flask / FastAPI route handlers without visible auth guard
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.decorator_list:
            route_path: str | None = None
            has_route_dec = False
            has_auth_dec = False
            for dec in node.decorator_list:
                if _decorator_mentions_auth(dec):
                    has_auth_dec = True
                if isinstance(dec, ast.Call) and isinstance(dec.func, ast.Attribute):
                    if dec.func.attr in ROUTE_DECORATOR_ATTRS:
                        has_route_dec = True
                        if dec.args and isinstance(dec.args[0], ast.Constant) and isinstance(dec.args[0].value, str):
                            route_path = dec.args[0].value

            if has_route_dec and not has_auth_dec and not _func_has_fastapi_auth_dependency(node):
                if route_path is None or not PUBLIC_ROUTE_RE.search(route_path):
                    findings.append(
                        Finding(
                            file=str(file_path),
                            line=node.lineno,
                            rule="python-route-missing-auth-guard",
                            severity="medium",
                            message=f"Route handler '{node.name}' ({route_path or 'dynamic path'}) has no visible auth decorator or Depends() guard",
                            snippet=_snippet(node.lineno),
                            source="ast",
                        )
                    )

        # 2. Unsafe deserialization (pickle.loads / yaml.load without SafeLoader / marshal.loads)
        if isinstance(node, ast.Call):
            call_name = _expr_name(node.func)
            if call_name in ("pickle.load", "pickle.loads", "marshal.loads", "marshal.load"):
                findings.append(
                    Finding(
                        file=str(file_path),
                        line=node.lineno,
                        rule="python-unsafe-deserialization",
                        severity="high",
                        message=f"Unsafe deserialization via {call_name} can execute arbitrary code on untrusted input",
                        snippet=_snippet(node.lineno),
                        source="ast",
                    )
                )
            elif call_name == "yaml.load":
                loader_kw = next((kw for kw in node.keywords if kw.arg == "Loader"), None)
                loader_name = _expr_name(loader_kw.value) if loader_kw else ""
                if "SafeLoader" not in loader_name and "BaseLoader" not in loader_name:
                    findings.append(
                        Finding(
                            file=str(file_path),
                            line=node.lineno,
                            rule="python-unsafe-yaml-load",
                            severity="high",
                            message="yaml.load() without SafeLoader/BaseLoader allows arbitrary Python object execution",
                            snippet=_snippet(node.lineno),
                            source="ast",
                        )
                    )
            elif call_name.startswith("subprocess."):
                shell_kw = next((kw for kw in node.keywords if kw.arg == "shell"), None)
                if shell_kw and isinstance(shell_kw.value, ast.Constant) and shell_kw.value.value is True:
                    # Higher severity when command argument is non-literal (variable / f-string)
                    is_literal_cmd = bool(
                        node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str)
                    )
                    if not is_literal_cmd:
                        findings.append(
                            Finding(
                                file=str(file_path),
                                line=node.lineno,
                                rule="python-subprocess-shell-injection",
                                severity="high",
                                message=f"{call_name}(..., shell=True) with dynamic command risks OS command injection",
                                snippet=_snippet(node.lineno),
                                source="ast",
                            )
                        )

    return findings


EXPRESS_WRITE_ROUTE_RE = re.compile(
    r"""\b(?:app|router)\.(post|put|patch|delete)\s*\(\s*["'`]([^"'`]+)["'`]\s*,\s*(?:async\s*)?\(\s*(?:req|request)\b"""
)
FILE_AUTH_MIDDLEWARE_RE = re.compile(
    r"""\b(?:app|router)\.use\s*\([^)]*(?:auth|jwt|session|passport|protect|verify|guard)""",
    re.IGNORECASE,
)


def scan_js_route_gaps(file_path: Path, text: str) -> list[Finding]:
    """Detect Express/Router write endpoints registered directly without inline or router-level auth middleware."""
    if FILE_AUTH_MIDDLEWARE_RE.search(text):
        return []
    findings: list[Finding] = []
    for line_no, raw_line in enumerate(text.splitlines(), start=1):
        stripped = raw_line.strip()
        if not stripped or stripped.startswith(("//", "*", "/*")):
            continue
        match = EXPRESS_WRITE_ROUTE_RE.search(raw_line)
        if match:
            method, route_path = match.group(1).upper(), match.group(2)
            if PUBLIC_ROUTE_RE.search(route_path):
                continue
            findings.append(
                Finding(
                    file=str(file_path),
                    line=line_no,
                    rule="express-route-missing-middleware",
                    severity="medium",
                    message=f"{method} '{route_path}' attaches handler directly with no inline or router.use() auth middleware",
                    snippet=stripped[:140],
                    source="route-heuristic",
                )
            )
    return findings


def run_optional_sast(target: Path, mode: str) -> tuple[list[Finding], list[str]]:
    """Optional bridge to semgrep or bandit if installed on PATH. Never fails if absent."""
    if mode == "off":
        return [], []

    engines_run: list[str] = []
    findings: list[Finding] = []

    want_semgrep = mode in ("auto", "semgrep")
    want_bandit = mode in ("auto", "bandit")

    if want_semgrep and shutil.which("semgrep"):
        engines_run.append("semgrep")
        try:
            proc = subprocess.run(
                [shutil.which("semgrep"), "--config", "auto", "--json", "--quiet", str(target)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=90,
                check=False,
            )
            if proc.stdout.strip():
                data = json.loads(proc.stdout)
                for item in data.get("results", []):
                    sev_raw = str(item.get("extra", {}).get("severity", "WARNING")).upper()
                    sev = "high" if sev_raw == "ERROR" else ("medium" if sev_raw == "WARNING" else "low")
                    findings.append(
                        Finding(
                            file=str(item.get("path", "")),
                            line=int(item.get("start", {}).get("line", 1)),
                            rule=f"semgrep:{item.get('check_id', 'unknown')}",
                            severity=sev,
                            message=str(item.get("extra", {}).get("message", "Semgrep finding"))[:200],
                            snippet=str(item.get("extra", {}).get("lines", "")).strip()[:140],
                            source="semgrep",
                        )
                    )
        except Exception:
            pass

    if want_bandit and shutil.which("bandit"):
        engines_run.append("bandit")
        try:
            proc = subprocess.run(
                [shutil.which("bandit"), "-r", "-f", "json", "-q", str(target)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=60,
                check=False,
            )
            if proc.stdout.strip():
                data = json.loads(proc.stdout)
                for item in data.get("results", []):
                    sev = str(item.get("issue_severity", "MEDIUM")).lower()
                    findings.append(
                        Finding(
                            file=str(item.get("filename", "")),
                            line=int(item.get("line_number", 1)),
                            rule=f"bandit:{item.get('test_id', 'unknown')}",
                            severity=sev if sev in ("high", "medium", "low") else "medium",
                            message=str(item.get("issue_text", "Bandit finding"))[:200],
                            snippet=str(item.get("code", "")).strip().splitlines()[0][:140]
                            if item.get("code")
                            else "",
                            source="bandit",
                        )
                    )
        except Exception:
            pass

    return findings, engines_run


def scan_path(
    target: Path,
    include_tests: bool = False,
    max_findings: int = 200,
    sast_mode: str = "off",
) -> dict:
    if not target.exists():
        return {"error": f"Path not found: {target}"}

    files = iter_source_files(target, include_tests=include_tests)
    findings: list[Finding] = []
    truncated = False

    def _add(item: Finding) -> bool:
        nonlocal truncated
        if len(findings) >= max_findings:
            truncated = True
            return False
        findings.append(item)
        return True

    for file_path in files:
        if truncated:
            break
        try:
            text = file_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue

        # 1. Regex pass across all supported languages
        for line_no, raw_line in enumerate(text.splitlines(), start=1):
            stripped = raw_line.strip()
            if not stripped or stripped.startswith(("//", "#", "*", "/*")):
                continue
            for rule in RULES:
                if rule.pattern.search(raw_line):
                    if not _add(
                        Finding(
                            file=str(file_path),
                            line=line_no,
                            rule=rule.id,
                            severity=rule.severity,
                            message=rule.message,
                            snippet=stripped[:140],
                            source="regex",
                        )
                    ):
                        break
            if truncated:
                break

        # 2. Structural AST pass for Python files
        if not truncated and file_path.suffix.lower() == ".py":
            for item in scan_python_ast(file_path, text):
                if not _add(item):
                    break

        # 3. Express/Router auth-gap heuristic for JS/TS files
        if not truncated and file_path.suffix.lower() in {".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs"}:
            for item in scan_js_route_gaps(file_path, text):
                if not _add(item):
                    break

    # 4. Optional external SAST bridge (semgrep / bandit)
    sast_findings, sast_engines = run_optional_sast(target, sast_mode)
    for item in sast_findings:
        if not _add(item):
            break

    high_count = sum(1 for f in findings if f.severity == "high")
    return {
        "target": str(target),
        "scannedFiles": len(files),
        "sastEngines": sast_engines,
        "findingCount": len(findings),
        "highSeverityCount": high_count,
        "truncated": truncated,
        "findings": [asdict(f) for f in findings],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Static security scanner (regex + Python AST + route heuristics + optional SAST)."
    )
    parser.add_argument("target", type=Path, help="File or directory to scan")
    parser.add_argument("--include-tests", action="store_true", help="Include test files in scan")
    parser.add_argument("--max-findings", type=int, default=200, help="Maximum findings to report")
    parser.add_argument(
        "--sast",
        choices=("off", "auto", "semgrep", "bandit"),
        default="off",
        help="Optional external SAST bridge (default: off)",
    )
    args = parser.parse_args(argv)

    report = scan_path(
        args.target,
        include_tests=args.include_tests,
        max_findings=args.max_findings,
        sast_mode=args.sast,
    )
    print(json.dumps(report, indent=2))
    if "error" in report:
        return 1
    return 2 if report["highSeverityCount"] > 0 else 0


if __name__ == "__main__":
    raise SystemExit(main())
