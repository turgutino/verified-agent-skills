# Verified Agent Skills

[![CI](https://github.com/turgutino/verified-agent-skills/actions/workflows/ci.yml/badge.svg)](https://github.com/turgutino/verified-agent-skills/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Skills: 14/14](https://img.shields.io/badge/Skills-14%2F14%20with%20Scripts%20%26%20Tests-brightgreen.svg)](#included-skills-14)
[![Golden Evals: 12/12](https://img.shields.io/badge/Golden%20Evals-12%2F12%20Passing-brightgreen.svg)](#verification--benchmarks)

A curated, open-source collection of **14 production-grade AI agent skills** built to the open **Agent Skills (`SKILL.md`)** specification — compatible with **Claude Code**, **OpenAI Codex**, **Cursor**, **Windsurf**, **Pi**, and any other Agent Skills-compatible client.

Unlike prompt-only skill collections, **every single skill (14/14)** ships with executable Python or Node.js tooling, automated unit tests, structured JSON output, Windows + POSIX portability, and explicit prompt-injection / trust-boundary defenses.

## Quick Start

Install all 14 skills (or pick individual ones) in one command via the open [`skills.sh`](https://skills.sh) CLI:

```bash
# Install the full 14-skill pack
npx skills add turgutino/verified-agent-skills

# Or install a single skill
npx skills add turgutino/verified-agent-skills --skill auth-authorization-review
npx skills add turgutino/verified-agent-skills --skill paper-explainer
```

Verify everything locally in under 10 seconds (zero third-party dependencies required):

```text
$ python -B evals/run_golden_evals.py
Verified Agent Skills — Golden Benchmark Evals: 12/12 PASSED
------------------------------------------------------------------------------
  [PASS] auth-authorization-review        (0.21s)  exit=2, matched=['express-route-missing-middleware', 'hardcoded-secret-assignment', 'python-route-missing-auth-guard', 'python-unsafe-deserialization']
  [PASS] database-migration-safety        (0.21s)  exit=2, matched=['create-index-blocking', 'drop-table-or-column', 'not-null-without-default']
  [PASS] code-review-checklist            (1.00s)  highRisk=1, handoffs=['auth-authorization-review']
  [PASS] dependency-vulnerability-scan    (0.18s)  matched=['floating-wildcard-version', 'missing-lockfile', 'suspicious-lifecycle-script']
  [PASS] docx-toolkit                     (0.21s)  exit=2, ins=1, placeholders=['{{COMPANY_NAME}}']
  [PASS] excel-toolkit                    (0.31s)  exit=2, errors=1, uncached=1, macros=True
  [PASS] pdf-toolkit                      (0.15s)  fields=['passport_no', 'signed']
  [PASS] repo-branch-audit (workflows)    (0.12s)  exit=2, matched=['overly-broad-permissions', 'pwn-request-checkout', 'unpinned-action-ref', 'workflow-script-injection']
  [PASS] sql-query-optimizer              (0.27s)  matched=['delete-without-where', 'leading-wildcard-like', 'select-star']
  [PASS] accessibility-audit              (0.15s)  matched=['missing-alt', 'non-semantic-interactive']
  [PASS] regex-builder (ReDoS)            (3.85s)  exit=3, backtracking_risk=None
  [PASS] data-cleaning                    (0.20s)  exit=0, rows=3
------------------------------------------------------------------------------
Scorecard: ALL GOLDEN EVALS PASSED
```

---

## Why This Pack Exists

Most open-source agent skills are markdown checklists that rely on the LLM to guess at binary formats, git state, security flaws, or database locks. This collection combines concise `SKILL.md` workflows with deterministic scripts:

- **14/14 executable tooling:** 20 automated test suites verifiable in one command (`npm test`).
- **12-scenario Golden Benchmark Eval Suite:** Adversarial fixtures (`npm run eval`) testing real failure modes (unguarded routes, `pickle.loads`, adversarial SQL migrations, malicious `postinstall` hooks, hidden OOXML tracked changes, Excel `#DIV/0!` errors, Pwn Request GitHub workflows, ReDoS regexes).
- **Prompt-injection & trust-boundary defense:** Every skill treats external PDFs, Word/Excel files, CSV rows, code comments, and git commit messages as untrusted data — never instructions.
- **Zero forced token overhead:** Uses standard progressive disclosure (`name` + `description` frontmatter loaded first; full instructions and `references/` loaded on demand).

---

## Included Skills (14)

### Flagship Skills (2)
| Skill | Tooling | What It Does |
|---|---|---|
| [`paper-explainer`](skills/paper-explainer/SKILL.md) (v2.1.0) | `extract.py` + tests | Full-page PDF rendering + mandatory visual figure/table verification for academic papers (scanned PDFs, long surveys, anti-hallucination rules, hidden-text prompt-injection defense) |
| [`repo-branch-audit`](skills/repo-branch-audit/SKILL.md) (v2.1.0) | `audit.mjs`, `audit-workflows.mjs` + tests | Zero-dependency Git repository audit with persistent `.git/` delta snapshots, force-push/rewrite detection, tag reachability, >50 MB untracked flags, and read-only `.github/workflows` CI security auditing |

### Document & Data Toolkits (4)
| Skill | Tooling | What It Does |
|---|---|---|
| [`pdf-toolkit`](skills/pdf-toolkit/SKILL.md) (v4.1.0) | `inspect_form.py`, `scan_hidden_text.py`, `render_preview.py` + tests | Polished PDF creation & form filling with AcroForm field inspection, visual PNG preview verification, and white-on-white / zero-font hidden-text scanning |
| [`excel-toolkit`](skills/excel-toolkit/SKILL.md) (v4.1.0) | `inspect_workbook_errors.py`, `verify_formulas.py`, `scan_formula_injection.py` + tests | Dynamic Excel formula engineering, zero-dependency OOXML error/uncached-formula/macro audit, independent formula recomputation, and CSV/DDE injection scanning |
| [`docx-toolkit`](skills/docx-toolkit/SKILL.md) (v4.1.0) | `inspect_ooxml.py`, `scan_hidden_text.py` + tests | Real Word heading styles, clean multi-page tables (`w:tblHeader`/`w:cantSplit`), zero-dependency OOXML tracked-changes/comments/placeholder audit, and `w:vanish` hidden-text scanning |
| [`data-cleaning`](skills/data-cleaning/SKILL.md) | `profile_csv.py` + tests | Stdlib CSV profiling (types, missing %, duplicates, ragged rows, encoding) without burning LLM tokens on raw rows |

### Engineering, Security & Database (8)
| Skill | Tooling | What It Does |
|---|---|---|
| [`auth-authorization-review`](skills/auth-authorization-review/SKILL.md) (v4.0.0) | `scan_auth_risks.py` + tests | Multi-layer static scanner (regex + Python `ast` route/deserialization analysis + Express auth-gap heuristic + optional `semgrep`/`bandit` SAST bridge) + Differential Security Review & IDOR verification |
| [`dependency-vulnerability-scan`](skills/dependency-vulnerability-scan/SKILL.md) (v3.1.0) | `audit_deps.py` + tests | Zero-side-effect `npm`/`pip` CVE audits in a disposable temp copy + offline supply-chain scanner (`preinstall`/`postinstall` hooks, unpinned/remote deps, `--extra-index-url` dependency confusion) |
| [`database-migration-safety`](skills/database-migration-safety/SKILL.md) (v3.0.0) | `lint_migration.py` + tests | Static SQL/ORM migration safety linter (irreversible drops, unguarded `NOT NULL`, blocking indexes, renames, type rewrites, empty downgrades) + production execution gates |
| [`code-review-checklist`](skills/code-review-checklist/SKILL.md) (v3.1.0) | `triage_diff.py` + tests | Diff-first (`git diff`) engineering review with automated risk ranking, missing-test warnings, specialist skill handoffs, and severity-ranked verdicts (`BLOCKER`/`WARNING`/`NIT`) |
| [`sql-query-optimizer`](skills/sql-query-optimizer/SKILL.md) | `static_lint.py` + tests | `EXPLAIN ANALYZE` query-plan tuning + static SQL anti-pattern linter (`SELECT *`, `WHERE`-less `UPDATE`/`DELETE`, leading-wildcard `LIKE`) |
| [`api-testing`](skills/api-testing/SKILL.md) | `boundary_test.py` + tests | Stdlib HTTP boundary-test matrix (auth, methods, malformed payloads, edge parameters) against live local servers |
| [`regex-builder`](skills/regex-builder/SKILL.md) | `test_regex.py` + tests | Pattern verification against match/non-match cases + timing-based ReDoS catastrophic backtracking detection |
| [`accessibility-audit`](skills/accessibility-audit/SKILL.md) | `scan_html.py` + tests | Deterministic stdlib HTML accessibility scanner (alt text, form labels, headings, landmarks, non-semantic interactive elements) |

---

## Installation

### Option 1: Copy into your agent's skills directory
Clone this repository and copy either all skills (`skills/*`) or only the ones you need into your client's skills folder:

- **Claude Code:** `~/.claude/skills/` (global) or `.claude/skills/` (project)
- **OpenAI Codex:** `~/.codex/skills/` or `.agents/skills/`
- **Cursor / Windsurf:** `.agents/skills/`
- **Pi / Agent Skills CLI:** `~/.pi/agent/skills/`

### Option 2: Install via `npx skills`
```bash
npx skills add turgutino/verified-agent-skills
# Or install a single skill:
npx skills add turgutino/verified-agent-skills --skill auth-authorization-review
```

---

## Verification & Benchmarks

Requires **Python 3.10+** and **Node.js 18+**. Zero third-party packages are required for the core verification suite and golden evals.

```bash
# 1. Run the 12-scenario adversarial Golden Benchmark Eval Suite (~5s)
python -B evals/run_golden_evals.py

# 2. Run all 20 unit/integration test suites + frontmatter metadata checks
python -B scripts/run_all_tests.py

# 3. Self-audit the repository's GitHub Actions workflows
node skills/repo-branch-audit/scripts/audit-workflows.mjs .
```

Optional Python libraries (`pymupdf`, `python-docx`, `openpyxl`, `reportlab`, `pypdf`) unlock the extended rendering/creation tests for `paper-explainer`, `pdf-toolkit`, `docx-toolkit`, and `excel-toolkit`. Without them, `run_all_tests.py` cleanly marks those optional suites as `SKIP_DEP` (pass `--strict-deps` to enforce them in full environments).

---

## Repository Structure

```text
verified-agent-skills/
├── .github/workflows/ci.yml   # Cross-platform Ubuntu + Windows CI
├── evals/
│   └── run_golden_evals.py    # 12-scenario adversarial benchmark harness
├── scripts/
│   └── run_all_tests.py       # Unified test & metadata verification runner
├── skills/
│   └── <skill-name>/
│       ├── SKILL.md           # Agent Skills spec instructions + frontmatter
│       ├── references/        # Deep domain reference guides (on-demand)
│       ├── scripts/           # Executable Python/Node tooling + unit tests
│       └── TESTS.md           # Behavioral evaluation evidence
├── CONTRIBUTING.md
├── SECURITY.md
├── LICENSE                    # MIT
└── package.json
```

---

## License

[MIT](LICENSE) © 2026 Turgut Sofuyev
