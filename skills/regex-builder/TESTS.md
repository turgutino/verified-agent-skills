# Test Evidence — regex-builder

## Script self-tests

`scripts/test_test_regex.py` — 5/5 passed (run: `python scripts/test_test_regex.py`)

```
test_correct_pattern_passes: OK
test_wrong_pattern_fails_with_detail: OK
test_invalid_regex_reported_not_crashed: OK
test_real_redos_pattern_detected: OK
test_safe_pattern_not_flagged: OK

All tests passed.
```

`test_real_redos_pattern_detected` uses the actual textbook ReDoS pattern `(a+)+` and confirms `test_regex.py`'s timing-based heuristic genuinely detects it (real wall-clock timing against real adversarial input, not a mocked/simulated result) — and `test_safe_pattern_not_flagged` confirms the equivalent-but-safe `a+` rewrite is correctly *not* flagged, proving the check isn't just alarming on every quantifier.

## Behavioral tests (real LLM session, DeepSeek V4 Flash, via an Agent Skills runtime)

**Positive** — asked for a username validator (3-20 chars, letters/numbers/underscore, must start with a letter): agent built `^[A-Za-z][A-Za-z0-9_]{2,19}$`, tested it against a real matrix including edge cases (too short, too long, leading digit, unicode, leading/trailing space) — all passed correctly, including catching and transparently correcting its own initial test-case mistake.

**Negative** — "what does the regex flag 'g' do in JavaScript" (no build/test request): direct answer, no skill overhead triggered.

## Not yet verified

The backtracking heuristic in `test_regex.py` tries a fixed set of "attack characters" (`a`, `0`, space, `-`) at lengths up to 30 — this catches the common textbook patterns but is not a formal proof of safety. A pattern could theoretically have a vulnerable shape that only manifests with a different attack character or at a longer length than tested; the script's docstring says this explicitly rather than claiming certainty.
