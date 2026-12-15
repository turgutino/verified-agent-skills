#!/usr/bin/env python3
"""Zero-dependency unit tests for inspect_workbook_errors.py (uses stdlib zipfile only)."""

from __future__ import annotations

import tempfile
import unittest
import zipfile
from pathlib import Path

from inspect_workbook_errors import inspect_workbook, main

WORKBOOK_XML = """<?xml version="1.0" encoding="UTF-8"?>
<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"
          xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
  <sheets>
    <sheet name="Summary" sheetId="1" r:id="rId1"/>
  </sheets>
</workbook>
"""

RELS_XML = """<?xml version="1.0" encoding="UTF-8"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>
</Relationships>
"""

SHEET_BAD_XML = """<?xml version="1.0" encoding="UTF-8"?>
<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
  <sheetData>
    <row r="1">
      <c r="A1" t="e"><f>1/0</f><v>#DIV/0!</v></c>
      <c r="B1"><f>SUM(A2:A5)</f></c>
      <c r="C1"><f>1+1</f><v>2</v></c>
    </row>
  </sheetData>
</worksheet>
"""

SHEET_CLEAN_XML = """<?xml version="1.0" encoding="UTF-8"?>
<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
  <sheetData>
    <row r="1">
      <c r="A1"><v>10</v></c>
      <c r="B1"><f>A1*2</f><v>20</v></c>
    </row>
  </sheetData>
</worksheet>
"""


def build_xlsx(path: Path, sheet_xml: str, with_macro: bool = False) -> None:
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("xl/workbook.xml", WORKBOOK_XML)
        zf.writestr("xl/_rels/workbook.xml.rels", RELS_XML)
        zf.writestr("xl/worksheets/sheet1.xml", sheet_xml)
        if with_macro:
            zf.writestr("xl/vbaProject.bin", b"fake-vba")


class TestInspectWorkbookErrors(unittest.TestCase):
    def test_detects_excel_error_uncached_formula_and_macro(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            xlsx = Path(tmp) / "bad.xlsm"
            build_xlsx(xlsx, SHEET_BAD_XML, with_macro=True)
            report = inspect_workbook(xlsx)

            self.assertEqual(report["sheetCount"], 1)
            self.assertEqual(report["errorCount"], 1)
            self.assertEqual(report["errors"][0]["cell"], "A1")
            self.assertEqual(report["errors"][0]["error"], "#DIV/0!")
            self.assertEqual(report["uncachedFormulaCount"], 1)
            self.assertEqual(report["uncachedFormulas"][0]["cell"], "B1")
            self.assertTrue(report["hasMacros"])
            self.assertEqual(main([str(xlsx)]), 2)

    def test_clean_workbook_returns_exit_0(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            xlsx = Path(tmp) / "clean.xlsx"
            build_xlsx(xlsx, SHEET_CLEAN_XML)
            report = inspect_workbook(xlsx)
            self.assertEqual(report["errorCount"], 0)
            self.assertEqual(report["uncachedFormulaCount"], 0)
            self.assertFalse(report["hasMacros"])
            self.assertEqual(main([str(xlsx)]), 0)


if __name__ == "__main__":
    unittest.main()
