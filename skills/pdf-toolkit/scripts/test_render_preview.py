#!/usr/bin/env python3
"""Self-tests for render_preview.py."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from render_preview import render_pdf_preview


class RenderPreviewTests(unittest.TestCase):
    def test_missing_file_returns_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            res = render_pdf_preview(Path(tmp) / "missing.pdf", Path(tmp) / "out")
            self.assertIn("error", res)

    def test_renders_generated_pdf_if_pymupdf_installed(self) -> None:
        try:
            import fitz
        except ImportError:
            self.skipTest("pymupdf not installed")

        with tempfile.TemporaryDirectory() as tmp:
            pdf_path = Path(tmp) / "sample.pdf"
            out_dir = Path(tmp) / "previews"
            doc = fitz.open()
            for i in range(3):
                page = doc.new_page(width=400, height=300)
                page.insert_text((40, 60), f"Preview page {i + 1}")
            doc.save(str(pdf_path))
            doc.close()

            res = render_pdf_preview(pdf_path, out_dir, max_pages=2, dpi=96)
            self.assertNotIn("error", res)
            self.assertEqual(res["totalPages"], 3)
            self.assertEqual(res["renderedCount"], 2)
            self.assertTrue(res["truncated"])
            self.assertEqual(res["failures"], [])
            for page_info in res["pages"]:
                img = Path(page_info["imagePath"])
                self.assertTrue(img.is_file())
                self.assertGreater(img.stat().st_size, 100)


if __name__ == "__main__":
    unittest.main()
