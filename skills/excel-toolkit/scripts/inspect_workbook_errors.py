#!/usr/bin/env python3
"""Zero-dependency OOXML workbook health & formula-error inspector for .xlsx/.xlsm files.

Inspects an Excel ZIP archive directly via Python stdlib (zipfile + ElementTree) to report:
- Every Excel error cell (#REF!, #DIV/0!, #VALUE!, #NAME?, #N/A, #NUM!, #NULL!)
- Formula cells missing a cached value (stale openpyxl-generated workbooks not recalculated)
- Sheet inventory (name, formula count, cell count)
- Macro (vbaProject.bin) and external link indicators

Usage:
    python inspect_workbook_errors.py <file.xlsx>

Prints a JSON report to stdout.
Exit codes:
    0 - zero Excel error cells found
    2 - one or more Excel error cells found
    1 - file not found or invalid .xlsx archive
"""

from __future__ import annotations

import argparse
import json
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

MAIN_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"

EXCEL_ERRORS = {"#REF!", "#DIV/0!", "#VALUE!", "#NAME?", "#N/A", "#NUM!", "#NULL!"}


def _load_shared_strings(zf: zipfile.ZipFile) -> list[str]:
    if "xl/sharedStrings.xml" not in zf.namelist():
        return []
    try:
        root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
    except ET.ParseError:
        return []
    strings: list[str] = []
    for si in root.findall(f"{{{MAIN_NS}}}si"):
        parts = [t.text or "" for t in si.iter(f"{{{MAIN_NS}}}t")]
        strings.append("".join(parts))
    return strings


def _load_sheet_targets(zf: zipfile.ZipFile) -> list[tuple[str, str]]:
    names = set(zf.namelist())
    if "xl/workbook.xml" not in names:
        return []
    rel_map: dict[str, str] = {}
    if "xl/_rels/workbook.xml.rels" in names:
        try:
            rels_root = ET.fromstring(zf.read("xl/_rels/workbook.xml.rels"))
            for rel in rels_root.findall(f"{{{PKG_REL_NS}}}Relationship"):
                rid = rel.attrib.get("Id", "")
                target = rel.attrib.get("Target", "").lstrip("/")
                if not target.startswith("xl/"):
                    target = f"xl/{target}"
                rel_map[rid] = target
        except ET.ParseError:
            pass

    sheets: list[tuple[str, str]] = []
    try:
        wb_root = ET.fromstring(zf.read("xl/workbook.xml"))
        for idx, sh in enumerate(wb_root.findall(f".//{{{MAIN_NS}}}sheet"), start=1):
            name = sh.attrib.get("name", f"Sheet{idx}")
            rid = sh.attrib.get(f"{{{REL_NS}}}id", "")
            target = rel_map.get(rid, f"xl/worksheets/sheet{idx}.xml")
            sheets.append((name, target))
    except ET.ParseError:
        pass
    return sheets


def inspect_workbook(path: Path) -> dict:
    if not path.is_file():
        return {"error": f"Workbook not found: {path}"}

    try:
        zf = zipfile.ZipFile(path, "r")
    except zipfile.BadZipFile:
        return {"error": f"Not a valid XLSX/ZIP archive: {path}"}

    with zf:
        names = set(zf.namelist())
        if "xl/workbook.xml" not in names:
            return {"error": f"Missing xl/workbook.xml in archive: {path}"}

        shared_strings = _load_shared_strings(zf)
        sheet_targets = _load_sheet_targets(zf)

        sheet_summaries: list[dict] = []
        error_cells: list[dict] = []
        uncached_formulas: list[dict] = []

        for sheet_name, target in sheet_targets:
            if target not in names:
                continue
            try:
                ws_root = ET.fromstring(zf.read(target))
            except ET.ParseError:
                continue

            cell_count = 0
            formula_count = 0
            for cell in ws_root.iter(f"{{{MAIN_NS}}}c"):
                cell_count += 1
                coord = cell.attrib.get("r", "")
                cell_type = cell.attrib.get("t", "")
                f_elem = cell.find(f"{{{MAIN_NS}}}f")
                v_elem = cell.find(f"{{{MAIN_NS}}}v")
                is_elem = cell.find(f"{{{MAIN_NS}}}is")

                val_text: str | None = None
                if cell_type == "s" and v_elem is not None and v_elem.text and v_elem.text.isdigit():
                    idx = int(v_elem.text)
                    if 0 <= idx < len(shared_strings):
                        val_text = shared_strings[idx]
                elif cell_type == "inlineStr" and is_elem is not None:
                    val_text = "".join(t.text or "" for t in is_elem.iter(f"{{{MAIN_NS}}}t"))
                elif v_elem is not None and v_elem.text is not None:
                    val_text = v_elem.text.strip()

                if f_elem is not None:
                    formula_count += 1
                    formula_text = (f_elem.text or "").strip()
                    if val_text is None or val_text == "":
                        uncached_formulas.append(
                            {
                                "sheet": sheet_name,
                                "cell": coord,
                                "formula": f"={formula_text}" if formula_text and not formula_text.startswith("=") else formula_text,
                            }
                        )

                if cell_type == "e" or (val_text in EXCEL_ERRORS):
                    error_cells.append(
                        {
                            "sheet": sheet_name,
                            "cell": coord,
                            "error": val_text or "UNKNOWN_ERROR",
                            "formula": f"={f_elem.text}" if (f_elem is not None and f_elem.text) else None,
                        }
                    )

            sheet_summaries.append(
                {
                    "name": sheet_name,
                    "cellCount": cell_count,
                    "formulaCount": formula_count,
                }
            )

        has_macros = any(n.lower().endswith("vbaproject.bin") for n in names)
        has_external_links = any(n.startswith("xl/externalLinks/") for n in names)

        return {
            "file": str(path),
            "sheetCount": len(sheet_summaries),
            "sheets": sheet_summaries,
            "errorCount": len(error_cells),
            "errors": error_cells,
            "uncachedFormulaCount": len(uncached_formulas),
            "uncachedFormulas": uncached_formulas[:50],
            "hasMacros": has_macros,
            "hasExternalLinks": has_external_links,
        }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Zero-dependency OOXML inspector for Excel formula errors and uncached formulas."
    )
    parser.add_argument("workbook", type=Path, help="Path to .xlsx/.xlsm workbook")
    args = parser.parse_args(argv)

    report = inspect_workbook(args.workbook)
    print(json.dumps(report, indent=2))
    if "error" in report:
        return 1
    return 2 if report["errorCount"] > 0 else 0


if __name__ == "__main__":
    raise SystemExit(main())
