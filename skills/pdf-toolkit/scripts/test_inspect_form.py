#!/usr/bin/env python3
"""Zero-dependency unit tests for inspect_form.py."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from inspect_form import _inspect_stdlib_fallback, inspect_pdf_form, main

MINIMAL_ACROFORM_PDF = (
    b"%PDF-1.4\n"
    b"1 0 obj << /Type /Catalog /Pages 2 0 R /AcroForm << /Fields [3 0 R 4 0 R] >> >> endobj\n"
    b"2 0 obj << /Type /Pages /Kids [] /Count 0 >> endobj\n"
    b"3 0 obj << /Type /Annot /Subtype /Widget /FT /Tx /T (applicant_name) /V (Ada Lovelace) >> endobj\n"
    b"4 0 obj << /Type /Annot /Subtype /Widget /FT /Btn /T (agree_terms) /V /Yes >> endobj\n"
    b"%%EOF\n"
)


class TestInspectForm(unittest.TestCase):
    def test_extracts_text_and_checkbox_fields_via_stdlib_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pdf = Path(tmp) / "form.pdf"
            pdf.write_bytes(MINIMAL_ACROFORM_PDF)
            report = _inspect_stdlib_fallback(pdf)
            self.assertNotIn("error", report)
            self.assertEqual(report["fieldCount"], 2)
            by_name = {f["name"]: f for f in report["fields"]}
            self.assertEqual(by_name["applicant_name"]["type"], "text")
            self.assertEqual(by_name["applicant_name"]["value"], "Ada Lovelace")
            self.assertEqual(by_name["agree_terms"]["type"], "button_or_checkbox")
            self.assertEqual(by_name["agree_terms"]["value"], "/Yes")

            # Also confirm main() returns 0
            self.assertEqual(main([str(pdf)]), 0)

    def test_rejects_non_pdf_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "not_a_pdf.pdf"
            bad.write_text("hello world", encoding="utf-8")
            report = inspect_pdf_form(bad)
            self.assertIn("error", report)
            self.assertEqual(main([str(bad)]), 1)


if __name__ == "__main__":
    unittest.main()
