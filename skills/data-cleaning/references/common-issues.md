# Common Data Quality Issues — Deep Reference

This is supplementary detail for `data-cleaning`'s SKILL.md. Read this when a specific issue needs deeper handling than the summary table covers.

## Missing values — the three real meanings

A blank cell is ambiguous. Before choosing a fix, determine which of these it actually is:

| Meaning | Example | Right fix |
|---|---|---|
| **Zero / none** | `discount_amount` blank on a full-price order | Impute `0`, not null |
| **Unknown** | `middle_name` blank because it wasn't collected | Leave as null/NaN — do not impute a fake value |
| **Not applicable** | `spouse_name` blank because the person is unmarried | Leave as null, but consider a separate `marital_status` column already encodes this, so the blank is expected and not a data quality issue at all |

Getting this wrong is worse than leaving the ambiguity visible: imputing `0` for "unknown" silently understates values in any downstream `SUM`/`AVERAGE`; imputing "unknown" as `0` for a currency field can make a customer look like they paid nothing when the real answer is "we don't know."

## Duplicate detection — exact vs. fuzzy

`profile_csv.py`'s duplicate count is **exact match only** (same values in every column). Real-world duplicates are often *not* exact:

- Same customer, different casing/whitespace: `"John Smith"` vs `"john  smith"` — normalize (trim, lowercase, collapse whitespace) *before* dedup, not as a separate later step, or the dedup pass misses them.
- Same entity, different formatting: `"555-1234"` vs `"(555) 1234"` for a phone number — needs field-specific normalization (strip non-digits) before comparison.
- Genuinely different entities that happen to share a name — do not dedupe on name alone if a more specific identifier (email, customer ID) is available; a name match alone produces false-positive merges.

## Encoding issues — mojibake diagnosis

When `encoding_decoded_cleanly` is `false`, the file wasn't actually written in the encoding assumed. Common real patterns:

- **UTF-8 file read as Latin-1** (or vice versa): produces recognizable garbage like `Ã©` where `é` should be — this is the classic "mojibake" pattern, fixable by re-decoding with the correct source encoding, not by hand-editing the garbled text.
- **Windows-1252 vs UTF-8**: smart quotes (`"`/`"`) and em-dashes from Word/Excel exports often trigger this — Excel's "CSV UTF-8" export option exists precisely because plain "CSV" export on Windows historically used the system codepage, not UTF-8.
- **BOM (byte-order mark) at file start**: some tools (older Excel) prepend `\xef\xbb\xbf` to UTF-8 files; a naive read leaves a stray invisible character on the first header name, causing an entity that should match to silently not match (e.g. `﻿name` != `name`).

## Type coercion pitfalls

- A column that's `"int"` for 9,999 rows and `"string"` for 1 row is not "mostly numeric, ignore the outlier" — that one row is telling you something (a data entry error, a special sentinel value like `"N/A"` mixed into a numeric column, or a genuinely different record type that shouldn't be in this table at all). Look at it before deciding.
- Leading zeros lost on "numeric-looking" IDs: a ZIP code `"02134"` or an account number `"00123"` read as a number becomes `2134`/`123` — these should usually stay as strings even though every character is a digit; check whether a column is an *identifier* (never used in arithmetic) before letting a type-detector call it numeric.
- Date columns in multiple formats within the same column (`2026-01-15`, `01/15/2026`, `15-Jan-2026`) — normalize to one ISO format explicitly per-row rather than a blanket parse that silently mis-parses ambiguous dates like `03/04/2026` (March 4th or April 3rd, depending on locale assumption).

## Using `profile_csv.py`

```bash
python scripts/profile_csv.py path/to/data.csv
python scripts/profile_csv.py path/to/data.csv --encoding latin-1  # when utf-8 fails
```

Run this first, before any cleaning decision — it gives the actual counts (missing %, duplicate count, ragged rows, encoding mismatch) that steps 1-2 of the main SKILL.md method call for, instead of eyeballing a sample.
