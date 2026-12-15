#!/usr/bin/env python3
"""Test a regex pattern against explicit should-match / should-not-match
cases, and check for catastrophic backtracking (ReDoS) risk by timing
matches against a deliberately adversarial input.

Usage:
    python test_regex.py '<pattern>' --match "abc" "abc123" --no-match "" "a b"
    python test_regex.py '<pattern>' --cases cases.json

cases.json format:
    {"match": ["abc", "abc123"], "no_match": ["", "a b", "toolong..."]}

Exit 0 if every case behaves as expected AND no backtracking risk is
detected. Exit 1 if any case fails. Exit 3 if backtracking risk is detected
(pattern technically "works" on the given cases but is unsafe for
untrusted input).
"""
import argparse
import json
import re
import sys
import time


def run_cases(pattern: str, should_match: list[str], should_not_match: list[str]) -> tuple[bool, list[str]]:
    compiled = re.compile(pattern)
    failures = []
    for s in should_match:
        if not compiled.fullmatch(s):
            failures.append(f"expected MATCH, got no match: {s!r}")
    for s in should_not_match:
        if compiled.fullmatch(s):
            failures.append(f"expected NO MATCH, got match: {s!r}")
    return (len(failures) == 0, failures)


def check_backtracking_risk(pattern: str, timeout_s: float = 0.25) -> tuple[bool, str]:
    """Heuristic ReDoS check: try progressively longer inputs designed to
    trigger catastrophic backtracking (many repeats of a char the pattern
    could match, followed by one that breaks the match), and see if match
    time grows explosively rather than roughly linearly.

    This is a heuristic, not a proof — it catches the common cases
    (nested/ambiguous quantifiers) but a clean run does not guarantee the
    pattern is safe against every possible input.
    """
    compiled = re.compile(pattern)
    # Try a few plausible "attack characters" since we don't know the
    # pattern's alphabet; the risky ones are whatever the pattern's own
    # quantified groups can match.
    attack_chars = ["a", "0", " ", "-"]
    for ch in attack_chars:
        for n in (18, 21, 24, 26, 28):
            attack_input = ch * n + "\x00"  # trailing char that (almost) never matches
            start = time.monotonic()
            try:
                compiled.fullmatch(attack_input)
            except Exception:
                pass
            elapsed = time.monotonic() - start
            if elapsed > timeout_s:
                return True, f"pattern took {elapsed:.2f}s on {n} repeats of {ch!r} — likely catastrophic backtracking"
    return False, ""


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pattern")
    parser.add_argument("--match", nargs="*", default=[])
    parser.add_argument("--no-match", nargs="*", default=[])
    parser.add_argument("--cases", type=argparse.FileType("r"))
    parser.add_argument("--skip-backtrack-check", action="store_true")
    args = parser.parse_args()

    should_match, should_not_match = list(args.match), list(args.no_match)
    if args.cases:
        data = json.load(args.cases)
        should_match += data.get("match", [])
        should_not_match += data.get("no_match", [])

    try:
        ok, failures = run_cases(args.pattern, should_match, should_not_match)
    except re.error as e:
        print(json.dumps({"error": f"invalid regex: {e}"}))
        return 1

    result = {
        "pattern": args.pattern,
        "cases_run": len(should_match) + len(should_not_match),
        "cases_passed": ok,
        "failures": failures,
    }

    if not args.skip_backtrack_check:
        risky, detail = check_backtracking_risk(args.pattern)
        result["backtracking_risk_detected"] = risky
        if risky:
            result["backtracking_detail"] = detail

    print(json.dumps(result, indent=2))

    if not ok:
        return 1
    if not args.skip_backtrack_check and result.get("backtracking_risk_detected"):
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
