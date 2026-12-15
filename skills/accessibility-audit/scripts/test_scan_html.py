#!/usr/bin/env python3
"""Self-test for scan_html.py — uses the same class of fixture that was
used in the skill's real behavioral test (aria-hidden wrapping a real
button, generic alt text, non-semantic clickable div)."""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

SCRIPT = Path(__file__).parent / "scan_html.py"


def run(html: str):
    with tempfile.NamedTemporaryFile(mode="w", suffix=".html", delete=False, encoding="utf-8") as f:
        f.write(html)
        path = Path(f.name)
    try:
        result = subprocess.run(
            [sys.executable, str(SCRIPT), str(path)],
            capture_output=True, text=True,
        )
        return result.returncode, json.loads(result.stdout)
    finally:
        path.unlink()


def rules_found(report):
    return {f["rule"] for f in report["findings"]}


def test_clean_page_no_findings():
    code, report = run("""<html><body>
        <h1>Checkout</h1>
        <label for="name">Name</label>
        <input id="name" type="text">
        <button type="submit">Save</button>
        <img src="logo.png" alt="Acme Corp logo">
    </body></html>""")
    assert code == 0
    assert report["finding_count"] == 0, report["findings"]
    print("test_clean_page_no_findings: OK")


def test_missing_alt_detected():
    code, report = run('<html><body><h1>x</h1><img src="a.png"></body></html>')
    assert "missing-alt" in rules_found(report)
    print("test_missing_alt_detected: OK")


def test_generic_alt_detected():
    code, report = run('<html><body><h1>x</h1><img src="a.png" alt="image1.png"></body></html>')
    assert "generic-alt" in rules_found(report)
    print("test_generic_alt_detected: OK")


def test_non_semantic_button_detected():
    code, report = run('<html><body><h1>x</h1><div onclick="save()">Save</div></body></html>')
    assert "non-semantic-interactive" in rules_found(report)
    print("test_non_semantic_button_detected: OK")


def test_aria_hidden_wrapping_real_button_detected():
    # This exact pattern (real interactive content hidden via aria-hidden)
    # was one of the planted issues in the skill's live behavioral test.
    code, report = run("""<html><body><h1>x</h1>
        <div aria-hidden="true"><button onclick="submitOrder()">Place Order</button></div>
    </body></html>""")
    assert "aria-hidden-hides-interactive" in rules_found(report), report["findings"]
    print("test_aria_hidden_wrapping_real_button_detected: OK")


def test_missing_input_id_detected():
    code, report = run('<html><body><h1>x</h1><input type="text" placeholder="Name"></body></html>')
    assert "input-no-id" in rules_found(report)
    print("test_missing_input_id_detected: OK")


def test_heading_skip_detected():
    code, report = run('<html><body><h1>x</h1><h4>skipped down to h4</h4></body></html>')
    assert "heading-skip" in rules_found(report)
    print("test_heading_skip_detected: OK")


def test_missing_h1_detected():
    code, report = run('<html><body><h2>no h1 here</h2></body></html>')
    assert "missing-h1" in rules_found(report)
    print("test_missing_h1_detected: OK")


def test_missing_file_reports_error():
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "/nonexistent.html"],
        capture_output=True, text=True,
    )
    assert result.returncode == 1
    print("test_missing_file_reports_error: OK")


if __name__ == "__main__":
    test_clean_page_no_findings()
    test_missing_alt_detected()
    test_generic_alt_detected()
    test_non_semantic_button_detected()
    test_aria_hidden_wrapping_real_button_detected()
    test_missing_input_id_detected()
    test_heading_skip_detected()
    test_missing_h1_detected()
    test_missing_file_reports_error()
    print("\nAll tests passed.")
