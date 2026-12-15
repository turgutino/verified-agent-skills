# Formula Verification & CSV Injection — Deep Reference

Supplementary detail for `excel-toolkit`. `scripts/verify_formulas.py` and `scripts/scan_formula_injection.py` automate the checks below.

## Why cached values can silently lie

A `.xlsx` file stores two things for a formula cell: the formula text (`<f>SUM(B1:B3)</f>`) and a **cached value** (`<v>60</v>`) — the last result Excel computed. Tools that read xlsx files without a full formula engine (openpyxl included) show the **cached value**, not a fresh computation. This cached value goes stale whenever:

- The formula was edited but the file was saved by a tool that doesn't recompute (openpyxl writing a new formula leaves the cached value empty or unset).
- A referenced cell's value changed after the formula was last computed by a real spreadsheet app, and the file was then saved by something that doesn't recalculate (some automation pipelines do this).
- The formula was copy-pasted from elsewhere with the old cached value carried along.

`verify_formulas.py` catches exactly this: it independently recomputes simple `SUM`/`AVERAGE`/`COUNT`/`MIN`/`MAX` formulas from the actual referenced cell values and flags any mismatch against the cached value — which is the only way to know the displayed number is actually still correct without opening the file in a real spreadsheet application.

**Scope limit, stated plainly**: only single-range, single-function formulas are covered (`=SUM(B1:B10)`, not `=SUM(B1:B10)+C1` or `=IF(...)` or cross-sheet references). Anything outside that shape is reported as `not_independently_verified` — never silently assumed correct.

## CSV/Formula injection — the actual attack

Per OWASP's CSV Injection guidance, a cell value starting with `=`, `+`, `-`, or `@` can be interpreted as a formula/command trigger by some spreadsheet applications when the file is opened — even if the file is a plain `.csv` with no formula support of its own; the *application* opening it (Excel, LibreOffice) is what interprets the leading character. The classic payload uses DDE (Dynamic Data Exchange) to launch a command:

```
=cmd|'/c calc'!A1
```

This isn't theoretical — it's a well-documented, real technique used in phishing/malware campaigns via CSV exports (bug bounty reports, security advisories going back years).

**Why leading `-` and `+` are flagged even for legitimate-looking content** (e.g. `-5% off`): the risk isn't about author intent, it's about what the *opening application* does with that leading character — it can't tell "a minus sign starting a price note" from "a formula trigger" any more than the scanner can. `scan_formula_injection.py` flags all four OWASP-documented trigger characters unconditionally; the fix (prefixing with `'` to force text interpretation) is harmless for genuinely non-formula content and actually protective for genuinely dangerous content — there's no legitimate reason to leave the ambiguity in place.

## Using the scripts

```bash
python scripts/verify_formulas.py path/to/workbook.xlsx
python scripts/scan_formula_injection.py path/to/data.csv    # or .xlsx
```

Run `scan_formula_injection.py` on any spreadsheet/CSV being imported from an external/untrusted source (a user upload, a third-party export) before treating its content as safe to re-export or display. Run `verify_formulas.py` after generating or editing any workbook with formulas, before telling the user the numbers are correct.
