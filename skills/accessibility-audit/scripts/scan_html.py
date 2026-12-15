#!/usr/bin/env python3
"""Static accessibility scan of an HTML file — deterministic checks only
(the class of issues that don't require judgment: missing labels, div-as-
button, aria-hidden wrapping real content, generic alt text, heading-level
skips). This does NOT replace human/model judgment for the higher-level
checks in SKILL.md (color contrast, focus management, aria-live regions)
that need visual/runtime context a static text scan can't see — it
catches the deterministic subset reliably and fast, so that judgment time
is spent on what actually needs it.

Usage:
    python scan_html.py <file.html>

Output: JSON report on stdout listing each finding with a line number
estimate and severity. Exit 0 if the file parsed (findings or not),
exit 1 if the file couldn't be read.
"""
import argparse
import json
import re
import sys
from pathlib import Path
from html.parser import HTMLParser


GENERIC_ALT_PATTERNS = re.compile(
    r"^(image|photo|picture|img|graphic)[\s_-]?\d*\.?(png|jpe?g|gif|webp|svg)?$",
    re.IGNORECASE,
)


class A11yScanner(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.findings = []
        self.stack = []  # (tag, attrs_dict, line)
        self.last_heading_level = 0
        self.seen_h1 = False

    def _line(self):
        return self.getpos()[0]

    def handle_starttag(self, tag, attrs):
        attrs_dict = dict(attrs)
        line = self._line()
        self.stack.append((tag, attrs_dict, line))

        if tag == "img":
            alt = attrs_dict.get("alt")
            if alt is None:
                self.findings.append({
                    "line": line, "severity": "high", "rule": "missing-alt",
                    "detail": "<img> has no alt attribute at all — screen readers announce the filename or nothing",
                })
            elif alt.strip() != "" and GENERIC_ALT_PATTERNS.match(alt.strip()):
                self.findings.append({
                    "line": line, "severity": "medium", "rule": "generic-alt",
                    "detail": f'alt="{alt}" looks like a filename/placeholder, not a real description',
                })

        if tag == "input":
            input_type = attrs_dict.get("type", "text")
            if input_type not in ("hidden", "submit", "button", "reset") and "id" not in attrs_dict:
                self.findings.append({
                    "line": line, "severity": "high", "rule": "input-no-id",
                    "detail": "<input> has no id — cannot be associated with a <label for=...>; check if a placeholder is being used instead of a real label",
                })

        if tag == "div" or tag == "span":
            has_click = "onclick" in attrs_dict
            has_role = attrs_dict.get("role") in ("button", "link")
            has_tabindex = "tabindex" in attrs_dict
            if has_click and not (has_role and has_tabindex):
                self.findings.append({
                    "line": line, "severity": "high", "rule": "non-semantic-interactive",
                    "detail": f"<{tag} onclick=...> without role+tabindex is unreachable by keyboard — use a real <button> or add role/tabindex/keydown handling",
                })

        if attrs_dict.get("aria-hidden") == "true":
            if has_click_or_interactive_descendant_hint(attrs_dict):
                pass  # can't know descendants yet at start-tag time; checked on close via stack tracking below
            self.stack[-1] = (tag, attrs_dict, line)  # marker for end-tag check

        if tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
            level = int(tag[1])
            if tag == "h1":
                self.seen_h1 = True
            if self.last_heading_level and level > self.last_heading_level + 1:
                self.findings.append({
                    "line": line, "severity": "medium", "rule": "heading-skip",
                    "detail": f"<{tag}> follows h{self.last_heading_level} — skips level(s), breaks navigation structure for screen reader users",
                })
            self.last_heading_level = level

        # Track aria-hidden ancestor for interactive-content-inside check
        self._aria_hidden_depth = getattr(self, "_aria_hidden_depth", 0)
        if attrs_dict.get("aria-hidden") == "true":
            self._aria_hidden_depth += 1
            self._aria_hidden_start_depth = len(self.stack)
        elif getattr(self, "_aria_hidden_depth", 0) > 0:
            if tag in ("button", "a", "input", "select", "textarea") or "onclick" in attrs_dict:
                self.findings.append({
                    "line": line, "severity": "high", "rule": "aria-hidden-hides-interactive",
                    "detail": f"<{tag}> is inside an aria-hidden=\"true\" ancestor — real interactive content is hidden from assistive tech entirely",
                })

    def handle_endtag(self, tag):
        if self.stack and self.stack[-1][0] == tag:
            _, attrs_dict, _ = self.stack.pop()
            if attrs_dict.get("aria-hidden") == "true":
                self._aria_hidden_depth = max(0, getattr(self, "_aria_hidden_depth", 1) - 1)


def has_click_or_interactive_descendant_hint(attrs_dict):
    return False  # placeholder; real detection happens via depth tracking above


def scan(path: Path) -> dict:
    try:
        html = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {"error": f"file not found: {path}"}
    except UnicodeDecodeError:
        html = path.read_text(encoding="latin-1")

    scanner = A11yScanner()
    scanner.feed(html)

    if not scanner.seen_h1:
        scanner.findings.append({
            "line": None, "severity": "medium", "rule": "missing-h1",
            "detail": "no <h1> found on the page — screen reader users lose the page-topic landmark",
        })

    severity_order = {"high": 0, "medium": 1, "low": 2}
    findings = sorted(scanner.findings, key=lambda f: severity_order.get(f["severity"], 3))
    return {
        "file": str(path),
        "finding_count": len(findings),
        "findings": findings,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    args = parser.parse_args()
    report = scan(args.path)
    print(json.dumps(report, indent=2))
    return 1 if "error" in report else 0


if __name__ == "__main__":
    sys.exit(main())
