#!/usr/bin/env python3
"""Static SQL lint for the common performance anti-patterns that are
visible from the query text alone, without needing a live database
connection or EXPLAIN ANALYZE. This is the CHEAP tier of the skill's
depth ladder — it catches obvious issues instantly; the EXPENSIVE tier
(real EXPLAIN ANALYZE) is still needed to confirm an index is actually
missing vs. just unused by this specific query shape, and to catch
issues invisible from text alone (stale statistics, actual row counts).

Usage:
    python static_lint.py <query.sql>
    python static_lint.py --query "SELECT * FROM orders WHERE ..."

Output: JSON report on stdout listing each finding with severity and
line. Exit 0 always (this is advisory, not pass/fail) unless the input
itself can't be read.
"""
import argparse
import json
import re
import sys
from pathlib import Path


def find_findings(sql: str) -> list[dict]:
    findings = []
    lines = sql.splitlines()

    def flag(line_no, severity, rule, detail):
        findings.append({"line": line_no, "severity": severity, "rule": rule, "detail": detail})

    for i, line in enumerate(lines, start=1):
        stripped = line.strip()
        upper = stripped.upper()

        if re.search(r"\bSELECT\s+\*", upper):
            flag(i, "medium", "select-star",
                 "SELECT * fetches every column, including large/unused ones — list only needed columns")

        if re.search(r"\bLIKE\s+'%", stripped, re.IGNORECASE):
            flag(i, "high", "leading-wildcard-like",
                 "LIKE with a leading '%' cannot use a standard B-tree index — the engine must scan every row")

        # Function wrapped around a column in a WHERE/JOIN — breaks index usage
        # on that column (e.g. WHERE LOWER(email) = ...). Heuristic: a known
        # function name immediately followed by '(' inside a WHERE clause.
        where_match = re.search(r"\bWHERE\b(.*)", upper)
        if where_match:
            where_clause = where_match.group(1)
            for func in ("LOWER(", "UPPER(", "DATE(", "CAST(", "SUBSTR(", "TRIM(", "COALESCE("):
                if func in where_clause:
                    flag(i, "high", "function-wrapped-column",
                         f"{func.rstrip('(')}(...) in WHERE likely wraps an indexed column — a plain index on that column can't be used unless it's a matching functional/expression index")
                    break

        if re.search(r"\bWHERE\b", upper) is None and re.search(r"\bSELECT\b", upper) and re.search(r"\bFROM\b", upper) and "WHERE" not in upper and "LIMIT" not in upper and ";" in stripped:
            # Only flag on the line that looks like a complete/terminated statement with no WHERE and no LIMIT.
            flag(i, "high", "unbounded-select",
                 "SELECT with no WHERE and no LIMIT — will fetch the entire table; fine for a small lookup table, dangerous for anything that grows")

        if re.search(r"\bDELETE\s+FROM\b", upper) and "WHERE" not in upper:
            flag(i, "critical", "delete-without-where",
                 "DELETE FROM with no WHERE clause deletes every row in the table")

        if re.search(r"\bUPDATE\b", upper) and "WHERE" not in upper and "SET" in upper:
            flag(i, "critical", "update-without-where",
                 "UPDATE with no WHERE clause updates every row in the table")

        if re.search(r"!=\s*NULL|=\s*NULL", upper):
            flag(i, "high", "null-equality-comparison",
                 "= NULL / != NULL never matches anything in standard SQL (NULL is never equal to anything, including itself) — use IS NULL / IS NOT NULL")

        or_in_where = re.search(r"\bWHERE\b.*\bOR\b", upper)
        if or_in_where and re.search(r"\bOR\b.*\bOR\b.*\bOR\b", upper):
            flag(i, "low", "many-or-conditions",
                 "3+ OR conditions in WHERE — consider whether an IN (...) list or a rewrite would let the planner use an index more effectively")

    return findings


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", nargs="?", type=Path)
    parser.add_argument("--query")
    args = parser.parse_args()

    if args.query:
        sql = args.query
        source = "<inline>"
    elif args.path:
        if not args.path.exists():
            print(json.dumps({"error": f"file not found: {args.path}"}))
            return 1
        sql = args.path.read_text(encoding="utf-8")
        source = str(args.path)
    else:
        print(json.dumps({"error": "provide a file path or --query"}))
        return 1

    findings = find_findings(sql)
    severity_order = {"critical": 0, "high": 1, "medium": 2, "low": 3}
    findings.sort(key=lambda f: severity_order.get(f["severity"], 4))

    print(json.dumps({"source": source, "finding_count": len(findings), "findings": findings}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
