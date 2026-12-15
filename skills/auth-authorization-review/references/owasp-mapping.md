# OWASP Mapping & Real-World Exploit Patterns — Deep Reference

Supplementary detail for `auth-authorization-review`.

## OWASP Top 10 (2021) mapping

| SKILL.md check | OWASP category | Real-world frequency signal |
|---|---|---|
| Missing auth check | A01:2021 – Broken Access Control | OWASP's #1 category for the 2021 list — the most commonly observed vulnerability class across their data set |
| IDOR (broken object-level auth) | A01:2021 – Broken Access Control | The single most common *specific pattern* within A01 in bug bounty reports across the industry |
| Privilege escalation via client input | A01:2021 – Broken Access Control | Same category — "mass assignment" of privileged fields is the typical mechanism |
| Weak password hashing | A02:2021 – Cryptographic Failures | Storing passwords with MD5/SHA1 (fast hashes, not designed for password storage) remains common in legacy codebases |
| Missing rate limiting on login | A07:2021 – Identification and Authentication Failures | Enables credential-stuffing and brute-force attacks at scale |
| CSRF on state-changing endpoints | A01:2021 (access control) / historically its own category | Less common now due to modern framework defaults (SameSite cookies), but still real when defaults are overridden or an older framework is in use |

## IDOR — concrete real-world exploit shape

The pattern that shows up repeatedly in real disclosed vulnerabilities:

```
GET /api/invoices/1001   → returns invoice 1001 (belongs to the caller)
GET /api/invoices/1002   → SHOULD 403, but returns invoice 1002 (belongs to someone else)
```

An attacker doesn't need to guess IDs cleverly — sequential or predictable IDs mean simply incrementing the number in a request they're already authorized to make for their *own* resource. This is why the check in SKILL.md is "every lookup by ID," not "every lookup by ID that seems sensitive" — even a seemingly low-value resource (a comment, a profile field) being IDOR-exposed can be chained with other information for a larger attack, and there's no reliable way to know in advance which resource an attacker will find valuable.

## Privilege escalation — the specific field-origin check

The distinguishing question for this category isn't "does the endpoint have a role field" — it's **where does the role/permission value in the request actually come from**:

```js
// VULNERABLE: role comes from client-supplied request body
const { name, email, role } = req.body;
await db.users.update(req.user.id, { name, email, role });

// SAFE: role is never read from client input on a self-service endpoint
const { name, email } = req.body;
await db.users.update(req.user.id, { name, email });
```

The vulnerable version doesn't need a "confused" auth check to exploit — `requireAuth` correctly confirms the caller is logged in; the bug is entirely in accepting a privileged field from user-controlled input on an endpoint meant for self-service profile updates. This is why the SKILL.md check specifically calls out "never settable from user-supplied request data on a self-service endpoint," not "check that a permission check exists" — a permission check on the endpoint itself doesn't help when the vulnerability is about what data reaches the database write, not who's allowed to call the endpoint.

## Session/token real-world failure: XSS + localStorage

Storing an auth token in `localStorage` (vs. an `HttpOnly` cookie) is a specific, well-documented compounding risk: `localStorage` is readable by any JavaScript running on the page, including injected script from an XSS vulnerability elsewhere in the same application. An `HttpOnly` cookie is not readable by JavaScript at all, meaning an XSS vulnerability elsewhere in the app can't directly steal the session token even if it can do other damage. This is why the check exists independently of whether the application currently has a known XSS bug — it's about limiting the blast radius of a *future* one, since XSS vulnerabilities are common enough across the industry that "we don't have one now" isn't a durable safety argument.

## Rate limiting — why it matters even with strong passwords

Rate limiting on login isn't primarily about stopping a single attacker guessing one account's password (a strong password resists that regardless) — it's about **credential stuffing**: an attacker with a large list of real username/password pairs leaked from an unrelated breach, trying each pair against this application's login endpoint at scale, relying on password reuse across sites. Rate limiting (and CAPTCHA/account lockout after repeated failures) is the primary defense against this specific, extremely common attack pattern, independent of how strong any individual user's password is.
