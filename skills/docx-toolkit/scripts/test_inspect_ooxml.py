#!/usr/bin/env python3
"""Zero-dependency unit tests for inspect_ooxml.py (uses stdlib zipfile only)."""

from __future__ import annotations

import tempfile
import unittest
import zipfile
from pathlib import Path

from inspect_ooxml import inspect_docx, main

DOC_XML = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
  <w:body>
    <w:p>
      <w:pPr><w:pStyle w:val="Heading1"/></w:pPr>
      <w:r><w:t>Quarterly Report</w:t></w:r>
    </w:p>
    <w:p>
      <w:r><w:t>Prepared for {{CLIENT_NAME}} with </w:t></w:r>
      <w:ins w:id="1" w:author="Alice" w:date="2026-12-10T10:00:00Z">
        <w:r><w:t>revised figures</w:t></w:r>
      </w:ins>
      <w:del w:id="2" w:author="Bob" w:date="2026-12-10T10:05:00Z">
        <w:r><w:delText>draft numbers</w:delText></w:r>
      </w:del>
    </w:p>
    <w:tbl>
      <w:tr>
        <w:trPr><w:tblHeader/><w:cantSplit/></w:trPr>
        <w:tc><w:p><w:r><w:t>Metric</w:t></w:r></w:p></w:tc>
      </w:tr>
    </w:tbl>
  </w:body>
</w:document>
"""

COMMENTS_XML = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:comments xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
  <w:comment w:id="10" w:author="Reviewer" w:date="2026-12-11T09:00:00Z">
    <w:p><w:r><w:t>Please verify Q4 margin.</w:t></w:r></w:p>
  </w:comment>
</w:comments>
"""

FOOTER_XML = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:ftr xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
  <w:p><w:fldSimple w:instr="PAGE"/></w:p>
</w:ftr>
"""


def build_minimal_docx(path: Path) -> None:
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("word/document.xml", DOC_XML)
        zf.writestr("word/comments.xml", COMMENTS_XML)
        zf.writestr("word/footer1.xml", FOOTER_XML)


class TestInspectOoxml(unittest.TestCase):
    def test_extracts_tracked_changes_comments_placeholders_and_structure(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            docx_path = Path(tmp) / "sample.docx"
            build_minimal_docx(docx_path)
            report = inspect_docx(docx_path)

            self.assertNotIn("error", report)
            self.assertEqual(report["trackedChanges"]["insertionCount"], 1)
            self.assertEqual(report["trackedChanges"]["deletionCount"], 1)
            self.assertEqual(report["trackedChanges"]["insertions"][0]["author"], "Alice")
            self.assertEqual(report["trackedChanges"]["deletions"][0]["text"], "draft numbers")
            self.assertEqual(report["commentsCount"], 1)
            self.assertEqual(report["comments"][0]["author"], "Reviewer")
            self.assertEqual(report["unresolvedPlaceholders"], ["{{CLIENT_NAME}}"])
            self.assertEqual(report["structure"]["headingCount"], 1)
            self.assertEqual(report["structure"]["tableCount"], 1)
            self.assertEqual(report["structure"]["tblHeaderRows"], 1)
            self.assertEqual(report["structure"]["cantSplitRows"], 1)
            self.assertTrue(report["structure"]["hasPageNumberField"])

            self.assertEqual(main([str(docx_path)]), 0)
            self.assertEqual(main([str(docx_path), "--fail-on-unresolved"]), 2)

    def test_invalid_file_returns_exit_1(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "not_a_zip.docx"
            bad.write_text("plain text", encoding="utf-8")
            self.assertEqual(main([str(bad)]), 1)


if __name__ == "__main__":
    unittest.main()
