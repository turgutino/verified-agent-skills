#!/usr/bin/env python3
"""Tests for extract.py, run with: python -m unittest test_extract -v

Every test builds a real PDF with PyMuPDF (fitz) into a temp directory and
runs the real extraction code against it -- no mocks. Each test is tied to
an actual bug found by hand while testing the paper-explainer skill against
real papers; see the comment on each test for what it's guarding against.
"""
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import fitz

sys.path.insert(0, str(Path(__file__).resolve().parent))
import extract  # noqa: E402


SCRIPT_PATH = Path(__file__).resolve().parent / "extract.py"


class ExtractTestCase(unittest.TestCase):
    def setUp(self):
        self.tmpdir = Path(tempfile.mkdtemp(prefix="paper_explainer_test_"))
        self.out_dir = self.tmpdir / "out"

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def make_pdf(self, name: str, pages: int = 1, text: str = "", draw_lines: int = 0,
                 insert_image: bool = False) -> Path:
        doc = fitz.open()
        for _ in range(pages):
            page = doc.new_page(width=595, height=842)
            if text:
                page.insert_text((50, 50), text)
            for i in range(draw_lines):
                page.draw_line((50 + i * 5, 100), (50 + i * 5, 200))
            if insert_image:
                # a tiny 2x2 red square as a raster image XObject
                pixmap = fitz.Pixmap(fitz.csRGB, (0, 0, 2, 2), False)
                pixmap.set_rect(pixmap.irect, (255, 0, 0))
                page.insert_image(fitz.Rect(50, 300, 150, 400), pixmap=pixmap)
        path = self.tmpdir / name
        doc.save(str(path))
        doc.close()
        return path


class TestBasicExtraction(ExtractTestCase):
    """Sanity: a normal text-only PDF still extracts cleanly."""

    def test_plain_text_pdf_still_renders_every_page(self):
        # Every page is rendered regardless of content -- full coverage, not
        # a heuristic gate -- so even a plain-prose page gets an image; it's
        # just not flagged as `likelyVisual`.
        pdf = self.make_pdf("plain.pdf", pages=2, text="Just some ordinary prose, nothing special.")
        manifest = extract.extract(str(pdf), str(self.out_dir), 2.0)
        self.assertEqual(manifest["pageCount"], 2)
        self.assertEqual(manifest["figurePageCount"], 2)
        self.assertTrue(all(not p["likelyVisual"] for p in manifest["figurePages"]))
        self.assertFalse(manifest["textExtractionFailed"])
        self.assertTrue(Path(manifest["textPath"]).exists())
        self.assertIn("ordinary prose", Path(manifest["textPath"]).read_text(encoding="utf-8"))


class TestFigureDetection(ExtractTestCase):
    """Regression tests for the `likelyVisual` ranking signal (the three
    page_likely_has_visual() triggers). Every page is rendered either way --
    this flag only affects prioritization, not whether an image exists."""

    def test_embedded_raster_image_marked_likely_visual(self):
        pdf = self.make_pdf("raster.pdf", text="some text", insert_image=True)
        manifest = extract.extract(str(pdf), str(self.out_dir), 2.0)
        self.assertEqual(manifest["figurePageCount"], 1)
        self.assertTrue(manifest["figurePages"][0]["likelyVisual"])
        self.assertTrue(Path(manifest["figurePages"][0]["imagePath"]).exists())

    def test_vector_drawing_marked_likely_visual(self):
        # Regression: the original extract-images.py approach (only pulling
        # embedded raster XObjects) misses vector-drawn charts entirely.
        # This is the exact bug this skill was built to fix.
        pdf = self.make_pdf("vector.pdf", text="no figure keyword here", draw_lines=8)
        manifest = extract.extract(str(pdf), str(self.out_dir), 2.0)
        self.assertTrue(manifest["figurePages"][0]["likelyVisual"])

    def test_few_vector_drawings_not_marked_likely_visual(self):
        pdf = self.make_pdf("sparse.pdf", text="no figure keyword here", draw_lines=2)
        manifest = extract.extract(str(pdf), str(self.out_dir), 2.0)
        # Still rendered (full coverage) -- just not flagged as likely visual.
        self.assertEqual(manifest["figurePageCount"], 1)
        self.assertFalse(manifest["figurePages"][0]["likelyVisual"])

    def test_figure_keyword_marked_likely_visual(self):
        pdf = self.make_pdf("keyword.pdf", text="See Figure 3 for details.")
        manifest = extract.extract(str(pdf), str(self.out_dir), 2.0)
        self.assertTrue(manifest["figurePages"][0]["likelyVisual"])

    def test_table_keyword_marked_likely_visual(self):
        pdf = self.make_pdf("table.pdf", text="Results are shown in Table 2 below.")
        manifest = extract.extract(str(pdf), str(self.out_dir), 2.0)
        self.assertTrue(manifest["figurePages"][0]["likelyVisual"])


class TestScannedPdfFallback(ExtractTestCase):
    """Regression: scanned/no-text-layer PDFs must render EVERY page, and
    say so, instead of silently returning an almost-empty paper.txt."""

    def test_image_only_pdf_flags_text_extraction_failed_and_renders_all_pages(self):
        src = self.make_pdf("source.pdf", pages=1, text="rendered into an image below")
        src_doc = fitz.open(str(src))
        scanned = fitz.open()
        for page in src_doc:
            pixmap = page.get_pixmap(matrix=fitz.Matrix(1, 1))
            newpage = scanned.new_page(width=pixmap.width, height=pixmap.height)
            newpage.insert_image(fitz.Rect(0, 0, pixmap.width, pixmap.height), pixmap=pixmap)
        scanned_path = self.tmpdir / "scanned.pdf"
        scanned.save(str(scanned_path))
        scanned.close()
        src_doc.close()

        manifest = extract.extract(str(scanned_path), str(self.out_dir), 2.0)
        self.assertTrue(manifest["textExtractionFailed"])
        self.assertEqual(manifest["figurePageCount"], manifest["pageCount"])

    def test_normal_pdf_does_not_flag_text_extraction_failed(self):
        pdf = self.make_pdf("normal.pdf", text="Plenty of real extractable text here, "
                                                  "definitely more than twenty characters.")
        manifest = extract.extract(str(pdf), str(self.out_dir), 2.0)
        self.assertFalse(manifest["textExtractionFailed"])


class TestLigatureNormalization(unittest.TestCase):
    """Regression: publisher PDFs often encode 'fi'/'ffi' etc as single
    ligature codepoints (U+FB00-FB06); raw extraction used to leave them
    un-decomposed, e.g. 'classification' came out as 'classiﬁcation'.

    Tested directly against normalize_extracted_text() rather than through a
    full PDF round-trip: constructing a PDF whose font actually emits a
    genuine ligature glyph (rather than a missing-glyph fallback) isn't
    reliably reproducible with synthetic fitz-inserted text, but the
    real-world bug and the fix were both confirmed by hand against actual
    publisher PDFs (see session notes) -- this test locks in that fix at
    the unit level.
    """

    def test_ligature_codepoints_are_decomposed(self):
        text = extract.normalize_extracted_text("classiﬁcation and eﬃciency")
        self.assertEqual(text, "classification and efficiency")
        self.assertFalse(any(0xFB00 <= ord(c) <= 0xFB06 for c in text))


class TestOversizedPage(ExtractTestCase):
    """Regression: a page with a huge physical MediaBox (a 'PDF bomb', or
    just a malformed/poster-sized page) used to crash the whole extraction
    with a raw MuPDF 'Overly large image' error instead of degrading
    gracefully. safe_zoom_for_page() must scale the render down to stay
    under the pixel cap, and one bad page must not take down the rest."""

    def test_huge_page_is_rendered_at_reduced_zoom_instead_of_crashing(self):
        doc = fitz.open()
        page = doc.new_page(width=14400, height=14400)  # PDF spec's own max
        page.insert_text((100, 100), "huge page Figure 1")
        pdf_path = self.tmpdir / "huge_page.pdf"
        doc.save(str(pdf_path))
        doc.close()

        manifest = extract.extract(str(pdf_path), str(self.out_dir), 2.0)
        self.assertEqual(manifest["figurePageCount"], 1)
        self.assertEqual(manifest["renderFailures"], [])
        image_path = Path(manifest["figurePages"][0]["imagePath"])
        self.assertTrue(image_path.exists())

    def test_safe_zoom_scales_down_for_huge_pages_but_not_normal_ones(self):
        # Separate documents: re-using page objects across a doc.new_page()
        # call on the same document is a PyMuPDF footgun -- the earlier page
        # proxy can become invalid once the document is mutated again.
        huge_doc = fitz.open()
        huge_page = huge_doc.new_page(width=14400, height=14400)
        normal_doc = fitz.open()
        normal_page = normal_doc.new_page(width=595, height=842)
        try:
            self.assertLess(extract.safe_zoom_for_page(huge_page, 2.0), 2.0)
            self.assertEqual(extract.safe_zoom_for_page(normal_page, 2.0), 2.0)
        finally:
            huge_doc.close()
            normal_doc.close()


class TestErrorHandling(ExtractTestCase):
    """Regression: these used to either crash with a raw traceback or -- for
    the truncated-file case -- silently report success with 0 pages."""

    def test_missing_file_raises_clear_error(self):
        with self.assertRaises(extract.PaperExtractionError) as ctx:
            extract.extract(str(self.tmpdir / "does_not_exist.pdf"), str(self.out_dir), 2.0)
        self.assertIn("not found", str(ctx.exception).lower())

    def test_non_pdf_file_raises_clear_error(self):
        fake = self.tmpdir / "fake.pdf"
        fake.write_text("this is not a pdf file at all, just plain text")
        with self.assertRaises(extract.PaperExtractionError):
            extract.extract(str(fake), str(self.out_dir), 2.0)

    def test_truncated_pdf_raises_error_instead_of_silently_succeeding(self):
        # Regression: this used to return exit code 0 with pageCount: 0 --
        # a silent failure that looked like success. Truncate to a small
        # fixed prefix (well before any xref/trailer) rather than a
        # fraction of the file: MuPDF's repair heuristics can sometimes
        # salvage real pages out of a "mildly" truncated simple PDF, which
        # would make this test flaky/meaningless. A few hundred bytes in
        # reliably leaves no valid page tree to salvage.
        real = self.make_pdf("real.pdf", pages=3, text="some real content")
        data = real.read_bytes()
        truncated = self.tmpdir / "truncated.pdf"
        truncated.write_bytes(data[:300])
        with self.assertRaises(extract.PaperExtractionError):
            extract.extract(str(truncated), str(self.out_dir), 2.0)

    def test_password_protected_pdf_raises_clear_error(self):
        src = self.make_pdf("tobe_encrypted.pdf", text="secret content")
        doc = fitz.open(str(src))
        encrypted_path = self.tmpdir / "encrypted.pdf"
        doc.save(str(encrypted_path), encryption=fitz.PDF_ENCRYPT_AES_256,
                  user_pw="secret123", owner_pw="ownersecret")
        doc.close()
        with self.assertRaises(extract.PaperExtractionError) as ctx:
            extract.extract(str(encrypted_path), str(self.out_dir), 2.0)
        self.assertIn("password", str(ctx.exception).lower())


class TestCliSubprocess(ExtractTestCase):
    """Runs the script as a real subprocess (not an import) to catch
    process-level issues that a direct function call can't, like the stdout
    encoding crash on Windows consoles with non-ASCII output."""

    def run_cli(self, *args):
        return subprocess.run(
            [sys.executable, str(SCRIPT_PATH), *args],
            capture_output=True, text=True, encoding="utf-8",
        )

    def test_success_exits_zero_with_json_on_stdout(self):
        pdf = self.make_pdf("cli.pdf", text="hello")
        result = self.run_cli(str(pdf), "--output-dir", str(self.out_dir))
        self.assertEqual(result.returncode, 0, result.stderr)
        manifest = json.loads(result.stdout)
        self.assertEqual(manifest["pageCount"], 1)

    def test_failure_exits_nonzero_with_json_error_on_stderr(self):
        result = self.run_cli(str(self.tmpdir / "missing.pdf"), "--output-dir", str(self.out_dir))
        self.assertNotEqual(result.returncode, 0)
        error = json.loads(result.stderr)
        self.assertIn("error", error)

    def test_non_ascii_pdf_path_does_not_crash_on_print(self):
        # Regression: printing a manifest containing non-ASCII characters
        # (accents, CJK, ...) used to crash with UnicodeEncodeError on
        # Windows consoles defaulting to a legacy codepage like cp1252.
        pdf = self.make_pdf("unicode_ə_论文.pdf", text="hello")
        result = self.run_cli(str(pdf), "--output-dir", str(self.out_dir))
        self.assertEqual(result.returncode, 0, result.stderr)
        manifest = json.loads(result.stdout)
        self.assertEqual(manifest["pageCount"], 1)


if __name__ == "__main__":
    unittest.main()
