#!/usr/bin/env python3
"""Render PDF pages to PNG previews for visual layout verification.

Usage:
    python render_preview.py <input.pdf> --out <output_dir> [--max-pages 10] [--dpi 150]

Prints a JSON manifest to stdout with rendered image paths and any page errors.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def render_pdf_preview(
    pdf_path: Path,
    output_dir: Path,
    max_pages: int = 10,
    dpi: int = 150,
) -> dict:
    if not pdf_path.is_file():
        return {"error": f"PDF file not found: {pdf_path}"}
    try:
        import fitz  # PyMuPDF
    except ImportError:
        return {"error": "PyMuPDF (pymupdf) is not installed. Install with: pip install pymupdf"}

    output_dir.mkdir(parents=True, exist_ok=True)
    rendered = []
    failures = []
    safe_dpi = max(72, min(300, int(dpi)))
    zoom = safe_dpi / 72.0
    matrix = fitz.Matrix(zoom, zoom)

    try:
        doc = fitz.open(str(pdf_path))
    except Exception as exc:
        return {"error": f"Could not open PDF: {exc}"}

    try:
        total_pages = len(doc)
        limit = total_pages if max_pages <= 0 else min(total_pages, max_pages)
        for index in range(limit):
            page_num = index + 1
            out_path = output_dir / f"page-{page_num:03d}.png"
            try:
                pix = doc[index].get_pixmap(matrix=matrix, alpha=False)
                pix.save(str(out_path))
                rendered.append(
                    {
                        "page": page_num,
                        "imagePath": str(out_path),
                        "width": pix.width,
                        "height": pix.height,
                    }
                )
            except Exception as exc:
                failures.append({"page": page_num, "reason": str(exc)})
    finally:
        doc.close()

    return {
        "pdfPath": str(pdf_path),
        "totalPages": total_pages,
        "renderedCount": len(rendered),
        "truncated": total_pages > limit,
        "pages": rendered,
        "failures": failures,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Render PDF pages to PNG previews.")
    parser.add_argument("pdf", type=Path, help="Path to PDF file")
    parser.add_argument("--out", type=Path, required=True, help="Output directory for PNG files")
    parser.add_argument("--max-pages", type=int, default=10, help="Maximum pages to render (0 = all)")
    parser.add_argument("--dpi", type=int, default=150, help="Render resolution (72-300)")
    args = parser.parse_args(argv)

    result = render_pdf_preview(args.pdf, args.out, max_pages=args.max_pages, dpi=args.dpi)
    print(json.dumps(result, indent=2))
    return 1 if "error" in result else 0


if __name__ == "__main__":
    raise SystemExit(main())
