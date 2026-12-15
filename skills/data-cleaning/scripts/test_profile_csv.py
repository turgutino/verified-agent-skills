#!/usr/bin/env python3
"""Self-test for profile_csv.py. No external test framework dependency —
plain asserts, run directly: `python test_profile_csv.py`.
Exits 0 and prints OK on success, raises AssertionError (nonzero exit) on
failure so this can be used as a real pass/fail gate, not just a demo.
"""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

SCRIPT = Path(__file__).parent / "profile_csv.py"


def run(csv_text: str, encoding_bytes: bytes | None = None, encoding_arg: str = "utf-8"):
    with tempfile.NamedTemporaryFile(mode="wb", suffix=".csv", delete=False) as f:
        f.write(encoding_bytes if encoding_bytes is not None else csv_text.encode("utf-8"))
        path = Path(f.name)
    try:
        result = subprocess.run(
            [sys.executable, str(SCRIPT), str(path), "--encoding", encoding_arg],
            capture_output=True, text=True,
        )
        return result.returncode, json.loads(result.stdout) if result.stdout.strip() else None, result.stderr
    finally:
        path.unlink()


def test_basic_clean_csv():
    code, report, _ = run("name,age\nAlice,30\nBob,25\n")
    assert code == 0
    assert report["row_count"] == 2
    assert report["column_count"] == 2
    assert report["duplicate_row_count"] == 0
    assert report["column_report"]["age"]["type_distribution"] == {"int": 2}
    print("test_basic_clean_csv: OK")


def test_missing_values_detected():
    code, report, _ = run("name,age\nAlice,30\nBob,\n")
    assert code == 0
    assert report["column_report"]["age"]["missing_count"] == 1
    assert report["column_report"]["age"]["missing_pct"] == 50.0
    print("test_missing_values_detected: OK")


def test_mixed_types_detected():
    code, report, _ = run("name,age\nAlice,30\nBob,abc\n")
    assert code == 0
    assert report["column_report"]["age"]["mixed_types"] is True
    print("test_mixed_types_detected: OK")


def test_duplicate_rows_detected():
    code, report, _ = run("name,age\nAlice,30\nAlice,30\nBob,25\n")
    assert code == 0
    assert report["duplicate_row_count"] == 1
    print("test_duplicate_rows_detected: OK")


def test_ragged_rows_detected():
    code, report, _ = run("name,age,city\nAlice,30,NYC\nBob,25\n")
    assert code == 0
    assert len(report["ragged_rows"]) == 1
    assert report["ragged_rows"][0]["row_index"] == 3
    print("test_ragged_rows_detected: OK")


def test_encoding_mismatch_flagged():
    # Write real UTF-8 bytes containing non-ASCII, but claim ascii encoding.
    code, report, _ = run("", encoding_bytes="name\ncafé\n".encode("utf-8"), encoding_arg="ascii")
    assert code == 0
    assert report["encoding_decoded_cleanly"] is False
    assert report["encoding_decode_error"] is not None
    print("test_encoding_mismatch_flagged: OK")


def test_missing_file_reports_error_not_crash():
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "/nonexistent/path/x.csv"],
        capture_output=True, text=True,
    )
    assert result.returncode == 1
    report = json.loads(result.stdout)
    assert "error" in report
    print("test_missing_file_reports_error_not_crash: OK")


if __name__ == "__main__":
    test_basic_clean_csv()
    test_missing_values_detected()
    test_mixed_types_detected()
    test_duplicate_rows_detected()
    test_ragged_rows_detected()
    test_encoding_mismatch_flagged()
    test_missing_file_reports_error_not_crash()
    print("\nAll tests passed.")
