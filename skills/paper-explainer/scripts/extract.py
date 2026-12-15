#!/usr/bin/env python3
"""Extract text and figure/table page images from a PDF for the paper-explainer skill.

Renders whole pages (not just embedded raster images) so vector-drawn charts,
plots and diagrams are captured too -- not just bitmaps that happen to be
embedded as image XObjects.
"""
import argparse, json, re, sys, unicodedata
from pathlib import Path

# Windows consoles often default to a legacy codepage (e.g. cp1252) that
# can't encode most non-ASCII characters. Paper titles, author names and
# file paths routinely contain them (accents, CJK, etc.), so without this
# a perfectly successful extraction can crash at the final print() step.
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8")

try:
    import fitz  # PyMuPDF
except ImportError:
    print("PyMuPDF is required: pip install pymupdf", file=sys.stderr)
    sys.exit(1)

FIGURE_WORD_RE = re.compile(r"\b(figure|fig\.|table|algorithm)\s*\d", re.IGNORECASE)


def page_likely_has_visual(page) -> bool:
    if page.get_images(full=True):
        return True
    if len(page.get_drawings()) >= 8:
        return True
    if FIGURE_WORD_RE.search(page.get_text()):
        return True
    return False


class PaperExtractionError(Exception):
    """A clear, user-facing reason extraction can't proceed."""


def open_pdf(pdf_path: str) -> "fitz.Document":
    path = Path(pdf_path)
    if not path.exists():
        raise PaperExtractionError(f"File not found: {pdf_path}")
    try:
        doc = fitz.open(pdf_path)
    except Exception as error:
        raise PaperExtractionError(
            f"Could not open '{pdf_path}' as a PDF (file may be corrupted, "
            f"truncated, or not actually a PDF): {error}"
        ) from error
    if doc.is_encrypted:
        # fitz.open() succeeds even for password-protected PDFs; pages only
        # become readable after a successful authenticate() call.
        if not doc.authenticate(""):
            raise PaperExtractionError(
                f"'{pdf_path}' is password-protected. Ask the user for the "
                f"password, or for a decrypted copy of the file."
            )
    if doc.page_count == 0:
        raise PaperExtractionError(
            f"'{pdf_path}' has 0 readable pages -- the file is very likely "
            f"corrupted or truncated, not a genuinely empty PDF."
        )
    return doc


def normalize_extracted_text(text: str) -> str:
    """NFKC decomposes ligature glyphs (fi, fl, ffi, ...) that publisher PDFs
    commonly encode as single Unicode codepoints (U+FB00-FB06) back into
    their normal letters, so words like "classification" don't come out as
    "classiﬁcation" -- which breaks text search/matching and looks broken
    if quoted verbatim."""
    return unicodedata.normalize("NFKC", text)



# Caps the rendered pixel area per page (~30 megapixels, generous for even a
# poster-sized figure at high zoom). Without this, a pathological page
# (physically huge MediaBox -- a "PDF bomb" or just a malformed file) makes
# get_pixmap() try to allocate a multi-gigabyte buffer. MuPDF has its own
# internal ceiling and raises rather than actually exhausting memory, but
# uncapped that still means the whole extraction crashes on one bad page
# instead of degrading gracefully.
MAX_RENDER_PIXELS = 30_000_000


def safe_zoom_for_page(page, requested_zoom: float) -> float:
    width_px = page.rect.width * requested_zoom
    height_px = page.rect.height * requested_zoom
    total_px = width_px * height_px
    if total_px <= MAX_RENDER_PIXELS or total_px <= 0:
        return requested_zoom
    return max(requested_zoom * (MAX_RENDER_PIXELS / total_px) ** 0.5, 0.1)


def extract(pdf_path: str, output_dir: str, zoom: float) -> dict:
    doc = open_pdf(pdf_path)
    out = Path(output_dir)
    images_dir = out / "images"
    out.mkdir(parents=True, exist_ok=True)

    full_text_parts = []
    render_failures = []

    def render_page(page, page_number):
        page_zoom = safe_zoom_for_page(page, zoom)
        try:
            pixmap = page.get_pixmap(matrix=fitz.Matrix(page_zoom, page_zoom))
        except Exception as error:
            # One pathological page (huge MediaBox, corrupted content stream,
            # ...) must not take down extraction for the rest of the paper.
            render_failures.append({"page": page_number, "reason": str(error)})
            return None
        images_dir.mkdir(parents=True, exist_ok=True)
        image_path = images_dir / f"page_{page_number:03d}.png"
        pixmap.save(str(image_path))
        return str(image_path)

    # Every page is rendered, always -- not just pages a heuristic guesses
    # might contain a figure/table. A heuristic can miss real content (a
    # chart the detector doesn't recognize, a table with no "Table N" label
    # nearby, ...), and a missed page means the model never even gets the
    # option to look at it. Full coverage costs very little here (rendering
    # is fast even for hundreds of pages -- tested up to 300); the real cost
    # of reading many images lives downstream, in how many the model
    # actually opens, which SKILL.md's page-selection guidance governs.
    # `likelyVisual` keeps the old heuristic around as a ranking signal for
    # that prioritization, not as a gate on what gets rendered.
    figure_pages = []
    for page_index, page in enumerate(doc):
        page_number = page_index + 1
        full_text_parts.append(f"\n\n===== Page {page_number} =====\n{page.get_text()}")
        likely_visual = page_likely_has_visual(page)
        image_path = render_page(page, page_number)
        if image_path:
            figure_pages.append({"page": page_number, "imagePath": image_path, "likelyVisual": likely_visual})

    full_text = normalize_extracted_text("".join(full_text_parts))
    text_path = out / "paper.txt"
    text_path.write_text(full_text, encoding="utf-8")

    # This detects a near-empty text layer, not specifically "scanned" --
    # the most common cause is a scanned/image-only PDF (old papers,
    # photographed pages), but a PDF with a corrupted/garbled text layer
    # would trip this too. Every page is already rendered as an image
    # either way, so this flag exists purely to tell the model that
    # paper.txt itself isn't useful here, not to change what gets rendered.
    non_whitespace_chars = len(re.sub(r"\s", "", full_text))
    text_extraction_failed = doc.page_count > 0 and (non_whitespace_chars / doc.page_count) < 20

    meta = doc.metadata or {}
    manifest = {
        "pdfPath": str(Path(pdf_path).resolve()),
        "pageCount": doc.page_count,
        "title": meta.get("title") or None,
        "author": meta.get("author") or None,
        "textPath": str(text_path),
        "textExtractionFailed": text_extraction_failed,
        "figurePages": figure_pages,
        "figurePageCount": len(figure_pages),
        "renderFailures": render_failures,
    }
    manifest_path = out / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    doc.close()
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdf_path")
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--zoom", type=float, default=2.0, help="Render scale for page images (2.0 ~= 144 DPI)")
    args = parser.parse_args()

    try:
        manifest = extract(args.pdf_path, args.output_dir, args.zoom)
    except PaperExtractionError as error:
        print(json.dumps({"error": str(error)}, ensure_ascii=False), file=sys.stderr)
        return 1
    print(json.dumps(manifest, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
