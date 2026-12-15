#!/usr/bin/env python3
"""Inspect AcroForm fields in a PDF so agents never guess field names or types.

Uses `pypdf` when installed; falls back cleanly to a zero-dependency stdlib PDF
dictionary parser for uncompressed AcroForm field objects when `pypdf` is absent.

Usage:
    python inspect_form.py <file.pdf>

Prints a JSON report of fields (name, type, value, options) to stdout.
Exit codes:
    0 - PDF inspected successfully
    1 - file not found or invalid PDF
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

FIELD_TYPE_MAP = {
    "/Tx": "text",
    "/Btn": "button_or_checkbox",
    "/Ch": "choice",
    "/Sig": "signature",
}


def _inspect_with_pypdf(path: Path) -> dict | None:
    try:
        from pypdf import PdfReader
    except ImportError:
        return None

    try:
        reader = PdfReader(str(path))
        raw_fields = reader.get_fields() or {}
    except Exception as exc:
        return {"error": f"pypdf failed to read PDF: {exc}"}

    fields: list[dict] = []
    for name, meta in sorted(raw_fields.items()):
        ft_raw = str(meta.get("/FT", ""))
        val = meta.get("/V")
        opts = meta.get("/Opt")
        fields.append(
            {
                "name": str(name),
                "type": FIELD_TYPE_MAP.get(ft_raw, ft_raw or "unknown"),
                "value": None if val is None else str(val),
                "options": [str(o) for o in opts] if isinstance(opts, (list, tuple)) else [],
            }
        )

    return {
        "file": str(path),
        "backend": "pypdf",
        "isEncrypted": bool(reader.is_encrypted),
        "pageCount": len(reader.pages),
        "fieldCount": len(fields),
        "fields": fields,
    }


OBJ_DICT_RE = re.compile(rb"<<(.*?)>>", re.DOTALL)
FT_RE = re.compile(rb"/FT\s*(/[A-Za-z]+)")
T_RE = re.compile(rb"/T\s*\(([^)]*)\)")
V_STR_RE = re.compile(rb"/V\s*(?:\(([^)]*)\)|(/[A-Za-z0-9._-]+))")


def _inspect_stdlib_fallback(path: Path) -> dict:
    raw = path.read_bytes()
    if not raw.startswith(b"%PDF-"):
        return {"error": f"Not a valid PDF file (missing %PDF- header): {path}"}

    fields: list[dict] = []
    seen: set[str] = set()
    for m in OBJ_DICT_RE.finditer(raw):
        body = m.group(1)
        t_match = T_RE.search(body)
        ft_match = FT_RE.search(body)
        if not t_match or not ft_match:
            continue
        name = t_match.group(1).decode("latin-1", errors="replace")
        if name in seen:
            continue
        seen.add(name)
        ft_raw = ft_match.group(1).decode("ascii", errors="replace")
        v_match = V_STR_RE.search(body)
        val: str | None = None
        if v_match:
            val_bytes = v_match.group(1) if v_match.group(1) is not None else v_match.group(2)
            if val_bytes is not None:
                val = val_bytes.decode("latin-1", errors="replace")
        fields.append(
            {
                "name": name,
                "type": FIELD_TYPE_MAP.get(ft_raw, ft_raw),
                "value": val,
                "options": [],
            }
        )

    return {
        "file": str(path),
        "backend": "stdlib-fallback",
        "note": "pypdf not installed; scanned uncompressed PDF field dictionaries (install pypdf for compressed object streams)",
        "fieldCount": len(fields),
        "fields": fields,
    }


def inspect_pdf_form(path: Path) -> dict:
    if not path.is_file():
        return {"error": f"PDF file not found: {path}"}
    pypdf_report = _inspect_with_pypdf(path)
    if pypdf_report is not None:
        return pypdf_report
    return _inspect_stdlib_fallback(path)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Inspect PDF AcroForm fields.")
    parser.add_argument("pdf", type=Path, help="Path to PDF file")
    args = parser.parse_args(argv)

    report = inspect_pdf_form(args.pdf)
    print(json.dumps(report, indent=2))
    return 1 if "error" in report else 0


if __name__ == "__main__":
    raise SystemExit(main())
