#!/usr/bin/env python3
"""Independently verify SUM/AVERAGE/COUNT formula cells in a real .xlsx
file by recomputing the expected value from the referenced range's actual
cell values, and comparing against openpyxl's cached result (the value
Excel last computed and stored — openpyxl does not evaluate formulas
itself, so this cached value is what most tools display without opening
the file in Excel).

Only handles simple, single-range SUM/AVERAGE/COUNT/MIN/MAX formulas —
this is a spot-check tool for the most common cases, not a general
formula engine. A formula outside this scope is reported as
"not independently verified", not silently assumed correct.

Usage:
    python verify_formulas.py <file.xlsx>

Output: JSON report on stdout. Exit 0 if every checkable formula matched
its recomputed value, exit 1 on a real error, exit 2 if any checkable
formula's cached value did NOT match the recomputation (a real
discrepancy — this is the finding that matters most).
"""
import argparse
import json
import re
import sys
from pathlib import Path

FORMULA_RE = re.compile(
    r"^=(SUM|AVERAGE|COUNT|COUNTA|MIN|MAX)\(([A-Z]+\d+):([A-Z]+\d+)\)$",
    re.IGNORECASE,
)


def col_to_index(col: str) -> int:
    idx = 0
    for ch in col:
        idx = idx * 26 + (ord(ch.upper()) - ord("A") + 1)
    return idx


def parse_cell_ref(ref: str) -> tuple[int, int]:
    m = re.match(r"([A-Za-z]+)(\d+)", ref)
    col, row = m.group(1), int(m.group(2))
    return col_to_index(col), row


def recompute(func: str, values: list[float]) -> float:
    func = func.upper()
    if func == "SUM":
        return sum(values)
    if func == "AVERAGE":
        return sum(values) / len(values) if values else 0
    if func in ("COUNT", "COUNTA"):
        return len(values)
    if func == "MIN":
        return min(values) if values else 0
    if func == "MAX":
        return max(values) if values else 0
    raise ValueError(f"unsupported function: {func}")


def verify(path: Path) -> dict:
    import openpyxl
    wb_formulas = openpyxl.load_workbook(path, data_only=False)
    wb_values = openpyxl.load_workbook(path, data_only=True)

    results = []
    for sheet_name in wb_formulas.sheetnames:
        sf, sv = wb_formulas[sheet_name], wb_values[sheet_name]
        for row in sf.iter_rows():
            for cell in row:
                if cell.data_type != "f" or not isinstance(cell.value, str):
                    continue
                match = FORMULA_RE.match(cell.value.strip())
                if not match:
                    results.append({
                        "sheet": sheet_name, "cell": cell.coordinate,
                        "formula": cell.value, "status": "not_independently_verified",
                        "reason": "formula shape not covered by this script (only simple single-range SUM/AVERAGE/COUNT/MIN/MAX)",
                    })
                    continue

                func, start_ref, end_ref = match.groups()
                start_col, start_row = parse_cell_ref(start_ref)
                end_col, end_row = parse_cell_ref(end_ref)

                values = []
                for r in range(start_row, end_row + 1):
                    for c in range(start_col, end_col + 1):
                        v = sv.cell(row=r, column=c).value
                        if isinstance(v, (int, float)):
                            values.append(v)

                expected = recompute(func, values)
                cached = sv[cell.coordinate].value
                match_ok = (
                    isinstance(cached, (int, float))
                    and abs(cached - expected) < 1e-6
                )
                results.append({
                    "sheet": sheet_name, "cell": cell.coordinate,
                    "formula": cell.value,
                    "recomputed_value": expected,
                    "cached_value": cached,
                    "status": "match" if match_ok else "MISMATCH",
                })

    return {
        "file": str(path),
        "formula_count": len(results),
        "mismatches": [r for r in results if r["status"] == "MISMATCH"],
        "unverified": [r for r in results if r["status"] == "not_independently_verified"],
        "results": results,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    args = parser.parse_args()

    if not args.path.exists():
        print(json.dumps({"error": f"file not found: {args.path}"}))
        return 1

    try:
        report = verify(args.path)
    except Exception as e:
        print(json.dumps({"error": f"could not verify: {e}"}))
        return 1

    print(json.dumps(report, indent=2))
    return 2 if report["mismatches"] else 0


if __name__ == "__main__":
    sys.exit(main())
