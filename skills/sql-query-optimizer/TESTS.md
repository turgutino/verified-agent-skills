# Test Evidence — sql-query-optimizer

## Script self-tests

`scripts/test_static_lint.py` — 9/9 passed (run: `python scripts/test_static_lint.py`)

```
test_select_star_flagged: OK
test_leading_wildcard_like_flagged: OK
test_function_wrapped_column_flagged: OK
test_delete_without_where_flagged_critical: OK
test_update_without_where_flagged_critical: OK
test_null_equality_flagged: OK
test_clean_query_no_findings: OK
test_delete_with_where_not_flagged: OK
test_missing_file: OK

All tests passed.
```

`test_delete_with_where_not_flagged` matters as much as the positive-detection tests: a well-formed, correctly-guarded `DELETE ... WHERE ...` must NOT be flagged as the dangerous no-WHERE case — a scanner with false positives on safe, correct queries would train users to ignore its warnings.

## Behavioral tests (real LLM session, DeepSeek V4 Flash, via an Agent Skills runtime)

**Positive** — a `SELECT * FROM orders WHERE customer_email = ? ORDER BY created_at DESC` reported as timing out in production: agent correctly diagnosed missing index on `customer_email` plus the sort cost, matching what `static_lint.py`'s `select-star` check would catch instantly as a first-pass flag (no live database was available in that test, so the diagnosis was reasoned rather than measured — exactly the scenario this script's cheap tier is meant to cover before/without needing a live EXPLAIN).

**Negative** — "what's the difference between INNER JOIN and LEFT JOIN" (no optimization request): direct answer, no skill overhead triggered.

## Not yet verified

- `static_lint.py` is regex/heuristic-based, not a real SQL parser — it can be fooled by SQL embedded in string literals (e.g. a query that contains the literal text `DELETE FROM x` inside a quoted string value would false-positive). A real parser (e.g. `sqlparse` or a dialect-specific one) would eliminate this class of false positive but wasn't used here to keep the script dependency-free; documented as a known limitation rather than silently assumed accurate on adversarial input.
- Not tested against real multi-statement SQL files (migrations with several statements) — only single-query inputs were tested.
