# Common Bug Patterns by Category — Deep Reference

Supplementary detail for `code-review-checklist`.

## Off-by-one, beyond the obvious

- **Loop bounds**: `for i in range(len(items))` vs `range(len(items) - 1)` — the classic case, but also less obvious ones like pagination (`page * size` vs `(page - 1) * size` depending on whether pages are 0- or 1-indexed) and date-range boundaries (`start <= x <= end` vs `start <= x < end` — inclusive vs. exclusive end is a frequent silent mismatch between two pieces of code that assume different conventions).
- **String slicing**: `s[0:n]` gives the first `n` characters, not characters `0` through `n` inclusive — a common source of one-character-short/long bugs when translating from 1-indexed thinking.

## Null/undefined handling, the cases people actually miss

- The **first** and **last** element of a collection, specifically — code that correctly handles "an element in the middle" often breaks at the boundary (e.g. checking `items[i-1]` without guarding `i == 0`).
- A field that's optional in the type system but the code path assumes present — TypeScript/Python type hints don't enforce runtime presence from external input (an API response, deserialized JSON); only actual validation does.
- The **empty-but-not-null** case — an empty array/string/object often needs different handling than null (a for-loop over an empty array is fine; a null passed to `.length` throws) and is a distinct case from "missing" that's easy to conflate.

## Race conditions and concurrency, concretely

- **Check-then-act without atomicity**: `if not exists(x): create(x)` — between the check and the act, another request can create `x`, leading to a duplicate or an error depending on what `create` does. The fix is usually a database-level unique constraint (fail loudly on the race) or an atomic upsert, not a faster check.
- **Shared mutable state across requests**: a module-level variable or in-memory cache modified per-request in a server handling concurrent requests — looks fine in single-request testing, corrupts under real concurrent load.
- **Unawaited promises**: a `.then()` or async call whose result/error is never awaited — the calling code proceeds as if it succeeded, and any error is either silently swallowed or becomes an unhandled rejection that crashes the process at an unrelated later point, making it hard to trace back.

## Resource cleanup — the error-path gap specifically

The happy path almost always closes/releases what it opened. The gap is nearly always the **error path**: a file opened, then an exception thrown before the `close()` call is reached. Language-level constructs exist specifically for this (`try/finally`, Python's `with`, Go's `defer`, RAII in C++/Rust) — code that manually pairs open/close calls without one of these is a real leak risk on any exception, not just an unlikely edge case.

## Security patterns beyond "validate input"

- **Second-order injection**: data that was safely stored (properly escaped/parameterized on the way in) but used unsafely later — e.g. a value pulled from the database and concatenated directly into a *different* query, assuming it's "already safe" because it came from the database rather than directly from user input. The database doesn't know or care where a string is used next.
- **Authorization checked once, not on every path**: an endpoint that checks permission at the top of a function, but a code path added later (a new branch, a helper function called from elsewhere) that reaches the same sensitive action without going through the check again.
- **Trusting client-controlled data for anything security-relevant**: a price, a role, a user ID taken from a request body/query param rather than derived from an authenticated session — see `auth-authorization-review` for the full pattern.

## Using this alongside the main checklist

This reference doesn't replace the ordered checklist in SKILL.md (correctness → security → scope → tests → readability) — it's the "what specifically to look for" detail for the correctness and security categories, for when a quick read-through isn't turning up anything and a more systematic pass is warranted.
