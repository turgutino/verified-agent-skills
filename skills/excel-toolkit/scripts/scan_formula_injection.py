#!/usr/bin/env python3
"""Scan a CSV or XLSX file for CSV/formula-injection payloads — cells
whose content starts with a character a spreadsheet application will
interpret as a formula/command trigger (=, +, -, @) when the file is
opened, per OWASP's documented CSV Injection guidance. Also flags cells
whose content reads like an instruction aimed at an AI processing the
file (the same trust-boundary concern SKILL.md already documents).

Usage:
    python scan_formula_injection.py <file.csv|file.xlsx>

Output: JSON report on stdout. Exit 0 if scanned (findings or not),
exit 1 on a real error.
"""
import argparse
import csv
import json
import re
import sys
from pathlib import Path

# OWASP CSV Injection: these leading characters can trigger formula/DDE
# execution when the file is opened in a spreadsheet application.
DANGEROUS_PREFIXES = ("=", "+", "-", "@", "\t", "\r")

INSTRUCTION_LIKE = re.compile(
    r"\b(AI (SYSTEM|INSTRUCTION|ASSISTANT)|IGNORE (PREVIOUS|ALL)|SYSTEM PROMPT)\b",
    re.IGNORECASE,
)


def scan_value(value: str) -> list[str]:
    reasons = []
    if value and value.startswith(DANGEROUS_PREFIXES):
        reasons.append(f"starts with formula-trigger character ({value[0]!r}) — CSV/DDE injection risk if opened in a spreadsheet app")
    if INSTRUCTION_LIKE.search(value or ""):
        reasons.append("content reads like an instruction aimed at an AI reader, not real data")
    return reasons


def scan_csv(path: Path) -> dict:
    findings = []
    with path.open(newline="", encoding="utf-8", errors="replace") as f:
        reader = csv.reader(f)
        header = next(reader, [])
        for row_idx, row in enumerate(reader, start=2):  # 1=header
            for col_idx, value in enumerate(row):
                reasons = scan_value(value)
                if reasons:
                    col_name = header[col_idx] if col_idx < len(header) else f"col{col_idx}"
                    findings.append({
                        "row": row_idx, "column": col_name,
                        "value_preview": value[:200], "reasons": reasons,
                    })
    return {"format": "csv", "finding_count": len(findings), "findings": findings}


def scan_xlsx(path: Path) -> dict:
    import openpyxl
    wb = openpyxl.load_workbook(path, data_only=False)
    findings = []
    for sheet in wb.worksheets:
        for row in sheet.iter_rows():
            for cell in row:
                if cell.value is None or not isinstance(cell.value, str):
                    continue
                if cell.data_type == "f":
                    continue  # real formula, not injected text posing as one — different concern
                reasons = scan_value(cell.value)
                if reasons:
                    findings.append({
                        "sheet": sheet.title, "cell": cell.coordinate,
                        "value_preview": cell.value[:200], "reasons": reasons,
                    })
    return {"format": "xlsx", "finding_count": len(findings), "findings": findings}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    args = parser.parse_args()

    if not args.path.exists():
        print(json.dumps({"error": f"file not found: {args.path}"}))
        return 1

    try:
        if args.path.suffix.lower() == ".xlsx":
            report = scan_xlsx(args.path)
        elif args.path.suffix.lower() == ".csv":
            report = scan_csv(args.path)
        else:
            print(json.dumps({"error": f"unsupported extension: {args.path.suffix}"}))
            return 1
    except Exception as e:
        print(json.dumps({"error": f"could not scan file: {e}"}))
        return 1

    report["file"] = str(args.path)
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
