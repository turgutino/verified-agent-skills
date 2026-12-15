# Boundary Testing Patterns — Deep Reference

Supplementary detail for `api-testing`. `scripts/boundary_test.py` automates the request matrix below.

## Why the matrix, not just "call it and see"

A single successful call proves the happy path works. It proves nothing about the paths that actually cause production incidents: what happens with no auth, a stale token, a field the client forgot to send, or a payload with the wrong content-type. Each of these is a distinct code path in the server, and each can be independently broken while the happy path stays green — which is exactly why they're the paths developers test least themselves (nobody manually calls their own endpoint with garbage input) and where real bugs concentrate.

## What `boundary_test.py` actually runs

| Case | What it checks | Correct behavior (generally) |
|---|---|---|
| `happy_path` | The documented, expected request | 2xx, correct response shape |
| `no_auth_header` | Auth entirely absent (only run if `--auth-header` was provided) | 401, not 500 or a silent empty 200 |
| `invalid_auth_token` | A tampered/garbage token | 401, distinct from missing-token in spirit even if the status code is the same |
| `missing_field_<name>` | One at a time, each field in the JSON body template dropped | 400 with a clear error naming the missing field, not a 500 stack trace |
| `empty_json_body` | `{}` sent where fields were expected | 400, not a crash |
| `invalid_json_syntax` | Deliberately malformed JSON | 400, not a 500 (many frameworks handle this automatically, but not all) |
| `wrong_content_type` | Correct body, wrong `Content-Type` header | 415 (Unsupported Media Type) is the technically correct response; some APIs are lenient and still accept it — either is defensible, but silently misinterpreting the body as something else is not |

## Interpreting results — this script doesn't judge, it reports

The script's exit code only reflects whether requests completed (server reachable) — it does **not** decide whether a given status code is "correct," because that depends on the specific API's contract. After running it:

1. Compare each case's actual status/body against what *this* API is documented (or reasonably expected) to do.
2. A 401 vs. 403 mixup (see `auth-authorization-review` for why this distinction matters) is a real, specific bug pattern to check for in the auth-boundary results.
3. A 500 anywhere in the malformed-input results is close to always a bug — a well-behaved API should never crash on bad input, only reject it cleanly.

## Extending the matrix for a specific endpoint

The built-in cases cover the general shape every endpoint should handle. For fields with known domain constraints (a numeric range, a string length limit, an enum), add targeted boundary values by hand — `boundary_test.py`'s `--json-body` only varies by *removing* fields, not by substituting edge values into them; substitution cases (empty string, zero, negative, very long string, unicode) still need to be constructed per-endpoint since they depend on what each field actually means.

## Using `boundary_test.py`

```bash
python scripts/boundary_test.py https://api.example.com/orders --method GET --auth-header "Authorization: Bearer <token>"
python scripts/boundary_test.py https://api.example.com/orders --method POST --json-body '{"name": "widget", "price": 9.99}'
```

**Never point this at a production/shared target for a non-idempotent method** (POST/PUT/DELETE) without explicit confirmation first — every case in the matrix is a real request with real side effects if the target isn't a disposable local/dev instance. This mirrors the non-idempotent-operation guard already in SKILL.md.
