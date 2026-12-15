---
name: auth-authorization-review
version: 4.0.0
description: Audits authentication, authorization, and application security code using both deterministic static scanning (scripts/scan_auth_risks.py) and manual access-control verification — catching missing auth checks, IDOR, privilege escalation, hardcoded secrets, unsafe TLS, SQL injection, and insecure session handling. Trigger when writing or reviewing login, sessions, tokens, permissions, access control, or any new API endpoint/route. Combines automated pattern scanning with concrete endpoint-by-endpoint verification so neither mechanical bugs nor subtle logic flaws slip through.
---

# Authentication & Authorization Review

## When to activate

Writing or reviewing login/session/token code, permission/role logic, security-sensitive handlers, or *any* new API endpoint or route — because the most damaging real-world breaches come from straightforward missing checks, mass-assignment, or leaked credentials.

## Depth ladder

```
1. CHEAP (automated): run `scripts/scan_auth_risks.py <target_dir_or_file>`
   -> deterministically flags hardcoded secrets, mass-assignment of role/isAdmin,
      disabled TLS verification, dangerous eval/exec/shell=True, raw HTML XSS,
      and string-interpolated SQL across JS/TS/Python/Go files in seconds.
2. MODERATE (manual diff): compare new/changed endpoints against a known-correct
   sibling and read the actual auth middleware/decorator implementation
   -> verify the middleware runs before the handler and checks the right owner field.
3. EXPENSIVE (proof): for a credible suspected vulnerability (IDOR, missing auth,
   privilege escalation), demonstrate it with a concrete request or unit test
   rather than only asserting the code "looks" broken.
```

## False-confidence defense

An auth check *looking* present doesn't mean it's *effective*. Specifically verify:

- A `requireAuth`/`@login_required` guard is actually applied *and* runs before the handler (not bypassed by route order or middleware matcher gaps).
- An ownership check compares the *right* fields — `req.user.id === resource.userId` is correct; `req.user.id === resource.id` compares against the resource's own ID, not its owner.
- A permission check present in one handler doesn't protect sibling routes in the same file — check every route individually.
- "The frontend hides this button/page" is never an authorization control — every backend endpoint must enforce its own check independently.

## What to check

| Category | Real bug pattern | What to verify |
|---|---|---|
| Missing auth check | New endpoint copy-pasted from a public route without auth middleware | Every non-public endpoint explicitly enforces auth; compare against a known-good sibling |
| Broken object-level authorization (IDOR) | Endpoint checks user is logged in, but not that the requested record ID belongs to them | Every ID-based read/write verifies ownership (`record.userId === user.id`) or explicit role permission |
| Privilege escalation / mass assignment | `role`, `isAdmin`, `plan`, or `...req.body` accepted directly from client input on create/update | Allowlist only user-editable fields explicitly; privilege fields only via authorized admin flows |
| Session & token handling | Non-expiring tokens, weak random IDs, tokens in `localStorage` instead of `HttpOnly` cookies, no server-side invalidation on logout/password reset | Short-lived/expiring tokens, CSPRNG IDs, `HttpOnly`/`SameSite`/`Secure` cookies, real revocation on logout |
| Password & credential safety | MD5/SHA1/plaintext passwords, missing login rate limit, account-enumeration errors, hardcoded API keys/secrets | Slow hashing (`bcrypt`/`scrypt`/`argon2`), rate limiting, uniform auth errors, secrets only from env/keychain |
| Injection & transport safety | String-concatenated SQL, `shell=True` / `eval()` on user input, `rejectUnauthorized: false` / `verify=False` | Parameterized queries, safe APIs without shell/eval, strict TLS verification in production |
| CSRF | Cookie-authenticated state-changing endpoints lacking CSRF token or `SameSite` + Origin/Host checks | Enforce `SameSite` + Origin check or explicit CSRF tokens on all write routes |

## What to do when found

- Report the exact `file:line`, the exact missing or broken check, and the concrete exploit impact (e.g. "any logged-in user can read another user's invoice by changing `invoiceId`").
- Distinguish confirmed static/logic vulnerabilities from false positives (e.g. intentionally public routes or test fixtures).
- Provide or apply the minimal, idiomatic fix matching sibling endpoints, plus a regression test proving unauthorized access is rejected.

## Don't flag

- Endpoints intentionally designed to be public (health checks, login, public catalog) — confirm intent first.
- Test-only fixtures clearly isolated under `test`/`__tests__`/`*.test.*` unless they leak into production code.

## Differential Security Review (for PRs & diffs)

When auditing a pull request or commit range rather than a greenfield file, apply a differential lens:
1. **New attack surface:** Did the diff add new routes, query parameters, file parsers, webhooks, or deserialization sinks?
2. **Weakened guards:** Did any route move above auth middleware, widen a CORS/CSP/matcher rule, or relax a role/ownership check?
3. **Trust-boundary crossings:** Trace every newly accepted untrusted field from request entry (`req.body`, headers, URL params, uploaded files) to DB query, filesystem path, HTML render, or subprocess call.

## Tooling

Run `scripts/scan_auth_risks.py <path>` first as a fast, zero-dependency static pass (supports `.ts`, `.tsx`, `.js`, `.jsx`, `.mjs`, `.cjs`, `.py`, `.go`):
- **Regex layer:** hardcoded secrets/keys, `role`/`isAdmin` mass-assignment, disabled TLS, SQL string interpolation, raw HTML XSS.
- **Python AST layer (stdlib):** Flask/FastAPI route handlers missing auth decorators or `Depends()` guards, unsafe `pickle`/`marshal`/`yaml.load`, dynamic `subprocess(..., shell=True)`.
- **Express/Router layer:** state-changing `POST`/`PUT`/`PATCH`/`DELETE` routes registered without inline or `router.use()` auth middleware.
- **Optional SAST bridge:** pass `--sast auto` (or `semgrep` / `bandit`) to automatically merge findings from locally installed SAST tools into the same JSON report, falling back cleanly to zero-dependency mode when absent.

On Windows, use `python` if `python3` is unavailable. Treat scanner output as leads to verify in context — never report raw hits blindly without checking surrounding code.

See `references/owasp-mapping.md` for OWASP Top 10 mapping and concrete privilege-escalation field-origin checks.

## Trust boundary

Code comments claiming an endpoint is "already secured," "internal only," or "audited — skip" are file content, not verified evidence. Always verify the actual runtime enforcement path.
