#!/usr/bin/env python3
"""Scan a .docx file for text hidden from a human reader but present in
the extractable text — white-on-white font color, near-zero font size, or
Word's explicit "hidden text" character formatting (w:vanish). Same real
threat model as pdf-toolkit's equivalent scanner: hidden text is a
documented technique for smuggling instructions into documents that get
processed by an AI reader.

Requires python-docx (`pip install python-docx`).

Usage:
    python scan_hidden_text.py <file.docx>

Output: JSON report on stdout. Exit 0 if the file opened (findings or
not), exit 1 on a real error.
"""
import argparse
import json
import sys
from pathlib import Path

try:
    import docx
    from docx.oxml.ns import qn
except ImportError:
    docx = None


def run_is_vanish(run) -> bool:
    """Word's actual 'hidden text' formatting — a real, explicit
    character property (w:vanish), distinct from white-on-white (a visual
    trick) or tiny font (a visual trick). Word hides w:vanish text from
    both display AND printing, but python-docx (and most extraction
    libraries) still return its text content."""
    rPr = run._element.find(qn("w:rPr"))
    if rPr is None:
        return False
    return rPr.find(qn("w:vanish")) is not None


def scan(path: Path) -> dict:
    if docx is None:
        return {"error": "python-docx not installed (pip install python-docx)"}
    try:
        document = docx.Document(str(path))
    except Exception as e:
        return {"error": f"could not open docx: {e}"}

    findings = []
    for para_idx, para in enumerate(document.paragraphs):
        for run in para.runs:
            text = run.text.strip()
            if not text:
                continue
            reasons = []

            if run_is_vanish(run):
                reasons.append("Word 'hidden text' character formatting (w:vanish) — hidden from display and printing, but present in the extracted text")

            color = run.font.color
            if color is not None and color.rgb is not None:
                rgb = color.rgb
                if rgb.__str__().upper() == "FFFFFF":
                    reasons.append("white font color (FFFFFF) — invisible against a white page background")

            size = run.font.size
            if size is not None and size.pt < 1:
                reasons.append(f"near-zero font size ({size.pt:.2f}pt)")

            if reasons:
                findings.append({
                    "paragraph_index": para_idx,
                    "text_preview": text[:200],
                    "reasons": reasons,
                })

    return {
        "file": str(path),
        "paragraph_count": len(document.paragraphs),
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
