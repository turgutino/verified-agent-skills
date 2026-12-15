#!/usr/bin/env python3
"""Zero-dependency OOXML inspector for Word (.docx) documents.

Inspects a .docx ZIP archive directly via Python stdlib (zipfile + ElementTree) to report:
- Tracked changes (w:ins insertions and w:del deletions with author/date/text)
- Comments (word/comments.xml with author/date/text)
- Unresolved template placeholders ({{...}}, [TBD], [INSERT ...], <<...>>)
- Structural polish checks (headings, tables, w:tblHeader, w:cantSplit, TOC/PAGE fields)

Usage:
    python inspect_ooxml.py <file.docx> [--fail-on-unresolved]

Prints a JSON report to stdout.
Exit codes:
    0 - valid .docx inspected cleanly
    2 - --fail-on-unresolved set and unresolved placeholders or pending tracked changes exist
    1 - file not found or invalid .docx archive
"""

from __future__ import annotations

import argparse
import json
import re
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
W = f"{{{W_NS}}}"

PLACEHOLDER_RE = re.compile(
    r"\{\{[^}]{1,80}\}\}|\[(?:TBD|TODO|INSERT[^\]]{0,60})\]|<<[^>]{1,80}>>",
    re.IGNORECASE,
)


def _collect_text(elem: ET.Element, include_del: bool = False) -> str:
    parts: list[str] = []
    tags = {f"{W}t", f"{W}delText"} if include_del else {f"{W}t"}
    for node in elem.iter():
        if node.tag in tags and node.text:
            parts.append(node.text)
    return "".join(parts)


def inspect_docx(path: Path) -> dict:
    if not path.is_file():
        return {"error": f"DOCX file not found: {path}"}

    try:
        zf = zipfile.ZipFile(path, "r")
    except zipfile.BadZipFile:
        return {"error": f"Not a valid DOCX/ZIP archive: {path}"}

    with zf:
        names = set(zf.namelist())
        if "word/document.xml" not in names:
            return {"error": f"Missing word/document.xml in archive: {path}"}

        try:
            doc_root = ET.fromstring(zf.read("word/document.xml"))
        except ET.ParseError as exc:
            return {"error": f"Malformed word/document.xml: {exc}"}

        # 1. Tracked changes (w:ins / w:del)
        insertions: list[dict] = []
        deletions: list[dict] = []
        for ins in doc_root.iter(f"{W}ins"):
            text = _collect_text(ins, include_del=False).strip()
            insertions.append(
                {
                    "id": ins.attrib.get(f"{W}id", ""),
                    "author": ins.attrib.get(f"{W}author", ""),
                    "date": ins.attrib.get(f"{W}date", ""),
                    "text": text[:200],
                }
            )
        for dele in doc_root.iter(f"{W}del"):
            text = _collect_text(dele, include_del=True).strip()
            deletions.append(
                {
                    "id": dele.attrib.get(f"{W}id", ""),
                    "author": dele.attrib.get(f"{W}author", ""),
                    "date": dele.attrib.get(f"{W}date", ""),
                    "text": text[:200],
                }
            )

        # 2. Comments (word/comments.xml)
        comments: list[dict] = []
        if "word/comments.xml" in names:
            try:
                c_root = ET.fromstring(zf.read("word/comments.xml"))
                for c in c_root.iter(f"{W}comment"):
                    comments.append(
                        {
                            "id": c.attrib.get(f"{W}id", ""),
                            "author": c.attrib.get(f"{W}author", ""),
                            "date": c.attrib.get(f"{W}date", ""),
                            "text": _collect_text(c, include_del=False).strip()[:300],
                        }
                    )
            except ET.ParseError:
                pass

        # 3. Structural polish & placeholders
        headings = 0
        placeholders: list[str] = []
        for p in doc_root.iter(f"{W}p"):
            pstyle = p.find(f"{W}pPr/{W}pStyle")
            if pstyle is not None:
                val = pstyle.attrib.get(f"{W}val", "")
                if val.lower().startswith("heading") or val.lower() in ("title", "subtitle"):
                    headings += 1
            p_text = _collect_text(p, include_del=False)
            for m in PLACEHOLDER_RE.finditer(p_text):
                token = m.group(0)
                if token not in placeholders:
                    placeholders.append(token)

        tables = list(doc_root.iter(f"{W}tbl"))
        tbl_header_count = sum(1 for _ in doc_root.iter(f"{W}tblHeader"))
        cant_split_count = sum(1 for _ in doc_root.iter(f"{W}cantSplit"))

        # Check TOC / PAGE fields in document + headers/footers
        field_texts: list[str] = []
        for xml_name in names:
            if xml_name == "word/document.xml" or (
                xml_name.startswith("word/header") or xml_name.startswith("word/footer")
            ):
                try:
                    part_root = ET.fromstring(zf.read(xml_name))
                except ET.ParseError:
                    continue
                for instr in part_root.iter(f"{W}instrText"):
                    if instr.text:
                        field_texts.append(instr.text.strip())
                for fld in part_root.iter(f"{W}fldSimple"):
                    val = fld.attrib.get(f"{W}instr", "")
                    if val:
                        field_texts.append(val.strip())

        has_toc_field = any("TOC" in ft.upper() for ft in field_texts)
        has_page_field = any("PAGE" in ft.upper() for ft in field_texts)

        return {
            "file": str(path),
            "trackedChanges": {
                "insertionCount": len(insertions),
                "deletionCount": len(deletions),
                "insertions": insertions,
                "deletions": deletions,
            },
            "commentsCount": len(comments),
            "comments": comments,
            "unresolvedPlaceholders": placeholders,
            "structure": {
                "headingCount": headings,
                "tableCount": len(tables),
                "tblHeaderRows": tbl_header_count,
                "cantSplitRows": cant_split_count,
                "hasTocField": has_toc_field,
                "hasPageNumberField": has_page_field,
                "hasHeadersOrFooters": any(
                    n.startswith(("word/header", "word/footer")) for n in names
                ),
            },
        }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Zero-dependency OOXML inspector for Word (.docx) files."
    )
    parser.add_argument("docx", type=Path, help="Path to .docx file")
    parser.add_argument(
        "--fail-on-unresolved",
        action="store_true",
        help="Exit 2 if unresolved placeholders or pending tracked changes are present",
    )
    args = parser.parse_args(argv)

    report = inspect_docx(args.docx)
    print(json.dumps(report, indent=2))
    if "error" in report:
        return 1
    if args.fail_on_unresolved:
        tc = report["trackedChanges"]
        if report["unresolvedPlaceholders"] or tc["insertionCount"] or tc["deletionCount"]:
            return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
