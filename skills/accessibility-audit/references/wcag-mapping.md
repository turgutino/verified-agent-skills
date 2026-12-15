# WCAG Success Criterion Mapping — Deep Reference

Supplementary detail for `accessibility-audit`. `scripts/scan_html.py` automates the deterministic subset of these checks; this doc maps each check to its formal WCAG criterion (useful when the user needs to justify/track compliance) and explains checks the script can't automate.

## What `scan_html.py` catches (deterministic, automated)

| Script rule | WCAG criterion | Why it's automatable |
|---|---|---|
| `missing-alt` | 1.1.1 Non-text Content | Attribute presence is a syntax check |
| `generic-alt` | 1.1.1 Non-text Content | Pattern-matches filename-like alt text; can't verify the alt text is *accurate*, only that it isn't obviously a placeholder |
| `input-no-id` | 1.3.1 Info and Relationships, 3.3.2 Labels or Instructions | An input with no `id` cannot possibly have an associated `<label for=...>` — structural, not judgment-based |
| `non-semantic-interactive` | 2.1.1 Keyboard, 4.1.2 Name, Role, Value | A `<div onclick>` without `role`+`tabindex` is mechanically unreachable by keyboard — this is a fact about the DOM, not a matter of opinion |
| `aria-hidden-hides-interactive` | 4.1.2 Name, Role, Value, 2.1.1 Keyboard | `aria-hidden="true"` on an ancestor of a real interactive element is almost never intentional — it makes the element invisible to assistive tech while remaining visually clickable, a real functional break |
| `heading-skip` | 1.3.1 Info and Relationships | Heading level sequence is directly inspectable from the DOM |
| `missing-h1` | 1.3.1 Info and Relationships, 2.4.6 Headings and Labels | Presence check |

## What the script CANNOT check (needs visual/runtime context or judgment)

These remain in SKILL.md's manual checklist because a static text scan genuinely can't determine them:

| Check | WCAG criterion | Why it needs judgment/runtime |
|---|---|---|
| Color contrast ratio | 1.4.3 Contrast (Minimum) | Requires computed CSS (cascade, inherited colors, opacity) — not visible from raw HTML source alone; needs a rendered-page tool (e.g. a headless browser with computed-style access) |
| Focus indicator visibility | 2.4.7 Focus Visible | `outline: none` in CSS could be replaced by a custom focus style elsewhere in the stylesheet — static HTML scan can't see the full cascade |
| Focus management on modal open/close | 2.4.3 Focus Order | Requires runtime behavior (JS event handling), not visible in static markup |
| `aria-live` region correctness | 4.1.3 Status Messages | Whether a region *should* be live depends on what dynamically updates there at runtime — the script would need to know application behavior, not just markup |
| Whether alt text is *accurate* (vs. just non-generic) | 1.1.1 Non-text Content | Requires actually understanding what the image shows — genuinely needs a model, not a pattern match |
| Reading order matching visual order | 1.3.2 Meaningful Sequence | CSS positioning can visually reorder content in a way the DOM source order doesn't reflect — needs rendering |

## Using `scan_html.py`

```bash
python scripts/scan_html.py path/to/page.html
```

Run this first on any HTML being reviewed — it catches the structural/mechanical issues instantly and precisely, leaving the model's attention for the genuinely judgment-requiring checks (contrast, focus management, content accuracy) in the table above.
