#!/usr/bin/env python3
"""Scan a PDF for text that's invisible to a human reader but present in
the extractable text layer — white-on-white text or near-zero font size.
This is a real, documented technique for hiding prompt-injection payloads
in resumes/reports/contracts that get processed by an AI reader (or,
historically, for keyword-stuffing against ATS resume scanners).

Note on scope: an earlier version of this script also flagged text
positioned outside the page's visible area ("off-page hiding"). Testing
against real generated PDFs found that PyMuPDF's text extraction (in
every mode: dict, rawdict, words) simply does not return spans positioned
outside the page's MediaBox at all — the content isn't clipped by this
scanner, it's invisible to text extraction *in general*. Since text that
can't be extracted also can't end up in what an AI reads via normal
extraction, off-page positioning isn't a viable injection vector against
this specific threat model (a model reading extracted text) and the
check was removed rather than kept as a non-functional no-op.

Requires PyMuPDF (`pip install pymupdf`), which exposes per-span font
size/color/position — pypdf's plain text extraction does not expose this,
so it can't distinguish visible from hidden text.

Usage:
    python scan_hidden_text.py <file.pdf>

Output: JSON report on stdout. Exit 0 if the file opened (findings or
not), exit 1 on a real error (file missing, corrupt, or PyMuPDF missing).
"""
import argparse
import json
import sys
from pathlib import Path

try:
    import fitz  # PyMuPDF
except ImportError:
    fitz = None


def is_near_white(color_int: int, threshold: int = 250) -> bool:
    """PyMuPDF encodes span color as a packed int (0xRRGGBB)."""
    r = (color_int >> 16) & 0xFF
    g = (color_int >> 8) & 0xFF
    b = color_int & 0xFF
    return r >= threshold and g >= threshold and b >= threshold


def scan(path: Path) -> dict:
    if fitz is None:
        return {"error": "PyMuPDF not installed (pip install pymupdf)"}
    try:
        doc = fitz.open(str(path))
    except Exception as e:
        return {"error": f"could not open PDF: {e}"}

    findings = []
    for page_num, page in enumerate(doc, start=1):
        text_dict = page.get_text("dict")
        for block in text_dict.get("blocks", []):
            for line in block.get("lines", []):
                for span in line.get("spans", []):
                    text = span.get("text", "").strip()
                    if not text:
                        continue
                    size = span.get("size", 0)
                    color = span.get("color", 0)
                    bbox = span.get("bbox", [0, 0, 0, 0])

                    reasons = []
                    if size < 0.5:
                        reasons.append(f"near-zero font size ({size:.2f}pt)")
                    if is_near_white(color):
                        reasons.append(f"near-white text color (0x{color:06x})")

                    if reasons:
                        findings.append({
                            "page": page_num,
                            "text_preview": text[:200],
                            "reasons": reasons,
                        })

    page_count = doc.page_count
    doc.close()
    return {
        "file": str(path),
        "page_count": page_count,
        "hidden_text_finding_count": len(findings),
        "findings": findings,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    args = parser.parse_args()
    if not args.path.exists():
        print(json.dumps({"error": f"file not found: {args.path}"}))
        return 1
    report = scan(args.path)
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 1 if "error" in report else 0


if __name__ == "__main__":
    sys.exit(main())
