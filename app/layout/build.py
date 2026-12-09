"""Build a DocLayout for a file: text layer where usable, OCR otherwise."""

from __future__ import annotations

from pathlib import Path

from app.layout.lines import group_lines
from app.layout.pdf_text import read_pdf_words
from app.config import get_settings
from app.layout.quality import MIN_LAYER_OVERLAP, text_layer_flags, token_overlap
from app.layout.render import copy_image_page, render_pdf_pages
from app.layout.types import DocLayout, PageLayout
from app.pipeline import progress


class OcrUnavailable(RuntimeError):
    pass


OCR_DPI = 300


def ocr_page(source: Path, page: int, kind: str, out_dir: Path) -> PageLayout:
    """Render (PDF) or load (image) the page at OCR resolution and read it."""
    from PIL import Image

    from app.layout.ocr.run import ocr_image

    try:
        if kind == "pdf":
            import pypdfium2 as pdfium

            pdf = pdfium.PdfDocument(str(source))
            try:
                img = pdf[page - 1].render(scale=OCR_DPI / 72).to_pil()
            finally:
                pdf.close()
        else:
            from PIL import ImageOps

            img = ImageOps.exif_transpose(Image.open(source))  # phone photos carry their rotation in EXIF
            img.load()
        return ocr_image(img, page, out_dir / f"page-{page}.png")
    except Exception as exc:  # engine missing or crashed: the page is flagged, not guessed
        raise OcrUnavailable(f"{type(exc).__name__}: {exc}") from exc


def _verify_text_layer(page: PageLayout, path: Path, n: int, out_dir: Path) -> PageLayout:
    """LAYOUT_VERIFY_TEXT_LAYER: OCR the page too. If what is printed (OCR) and what the text
    layer claims share too few tokens, the layer is not trusted: the page uses OCR and is flagged
    (a PDF whose hidden text says something other than its image)."""
    try:
        ocr = ocr_page(path, n, "pdf", out_dir / "verify")
    except OcrUnavailable:
        page.quality_flags.append("text_layer_unverified")
        return page
    overlap = token_overlap(page.words, ocr.words)
    if overlap < MIN_LAYER_OVERLAP:
        ocr.quality_flags = [f"text_layer_mismatch_{overlap:.2f}"] + ocr.quality_flags
        return ocr
    return page


def build_layout(path: Path, sha256: str, kind: str, cache_dir: Path) -> DocLayout:
    verify_layer = get_settings().layout_verify_text_layer
    out_dir = cache_dir / sha256
    pages: list[PageLayout] = []
    if kind == "pdf":
        progress.step("layout", "Preparing the page images")
        images = render_pdf_pages(path, out_dir)
        for (width, height, words), (img_path, _, _) in zip(read_pdf_words(path), images):
            n = len(pages) + 1
            flags = text_layer_flags(words)
            progress.step("layout", f"Page {n} of {len(images)}: " + ("no usable text layer, reading it by OCR" if flags
                          else "reading its text layer"), page=n, pages=len(images))
            if flags:
                try:
                    page = ocr_page(path, n, "pdf", out_dir)  # replaces page-<n>.png with the deskewed scan
                except OcrUnavailable:
                    page = PageLayout(page=n, width=width, height=height, words=[], source="ocr")
                    page.image_path = img_path
                    flags = flags + ["ocr_unavailable"]
                page.quality_flags = flags + page.quality_flags
            else:
                page = PageLayout(page=n, width=width, height=height, words=words)
                page.lines = group_lines(words, n)
                page.image_path = img_path
                if verify_layer:
                    page = _verify_text_layer(page, path, n, out_dir)
            pages.append(page)
    else:
        img_path, img_w, img_h = copy_image_page(path, out_dir)
        progress.step("layout", "An image: reading it by OCR", page=1, pages=1)
        try:
            page = ocr_page(path, 1, "image", out_dir)
            page.quality_flags.insert(0, "image_input")
        except OcrUnavailable:
            page = PageLayout(page=1, width=img_w, height=img_h, words=[], source="ocr")
            page.image_path = img_path
            page.quality_flags = ["ocr_unavailable"]
        pages.append(page)
    return DocLayout(source_file=path.name, sha256=sha256, pages=pages)
