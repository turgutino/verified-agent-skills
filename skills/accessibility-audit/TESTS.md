# Test Evidence — accessibility-audit

## Script self-tests

`scripts/test_scan_html.py` — 9/9 passed (run: `python scripts/test_scan_html.py`)

```
test_clean_page_no_findings: OK
test_missing_alt_detected: OK
test_generic_alt_detected: OK
test_non_semantic_button_detected: OK
test_aria_hidden_wrapping_real_button_detected: OK
test_missing_input_id_detected: OK
test_heading_skip_detected: OK
test_missing_h1_detected: OK
test_missing_file_reports_error: OK

All tests passed.
```

`test_clean_page_no_findings` matters as much as the positive-detection tests: it proves the scanner doesn't false-positive on genuinely correct markup (a real `<label>`+`<input id>` pair, a real `<button>`, non-generic `alt` text) — a scanner that flags everything would be useless regardless of how many real issues it also catches.

## Behavioral tests (real LLM session, DeepSeek V4 Flash, via an Agent Skills runtime)

**Positive** — a checkout form with the exact 3 issues `scan_html.py` now catches automatically (`aria-hidden` wrapping a real "Place Order" button, `alt="image"` generic text, `<div role="button">` for Cancel with no keyboard handling): agent found and fixed all 3, with clear notes on what still needed manual verification (the actual product description for the alt text, whether `cancelOrder()` existed).

**Negative** — "how do I center a div with flexbox" (no a11y review implied): direct answer, no skill overhead triggered.

## Not yet verified

- The `generic-alt` regex pattern is a heuristic (matches filename-shaped text) — it will miss a genuinely unhelpful-but-not-filename-shaped alt text like `alt="picture"` written as a real word rather than a filename pattern... actually that case IS caught (the pattern includes bare words like "picture"), but something like `alt="stuff"` would not be — this remains a judgment call for the model, not something the script claims to catch exhaustively.
- Not tested against a real production-scale HTML file (thousands of elements) for parser performance — `html.parser` is part of the Python standard library and reasonably fast, but no benchmark was run.
