# Static Lint vs. EXPLAIN ANALYZE — When Each Applies

Supplementary detail for `sql-query-optimizer`. `scripts/static_lint.py` automates the cheap tier; this doc explains exactly where its coverage ends and why the expensive tier (a real `EXPLAIN ANALYZE`) is still necessary for anything beyond a first pass.

## What static analysis can and can't know

Static text analysis has no access to the actual database — no schema, no indexes, no row counts, no statistics. It can only catch patterns that are anti-patterns **regardless of what the schema looks like**:

| Pattern | Why it's *always* worth flagging, even blind | What EXPLAIN adds |
|---|---|---|
| `SELECT *` | Always fetches more than a targeted column list, regardless of indexing | Confirms actual bytes/row fetched if the engine reports it |
| `LIKE '%term'` | A leading wildcard defeats a standard B-tree index on *any* engine — this is true independent of whether an index exists | Confirms whether a full scan actually happened, and how many rows |
| `WHERE LOWER(col) = ...` | Wrapping a column in a function breaks plain-index usage on *any* engine, unless a matching expression index exists (rare, and the query author would usually know) | Confirms whether an expression index *does* exist and is used, avoiding a false alarm |
| `DELETE`/`UPDATE` with no `WHERE` | Always affects every row — this is a fact about the query text, not the schema | N/A — this one doesn't need a database to know it's dangerous |
| `= NULL` | Never matches anything in standard SQL semantics, on any engine | N/A — pure SQL semantics, no schema needed |

## What static analysis genuinely cannot know (needs EXPLAIN)

- **Whether a missing index is actually the bottleneck** — a full table scan on a 200-row table is irrelevant; the same scan on a 200-million-row table is the whole problem. Static text can't see row counts.
- **Whether an index exists but isn't being used** — the planner might have a good reason (the column has low selectivity, making a scan cheaper than an index lookup) or a bad one (stale statistics). Only the real plan shows which.
- **Actual timing** — a query "looks" inefficient but might complete in 2ms on a tiny working set; only measurement tells you if it matters.
- **N+1 patterns across multiple queries** — this is an application-level pattern (see `performance-profiling`), invisible from a single query's text.

## The right sequence

1. Run `scripts/static_lint.py` first — instant, catches unconditionally-true anti-patterns, and (critically) the `delete-without-where`/`update-without-where` checks are worth running on *every* DML statement before it executes, database-blind or not.
2. If the query is reported slow, or touches a table expected to be large, escalate to a real `EXPLAIN ANALYZE` per SKILL.md's main method — static lint doesn't replace this, it's a fast pre-filter that catches the subset of issues that don't need it.

## Using `static_lint.py`

```bash
python scripts/static_lint.py path/to/query.sql
python scripts/static_lint.py --query "SELECT * FROM orders WHERE customer_email = 'x@y.com'"
```

This is advisory (always exits 0 for a readable input) — severity in the output is a hint for prioritization, not a pass/fail gate. A `critical`-severity finding (`delete-without-where`, `update-without-where`) is worth stopping for regardless of context; a `low` one is a suggestion.
