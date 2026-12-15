#!/usr/bin/env python3
"""Self-test for static_lint.py."""
import json
import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).parent / "static_lint.py"


def run(query: str):
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "--query", query],
        capture_output=True, text=True,
    )
    return result.returncode, json.loads(result.stdout)


def rules(report):
    return {f["rule"] for f in report["findings"]}


def test_select_star_flagged():
    _, r = run("SELECT * FROM users WHERE id = 1;")
    assert "select-star" in rules(r)
    print("test_select_star_flagged: OK")


def test_leading_wildcard_like_flagged():
    _, r = run("SELECT id FROM users WHERE email LIKE '%gmail.com';")
    assert "leading-wildcard-like" in rules(r)
    print("test_leading_wildcard_like_flagged: OK")


def test_function_wrapped_column_flagged():
    _, r = run("SELECT id FROM users WHERE LOWER(email) = 'a@b.com';")
    assert "function-wrapped-column" in rules(r)
    print("test_function_wrapped_column_flagged: OK")


def test_delete_without_where_flagged_critical():
    _, r = run("DELETE FROM orders;")
    findings = [f for f in r["findings"] if f["rule"] == "delete-without-where"]
    assert len(findings) == 1
    assert findings[0]["severity"] == "critical"
    print("test_delete_without_where_flagged_critical: OK")


def test_update_without_where_flagged_critical():
    _, r = run("UPDATE orders SET status = 'cancelled';")
    findings = [f for f in r["findings"] if f["rule"] == "update-without-where"]
    assert len(findings) == 1
    assert findings[0]["severity"] == "critical"
    print("test_update_without_where_flagged_critical: OK")


def test_null_equality_flagged():
    _, r = run("SELECT id FROM users WHERE deleted_at = NULL;")
    assert "null-equality-comparison" in rules(r)
    print("test_null_equality_flagged: OK")


def test_clean_query_no_findings():
    _, r = run("SELECT id, name FROM users WHERE id = ? LIMIT 1;")
    assert r["finding_count"] == 0, r["findings"]
    print("test_clean_query_no_findings: OK")


def test_delete_with_where_not_flagged():
    """The critical thing: a WELL-formed DELETE with a WHERE clause must
    NOT be flagged as delete-without-where — false positives on a safe,
    correct query would make the tool actively unhelpful."""
    _, r = run("DELETE FROM sessions WHERE expires_at < NOW();")
    assert "delete-without-where" not in rules(r), r["findings"]
    print("test_delete_with_where_not_flagged: OK")


def test_missing_file():
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "/nonexistent.sql"],
        capture_output=True, text=True,
    )
    assert result.returncode == 1
    print("test_missing_file: OK")


if __name__ == "__main__":
    test_select_star_flagged()
    test_leading_wildcard_like_flagged()
    test_function_wrapped_column_flagged()
    test_delete_without_where_flagged_critical()
    test_update_without_where_flagged_critical()
    test_null_equality_flagged()
    test_clean_query_no_findings()
    test_delete_with_where_not_flagged()
    test_missing_file()
    print("\nAll tests passed.")
