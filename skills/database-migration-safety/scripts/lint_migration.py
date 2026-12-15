#!/usr/bin/env python3
"""Zero-dependency static safety linter for SQL and ORM database migrations.

Usage:
    python lint_migration.py <file_or_directory> [--engine postgres|mysql|generic]

Prints a JSON report of findings to stdout.
Exit codes:
    0 - no high-severity findings
    2 - one or more high-severity findings detected
    1 - invalid input path
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

MIGRATION_EXTENSIONS = {".sql", ".py", ".ts", ".js", ".mjs", ".cjs", ".rb"}
SKIP_DIRS = {
    ".git",
    "node_modules",
    ".next",
    "dist",
    "build",
    "__pycache__",
    "venv",
    ".venv",
}


@dataclass(frozen=True)
class Finding:
    file: str
    line: int
    rule: str
    severity: str
    message: str
    recommendation: str
    snippet: str


def strip_sql_comments(text: str) -> str:
    """Replace SQL comments with spaces while preserving newlines for exact line numbers."""
    # Block comments /* ... */
    def _blank_block(match: re.Match[str]) -> str:
        return "".join("\n" if ch == "\n" else " " for ch in match.group(0))

    no_block = re.sub(r"/\*.*?\*/", _blank_block, text, flags=re.DOTALL)
    # Single-line -- comments (keep directive comments out of SQL execution checks)
    return re.sub(r"--[^\n]*", lambda m: " " * len(m.group(0)), no_block)


def _line_number_at(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


def _snippet_at(raw_lines: list[str], line_num: int) -> str:
    if 1 <= line_num <= len(raw_lines):
        return raw_lines[line_num - 1].strip()[:140]
    return ""


def lint_sql_content(text: str, file_label: str, engine: str = "generic") -> list[Finding]:
    findings: list[Finding] = []
    raw_lines = text.splitlines()
    cleaned = strip_sql_comments(text)

    # Split statements on semicolons while tracking start offsets
    stmt_re = re.compile(r"[^;]+", re.DOTALL)
    for match in stmt_re.finditer(cleaned):
        stmt = match.group(0)
        if not stmt.strip():
            continue
        base_offset = match.start()
        # Find first non-whitespace char for accurate line number
        lead_ws = len(stmt) - len(stmt.lstrip())
        line_num = _line_number_at(cleaned, base_offset + lead_ws)
        snippet = _snippet_at(raw_lines, line_num)

        # 1. Irreversible DROP TABLE / DROP COLUMN / TRUNCATE
        if re.search(r"(?i)\b(?:DROP\s+(?:TABLE|COLUMN)|TRUNCATE\s+TABLE)\b", stmt):
            findings.append(
                Finding(
                    file=file_label,
                    line=line_num,
                    rule="drop-table-or-column",
                    severity="high",
                    message="Irreversible DROP TABLE / DROP COLUMN / TRUNCATE operation detected",
                    recommendation="Use two-phase expand/contract: stop reading/writing in app code first, deploy, then drop in a separate migration.",
                    snippet=snippet,
                )
            )

        # 2. ADD COLUMN ... NOT NULL without DEFAULT
        if re.search(r"(?i)\bALTER\s+TABLE\b", stmt) and re.search(
            r"(?i)\bADD\s+(?:COLUMN\s+)?[^\n,;]+\bNOT\s+NULL\b", stmt
        ):
            if not re.search(r"(?i)\bDEFAULT\b", stmt):
                findings.append(
                    Finding(
                        file=file_label,
                        line=line_num,
                        rule="not-null-without-default",
                        severity="high",
                        message="ALTER TABLE ADD COLUMN ... NOT NULL without DEFAULT fails on non-empty tables",
                        recommendation="Add the column nullable, backfill in batches, then add NOT NULL in a follow-up migration.",
                        snippet=snippet,
                    )
                )

        # 3. Direct SET NOT NULL
        if re.search(r"(?i)\bALTER\s+TABLE\b", stmt) and re.search(
            r"(?i)\bSET\s+NOT\s+NULL\b", stmt
        ):
            findings.append(
                Finding(
                    file=file_label,
                    line=line_num,
                    rule="set-not-null-direct",
                    severity="medium",
                    message="Direct SET NOT NULL scans and locks the table while validating existing rows",
                    recommendation="On Postgres, add CHECK (col IS NOT NULL) NOT VALID, run VALIDATE CONSTRAINT, then SET NOT NULL.",
                    snippet=snippet,
                )
            )

        # 4. CREATE INDEX without CONCURRENTLY (for postgres/generic)
        if re.search(r"(?i)\bCREATE\s+(?:UNIQUE\s+)?INDEX\b", stmt):
            if engine in ("postgres", "generic") and not re.search(
                r"(?i)\bCONCURRENTLY\b", stmt
            ):
                findings.append(
                    Finding(
                        file=file_label,
                        line=line_num,
                        rule="create-index-blocking",
                        severity="high",
                        message="CREATE INDEX without CONCURRENTLY blocks writes on PostgreSQL tables",
                        recommendation="Use CREATE [UNIQUE] INDEX CONCURRENTLY (outside a transaction block) on production tables.",
                        snippet=snippet,
                    )
                )

        # 5. RENAME COLUMN / RENAME TO
        if re.search(r"(?i)\bRENAME\s+(?:COLUMN|TO)\b", stmt):
            findings.append(
                Finding(
                    file=file_label,
                    line=line_num,
                    rule="rename-column-or-table",
                    severity="high",
                    message="In-place RENAME breaks running app instances during rolling deployments",
                    recommendation="Use expand/contract: add new column/table, dual-write, migrate readers, then drop old name later.",
                    snippet=snippet,
                )
            )

        # 6. ALTER COLUMN TYPE / MODIFY COLUMN (table rewrite risk)
        if re.search(
            r"(?i)\b(?:ALTER\s+(?:COLUMN\s+)?\S+\s+(?:SET\s+DATA\s+)?TYPE|MODIFY\s+(?:COLUMN\s+)?\S+)\b",
            stmt,
        ):
            findings.append(
                Finding(
                    file=file_label,
                    line=line_num,
                    rule="alter-column-type",
                    severity="medium",
                    message="Column type change can trigger a full table rewrite with an exclusive lock",
                    recommendation="Verify engine lock behavior for this exact type transition; for large tables, add a new column and backfill.",
                    snippet=snippet,
                )
            )

        # 7. Unbounded bulk UPDATE/DELETE in migration
        if re.search(r"(?i)^\s*(?:UPDATE\s+\S+\s+SET|DELETE\s+FROM\s+\S+)\b", stmt):
            if not re.search(r"(?i)\b(?:WHERE|LIMIT)\b", stmt):
                findings.append(
                    Finding(
                        file=file_label,
                        line=line_num,
                        rule="unbatched-bulk-dml",
                        severity="medium",
                        message="Unfiltered bulk UPDATE/DELETE inside a migration can lock rows and bloat WAL",
                        recommendation="Scope with WHERE or execute in small batches outside a single giant transaction.",
                        snippet=snippet,
                    )
                )

        # 8. Non-idempotent CREATE TABLE
        if re.search(r"(?i)\bCREATE\s+TABLE\b", stmt) and not re.search(
            r"(?i)\bIF\s+NOT\s+EXISTS\b", stmt
        ):
            findings.append(
                Finding(
                    file=file_label,
                    line=line_num,
                    rule="non-idempotent-ddl",
                    severity="low",
                    message="CREATE TABLE without IF NOT EXISTS may fail if re-run outside a migration tracker",
                    recommendation="Ensure a migration tracker owns this file or guard raw scripts with IF NOT EXISTS.",
                    snippet=snippet,
                )
            )

    # 9. Check for Up marker without Down marker in raw SQL migration
    has_up = bool(re.search(r"(?im)^--\s*(?:\+goose\s+Up|migrate:up|up\b)", text))
    has_down = bool(re.search(r"(?im)^--\s*(?:\+goose\s+Down|migrate:down|down\b)", text))
    if has_up and not has_down:
        findings.append(
            Finding(
                file=file_label,
                line=1,
                rule="missing-down-migration",
                severity="low",
                message="SQL migration defines an Up section without a corresponding Down/rollback section",
                recommendation="Add and test a matching Down section or document why rollback requires a forward-fix.",
                snippet="-- Up section without Down",
            )
        )

    return findings


def lint_orm_content(text: str, file_label: str) -> list[Finding]:
    """Check Python/JS/TS/Ruby ORM migrations (Alembic, Django, TypeORM, Knex, Rails)."""
    findings: list[Finding] = []
    lines = text.splitlines()

    orm_patterns: tuple[tuple[str, str, re.Pattern[str], str, str], ...] = (
        (
            "orm-drop-table-or-column",
            "high",
            re.compile(
                r"\b(?:op\.drop_column|op\.drop_table|remove_column|drop_table|dropColumn|dropTable|RemoveField|DeleteModel)\s*\("
            ),
            "Irreversible ORM drop/remove operation detected",
            "Deploy application code that stops reading/writing the target first, then drop in a subsequent migration.",
        ),
        (
            "orm-rename-operation",
            "high",
            re.compile(
                r"\b(?:rename_column|rename_table|renameColumn|renameTable|RenameField|RenameModel)\s*\("
            ),
            "ORM rename operation breaks older running app versions during rolling deploys",
            "Use expand/contract: add new column/field, dual-write, migrate readers, then remove the old one.",
        ),
        (
            "orm-non-nullable-without-default",
            "high",
            re.compile(r"\bop\.add_column\s*\(.*nullable\s*=\s*False"),
            "Alembic add_column with nullable=False may fail on non-empty tables without server_default",
            "Provide server_default or add nullable=True first, backfill, then tighten constraint.",
        ),
    )

    for idx, line in enumerate(lines, start=1):
        stripped = line.strip()
        if stripped.startswith("#") or stripped.startswith("//"):
            continue
        for rule_id, severity, pattern, msg, rec in orm_patterns:
            if pattern.search(line):
                if rule_id == "orm-non-nullable-without-default" and "server_default" in line:
                    continue
                findings.append(
                    Finding(
                        file=file_label,
                        line=idx,
                        rule=rule_id,
                        severity=severity,
                        message=msg,
                        recommendation=rec,
                        snippet=stripped[:140],
                    )
                )

    # Check empty Python Alembic downgrade()
    if re.search(r"(?m)^def\s+upgrade\s*\(", text) and re.search(
        r"(?ms)^def\s+downgrade\s*\([^)]*\)\s*(?:->\s*None)?:\s*\n\s+pass\b", text
    ):
        findings.append(
            Finding(
                file=file_label,
                line=1,
                rule="empty-downgrade",
                severity="low",
                message="Alembic downgrade() is a no-op (pass)",
                recommendation="Implement a real downgrade path or document the forward-fix rollback strategy.",
                snippet="def downgrade(): pass",
            )
        )

    return findings


def collect_files(target: Path) -> list[Path]:
    if target.is_file():
        return [target]
    files: list[Path] = []
    for root, dirs, filenames in os.walk(target):
        dirs[:] = [d for d in sorted(dirs) if d not in SKIP_DIRS]
        for name in sorted(filenames):
            path = Path(root) / name
            if path.suffix.lower() in MIGRATION_EXTENSIONS:
                files.append(path)
    return files


def lint_target(target: Path, engine: str = "generic") -> dict:
    if not target.exists():
        return {"error": f"Path not found: {target}"}

    files = collect_files(target)
    all_findings: list[Finding] = []

    for path in files:
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        label = str(path)
        if path.suffix.lower() == ".sql":
            all_findings.extend(lint_sql_content(text, label, engine=engine))
        else:
            all_findings.extend(lint_orm_content(text, label))

    severity_rank = {"high": 0, "medium": 1, "low": 2}
    all_findings.sort(key=lambda f: (severity_rank.get(f.severity, 9), f.file, f.line))

    high_count = sum(1 for f in all_findings if f.severity == "high")
    return {
        "target": str(target),
        "engine": engine,
        "filesScanned": len(files),
        "findingsCount": len(all_findings),
        "highCount": high_count,
        "findings": [asdict(f) for f in all_findings],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Static safety linter for SQL and ORM database migrations."
    )
    parser.add_argument("target", type=Path, help="Migration file or directory to scan")
    parser.add_argument(
        "--engine",
        choices=("postgres", "mysql", "generic"),
        default="generic",
        help="Target database engine (default: generic)",
    )
    args = parser.parse_args(argv)

    report = lint_target(args.target, engine=args.engine)
    print(json.dumps(report, indent=2))
    if "error" in report:
        return 1
    return 2 if report["highCount"] > 0 else 0


if __name__ == "__main__":
    raise SystemExit(main())
