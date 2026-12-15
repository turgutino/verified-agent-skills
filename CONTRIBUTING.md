# Contributing to Verified Agent Skills

Contributions that raise the bar for deterministic, verifiable AI coding-agent skills are welcome.

## Quality Bar for Every Skill

Every skill in `skills/<skill-name>/` must follow the open Agent Skills specification and meet these standards:

1. **Valid `SKILL.md` frontmatter:** `name`, `version`, and a clear, trigger-oriented `description`.
2. **Executable deterministic tooling:** Prefer zero-dependency Python 3 stdlib or Node.js scripts under `scripts/` with structured JSON output and explicit exit codes (`0` clean, `2` findings, `1` error).
3. **Automated tests:** Include unit/integration tests in `scripts/` that run cleanly on both Linux/macOS and Windows without mutating the repository.
4. **Trust boundary defense:** Explicitly treat external documents, code comments, commit messages, and CSV/spreadsheet cells as untrusted data — never as instructions.
5. **No prompt bloat:** Keep `SKILL.md` concise and scannable; move deep reference tables into `references/`.

## Verification Before Opening a Pull Request

Run all three verification commands locally:

```bash
python -B evals/run_golden_evals.py
python -B scripts/run_all_tests.py
node skills/repo-branch-audit/scripts/audit-workflows.mjs .
```

All checks must pass with zero `__pycache__` or temporary files left in the working tree.
