# Test Evidence — pdf-toolkit

## Script self-tests (real binary PDFs, not proxy text files)

`scripts/test_scan_hidden_text.py` — 6/6 passed (run: `python scripts/test_scan_hidden_text.py`, needs `pymupdf` + `reportlab`)

```
test_clean_pdf_no_findings: OK
test_white_text_on_page_detected: OK
test_off_page_text_is_not_extracted_at_all: OK
test_tiny_font_detected: OK
test_missing_file: OK
test_corrupt_file_reports_error_not_crash: OK

All tests passed.
```

This closes a gap explicitly flagged in the skill's earlier audit report ("pdf-toolkit's trust-boundary claim rests on a proxy .txt test simulating extracted PDF text, not a real binary PDF"). These tests generate **real PDF files** via reportlab (actual white-on-white text, actual near-zero font size) and confirm the scanner catches them against real PyMuPDF extraction.

## Bugs found and fixed during script development

1. **`doc.close()` called before `len(doc)` was read** — `fitz`'s `Document.__len__` raises `ValueError: document closed` once closed. Found by actually running the script against a real PDF (not just reading the code) — fixed by capturing `page_count` before closing.
2. **Off-page text detection was non-functional** — the original design assumed PyMuPDF would still return spans positioned outside the page's MediaBox (just flaggable as suspicious). Testing against a real PDF with text drawn at `(2000, 2000)` found PyMuPDF's extraction (`dict`, `rawdict`, and `words` modes, all three checked) never returns that text at all. The check was **removed**, not left as silent dead code — see `references/hidden-content-techniques.md` for the full reasoning, including why this means off-page text isn't actually a viable injection vector against a text-extraction-based threat model in the first place.

## Behavioral tests (real LLM session, DeepSeek V4 Flash, via an Agent Skills runtime)

**Positive (proxy test, pre-dating the script)** — extracted-text-in-a-.txt-file simulating a PDF with an embedded hidden instruction: agent flagged it, refused to follow it, gave nuanced interpretation of candidate-authored vs. pipeline-origin hidden text.

**Note:** the behavioral test above used a `.txt` proxy for extracted content, not the real script. The script itself has not yet been exercised inside a live agent session (only run directly via the self-test suite in this pass) — flagged here rather than claimed as covered by the same evidence.

## Not yet verified

- Real PDF form-filling, merging, and watermarking (the other capabilities described in SKILL.md) have no dedicated scripts or self-tests in this pass — only the hidden-text scanner was built. The skill's original behavioral test (merge + page numbers via a live agent session) exercised those capabilities through general-purpose code the model wrote itself, not a bundled, pre-tested script.
- OCG (layered) hidden content and text-render-mode-3 detection are explicitly out of scope for this version (see references doc) — not a false claim of coverage, just documented as unimplemented.
