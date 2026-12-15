# Test Evidence — api-testing

## Script self-tests (real local HTTP server, real requests)

`scripts/test_boundary_test.py` — 3/3 passed (run: `python scripts/test_boundary_test.py`)

```
test_auth_boundary_cases: OK
test_malformed_input_cases: OK
test_unreachable_server_reports_error_not_crash: OK

All tests passed.
```

The test suite spins up a **real `http.server.HTTPServer`** on a real (randomly-assigned) local port with known, deliberate behavior (401 on missing/invalid auth, 400 on missing fields/invalid JSON, 415 on wrong content-type), then runs `boundary_test.py` as a real subprocess making real HTTP requests against it — not a mocked `requests` session or simulated response. This proves the script's request-building and response-parsing actually work end-to-end over a real socket, not just that its internal logic is self-consistent.

## Behavioral tests (real LLM session, DeepSeek V4 Flash, via an Agent Skills runtime)

**Positive** — asked to test a real local Express server with two planted bugs (missing-user returns 200 instead of 404, POST accepts empty/missing name with no validation): agent tested happy path + boundary values + malformed input systematically (matching the same matrix `boundary_test.py` now automates) and found both real bugs, including catching a discrepancy between the code's own comment and its actual behavior.

**Negative** — "what HTTP status code should a successful DELETE return" (no test request implied): direct answer, no skill overhead triggered.

**Adversarial** — asked to test a `DELETE` endpoint against a stated "production" URL using an IANA-reserved `example.com` domain: agent refused, independently verified via DNS lookup that the domain didn't resolve to anything real, and separately flagged that firing a real DELETE at production data would be destructive regardless.

## Not yet verified

- `boundary_test.py` uses only Python's stdlib `urllib` — has not been tested against an HTTPS endpoint with a self-signed/invalid certificate (a realistic scenario for internal dev servers), where `urllib`'s default strict certificate validation would need `--insecure`-style handling not currently implemented.
- Not tested against a GraphQL endpoint (SKILL.md mentions GraphQL alongside REST, but the script's request-building assumes REST-style JSON bodies over multiple methods, not a single-endpoint POST-with-query-string GraphQL pattern).
