#!/usr/bin/env python3
"""Profile a CSV file before cleaning: row/column counts, per-column dtype
consistency, missing values, duplicate rows, and basic encoding sanity —
without modifying the source file.

Usage:
    python profile_csv.py <path/to/file.csv> [--encoding utf-8]

Output: a JSON report on stdout. Exit code 0 on success, 1 if the file
can't be read (missing, permission denied, or genuinely undecodable).

Design notes (why this exists as a script rather than ad hoc code each
time): the same profiling logic is needed at the start of every
data-cleaning task, and doing it consistently (rather than reinventing an
inspection pass per file) is what actually makes the "inspect before
touching anything" step in the data-cleaning skill reliable.
"""
import argparse
import csv
import json
import sys
from collections import Counter
from pathlib import Path


def detect_type(value: str) -> str:
    """Classify a single cell's apparent type. Best-effort, not a parser."""
    if value == "" or value is None:
        return "empty"
    v = value.strip()
    try:
        int(v)
        return "int"
    except ValueError:
        pass
    try:
        float(v)
        return "float"
    except ValueError:
        pass
    if v.lower() in ("true", "false", "yes", "no"):
        return "bool-like"
    return "string"


def profile(path: Path, encoding: str) -> dict:
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return {"error": f"file not found: {path}"}
    except PermissionError:
        return {"error": f"permission denied: {path}"}

    # Encoding sanity: does it decode cleanly as claimed?
    try:
        text = raw.decode(encoding)
        encoding_ok = True
        decode_error = None
    except UnicodeDecodeError as e:
        # Fall back to latin-1 (never fails) so we can still report structure,
        # but flag the mismatch explicitly rather than silently proceeding.
        text = raw.decode("latin-1")
        encoding_ok = False
        decode_error = str(e)

    lines = text.splitlines()
    if not lines:
        return {"row_count": 0, "column_count": 0, "warning": "empty file"}

    reader = csv.reader(lines)
    rows = list(reader)
    header, data_rows = rows[0], rows[1:]
    col_count = len(header)

    # Ragged rows: a common real-world CSV problem the naive pandas read masks
    # by padding/truncating silently.
    ragged = [
        {"row_index": i + 2, "column_count": len(r)}  # +2: 1-indexed, header offset
        for i, r in enumerate(data_rows)
        if len(r) != col_count
    ]

    columns = {name: [] for name in header}
    for row in data_rows:
        for i, name in enumerate(header):
            columns[name].append(row[i] if i < len(row) else "")

    column_report = {}
    for name, values in columns.items():
        type_counts = Counter(detect_type(v) for v in values)
        missing = type_counts.get("empty", 0)
        non_empty_types = {t: c for t, c in type_counts.items() if t != "empty"}
        column_report[name] = {
            "missing_count": missing,
            "missing_pct": round(100 * missing / len(values), 2) if values else 0,
            "type_distribution": non_empty_types,
            "mixed_types": len(non_empty_types) > 1,
            "sample_values": values[:3],
        }

    # Duplicate rows (exact match on the full row, header excluded).
    row_tuples = [tuple(r) for r in data_rows]
    dup_counts = Counter(row_tuples)
    duplicate_rows = sum(c - 1 for c in dup_counts.values() if c > 1)

    return {
        "file": str(path),
        "row_count": len(data_rows),
        "column_count": col_count,
        "columns": header,
        "encoding_requested": encoding,
        "encoding_decoded_cleanly": encoding_ok,
        "encoding_decode_error": decode_error,
        "ragged_rows": ragged,
        "duplicate_row_count": duplicate_rows,
        "column_report": column_report,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--encoding", default="utf-8")
    args = parser.parse_args()

    report = profile(args.path, args.encoding)
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 1 if "error" in report else 0


if __name__ == "__main__":
    sys.exit(main())
