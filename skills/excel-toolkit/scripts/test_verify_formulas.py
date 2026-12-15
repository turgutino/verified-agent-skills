#!/usr/bin/env python3
"""Self-test for verify_formulas.py.

Unit-tests the pure recomputation logic directly (fast, deterministic),
plus a real end-to-end integration test against an actual .xlsx file: a
real workbook is built with openpyxl (which does not itself compute/cache
formula results), then the cached <v> value Excel would have stored is
injected directly into the underlying worksheet XML — once with a CORRECT
value (proving no false positive) and once with a deliberately WRONG
value (proving the mismatch is actually caught against a real file, not
just in the recompute() function in isolation).
"""
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from verify_formulas import recompute, col_to_index, parse_cell_ref

SCRIPT = Path(__file__).parent / "verify_formulas.py"


def test_recompute_sum():
    assert recompute("SUM", [1, 2, 3.5]) == 6.5
    print("test_recompute_sum: OK")


def test_recompute_average():
    assert recompute("AVERAGE", [2, 4, 6]) == 4
    print("test_recompute_average: OK")


def test_recompute_empty_average_no_crash():
    assert recompute("AVERAGE", []) == 0
    print("test_recompute_empty_average_no_crash: OK")


def test_col_to_index():
    assert col_to_index("A") == 1
    assert col_to_index("Z") == 26
    assert col_to_index("AA") == 27
    print("test_col_to_index: OK")


def test_parse_cell_ref():
    assert parse_cell_ref("B5") == (2, 5)
    assert parse_cell_ref("AA10") == (27, 10)
    print("test_parse_cell_ref: OK")


def build_xlsx_with_injected_cached_value(sum_cell_value_to_inject) -> Path:
    """Build a real xlsx with values B1:B3 = 10,20,30 and a formula in B4
    = SUM(B1:B3), then patch the raw XML to inject the given cached <v>
    value for B4 — simulating what Excel would have stored, since
    openpyxl itself never computes formula results."""
    import openpyxl
    fd = tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False)
    path = Path(fd.name)
    fd.close()

    wb = openpyxl.Workbook()
    ws = wb.active
    ws["B1"], ws["B2"], ws["B3"] = 10, 20, 30
    ws["B4"] = "=SUM(B1:B3)"
    wb.save(path)

    # Patch: unzip, inject <v> next to the <f> for B4, rezip.
    with tempfile.TemporaryDirectory() as extract_dir:
        with zipfile.ZipFile(path) as zf:
            zf.extractall(extract_dir)
        sheet_path = Path(extract_dir) / "xl" / "worksheets" / "sheet1.xml"
        xml = sheet_path.read_text(encoding="utf-8")
        # openpyxl writes formula cells as: <c r="B4"><f>SUM(B1:B3)</f><v></v></c>
        # (an empty cached-value tag, since openpyxl never computes it) —
        # fill in the value that tag would hold if Excel had opened and
        # saved the file.
        patched = re.sub(
            r'(<c r="B4"[^>]*><f>SUM\(B1:B3\)</f>)<v></v>(</c>)',
            rf'\1<v>{sum_cell_value_to_inject}</v>\2',
            xml,
        )
        assert patched != xml, "patch did not match — xlsx internal XML shape changed"
        sheet_path.write_text(patched, encoding="utf-8")

        path.unlink()
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
            for f in Path(extract_dir).rglob("*"):
                if f.is_file():
                    zf.write(f, f.relative_to(extract_dir))

    return path


def run_verify(path: Path):
    import json
    result = subprocess.run(
        [sys.executable, str(SCRIPT), str(path)],
        capture_output=True, text=True,
    )
    return result.returncode, json.loads(result.stdout)


def test_correct_cached_value_passes():
    path = build_xlsx_with_injected_cached_value(60)  # 10+20+30 = 60, correct
    try:
        code, report = run_verify(path)
        assert code == 0, report
        assert report["mismatches"] == [], report
        b4 = next(r for r in report["results"] if r["cell"] == "B4")
        assert b4["status"] == "match"
        assert b4["recomputed_value"] == 60
        print("test_correct_cached_value_passes: OK")
    finally:
        path.unlink()


def test_wrong_cached_value_detected():
    """The real point of this whole script: a formula cell whose cached
    value doesn't match what it should actually compute to."""
    path = build_xlsx_with_injected_cached_value(999)  # wrong: should be 60
    try:
        code, report = run_verify(path)
        assert code == 2, f"expected exit 2 (mismatch found), got {code}: {report}"
        assert len(report["mismatches"]) == 1
        b4 = report["mismatches"][0]
        assert b4["cell"] == "B4"
        assert b4["recomputed_value"] == 60
        assert b4["cached_value"] == 999
        print("test_wrong_cached_value_detected: OK")
    finally:
        path.unlink()


def test_missing_file():
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "/nonexistent.xlsx"],
        capture_output=True, text=True,
    )
    assert result.returncode == 1
    print("test_missing_file: OK")


if __name__ == "__main__":
    test_recompute_sum()
    test_recompute_average()
    test_recompute_empty_average_no_crash()
    test_col_to_index()
    test_parse_cell_ref()
    test_correct_cached_value_passes()
    test_wrong_cached_value_detected()
    test_missing_file()
    print("\nAll tests passed.")
