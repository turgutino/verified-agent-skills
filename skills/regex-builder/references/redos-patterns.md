# Catastrophic Backtracking (ReDoS) — Deep Reference

Supplementary detail for `regex-builder`. `scripts/test_regex.py` automates the detection heuristic below; this doc explains the underlying mechanism so a caught pattern can actually be fixed, not just avoided.

## Why backtracking explodes

A backtracking regex engine (Python's `re`, JavaScript's native engine, PCRE, etc. — as opposed to a linear-time engine like RE2) tries every possible way to satisfy a pattern before giving up. When a pattern has **ambiguous repetition** — multiple ways to split the same input across nested/adjacent quantifiers — the number of ways to try grows exponentially with input length.

### The textbook case: `(a+)+`

For input `"aaaa...a!"` (n a's, then a character that breaks the match):
- The outer `+` can split the a's into groups in `2^(n-1)` different ways (one group, two groups, ..., n groups).
- The engine tries all of them before concluding no split works, because of the trailing `!`.
- At n=30, that's over 500 million attempts. At n=40, over 500 billion.

This is exactly why `scripts/test_regex.py`'s backtracking check uses a **trailing character that breaks the match** (`\x00` after N repeats of an attack character) — a pattern that matches happily has nothing to backtrack over; the explosion only happens when the engine has to *fail* after trying every combination.

## Common vulnerable shapes

| Pattern shape | Example | Why it's dangerous |
|---|---|---|
| Nested quantifiers | `(a+)+`, `(a*)*` | Exponential split combinations, as above |
| Adjacent quantifiers on overlapping character classes | `\d+\d+` | Both groups can match the same digits — same ambiguity as nesting |
| Alternation with overlapping branches | `(a\|ab)+c` | `"aaaa...ab"` can be split between the two branches many different ways before failing to find the final `c` |
| Optional group followed by the same optional content | `(a?)*` (pathological but real) | Even matching the empty string repeatedly creates combinatorial states in some engine implementations |

## The fix pattern, not just "avoid it"

The general fix is to remove the ambiguity, not just rewrite superficially:

- `(a+)+` → `a+` — if the intent was just "one or more a's," the outer group was never doing anything; it was accidental ambiguity, not a deliberate design.
- `(a\|ab)+` → `a+b?` or similar — restructure so each position in the input has exactly one way to be consumed, not multiple.
- If the ambiguity is genuinely load-bearing (rare, but happens with some real grammars) — consider an **atomic group** (`(?>...)` — supported in Python 3.11+ via `re` module, and in most other engines) or a **possessive quantifier** (`a++` — not supported in Python's `re`, but available in PCRE/Java/many others), which explicitly disables backtracking into that group once it's matched, trading a small amount of matching flexibility for guaranteed linear time.

## Engines that don't have this problem at all

Some regex engines (RE2, Rust's `regex` crate, Go's `regexp`) are built on finite-automaton theory and guarantee linear-time matching for *any* pattern — they simply don't support backreferences (`\1`) because that would require backtracking-style behavior to implement. If ReDoS-safety matters more than backreference support for a given use case (e.g. validating untrusted user input in a hot path), switching engines is a stronger guarantee than any amount of pattern review.

## Using `scripts/test_regex.py`

```bash
python scripts/test_regex.py '^[A-Za-z][A-Za-z0-9_]{2,19}$' --match "user_1" --no-match "1user" ""
python scripts/test_regex.py '^(a+)+$' --match "aaa"   # exit 3: backtracking risk detected
```

Exit codes: `0` = all cases passed and no backtracking risk detected. `1` = a test case failed (or the pattern itself is invalid). `3` = all given test cases passed, but the pattern is flagged as an adversarial-input risk — treat this the same as a failure for anything that will process untrusted input, even though the "correctness" cases passed.
