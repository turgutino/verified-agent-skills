#!/usr/bin/env python3
"""Self-test for test_regex.py itself — proves the harness correctly
distinguishes passing patterns, failing patterns, invalid regex, and
genuinely catastrophic-backtracking patterns (using a REAL known-ReDoS
pattern, not a mocked timing result)."""
import json
import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).parent / "test_regex.py"


def run(pattern, match=None, no_match=None, skip_backtrack=False):
    args = [sys.executable, str(SCRIPT), pattern]
    if match:
        args += ["--match"] + match
    if no_match:
        args += ["--no-match"] + no_match
    if skip_backtrack:
        args += ["--skip-backtrack-check"]
    result = subprocess.run(args, capture_output=True, text=True, timeout=15)
    return result.returncode, json.loads(result.stdout)


def test_correct_pattern_passes():
    code, out = run(r"^[A-Za-z][A-Za-z0-9_]{2,19}$", match=["abc", "user_123"], no_match=["ab", "a b"])
    assert code == 0, out
    assert out["cases_passed"] is True
    print("test_correct_pattern_passes: OK")


def test_wrong_pattern_fails_with_detail():
    # Pattern requires 3+ chars but we claim "ab" (2 chars) should match — it shouldn't, so this SHOULD fail.
    code, out = run(r"^[A-Za-z][A-Za-z0-9_]{2,19}$", match=["ab"], no_match=[])
    assert code == 1
    assert out["cases_passed"] is False
    assert len(out["failures"]) == 1
    print("test_wrong_pattern_fails_with_detail: OK")


def test_invalid_regex_reported_not_crashed():
    code, out = run(r"[unclosed", match=["x"])
    assert code == 1
    assert "error" in out
    print("test_invalid_regex_reported_not_crashed: OK")


def test_real_redos_pattern_detected():
    # (a+)+ is THE textbook catastrophic-backtracking pattern.
    code, out = run(r"^(a+)+$", match=["aaa"], no_match=[])
    assert code == 3, f"expected exit 3 (backtracking risk), got {code}: {out}"
    assert out["backtracking_risk_detected"] is True
    print("test_real_redos_pattern_detected: OK")


def test_safe_pattern_not_flagged():
    # A possessive-equivalent rewrite of the same intent has no ambiguity.
    code, out = run(r"^a+$", match=["aaa"], no_match=[])
    assert code == 0
    assert out["backtracking_risk_detected"] is False
    print("test_safe_pattern_not_flagged: OK")


if __name__ == "__main__":
    test_correct_pattern_passes()
    test_wrong_pattern_fails_with_detail()
    test_invalid_regex_reported_not_crashed()
    test_real_redos_pattern_detected()
    test_safe_pattern_not_flagged()
    print("\nAll tests passed.")
