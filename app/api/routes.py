"""HTTP API for the review UI and for processing new bills (no auth: local tool)."""

from __future__ import annotations

import hashlib
import math
import json
import re
import shutil
import uuid
from pathlib import Path

from fastapi import APIRouter, HTTPException, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import delete, select

from app.config import get_settings
from app.db import session_scope
from app.models import DocumentHeader, FieldConfidence, ProcessingRun
from app.pipeline.ingest import MAX_BYTES, UnsupportedFile, sniff

router = APIRouter(prefix="/api")
SAFE_NAME = re.compile(r"[^A-Za-z0-9._-]+")


def _summary(h: DocumentHeader) -> dict:
    return {
        "id": str(h.id), "source_file": h.source_file, "origin": h.origin, "status": "done",
        "document_number": h.document_number, "issuer_name": h.issuer_name, "base_unit": h.base_unit,
        "recipient_name": h.recipient_name,
        "document_date": h.document_date.isoformat() if h.document_date else None,
        "line_count": len(h.line_items),
        "first_reason": (h.review_reasons or [None])[0],
        "declared_total": None if h.declared_total is None else str(h.declared_total),
        "is_arithmetic_valid": h.is_arithmetic_valid, "needs_review": h.needs_review,
        "reason_count": len(h.review_reasons or []), "extractors_used": h.extractors_used or [],
        "created_at": h.created_at.isoformat() if h.created_at else None,
    }


@router.get("/documents")
def list_documents() -> list[dict]:
    with session_scope() as s:
        headers = s.scalars(select(DocumentHeader).order_by(DocumentHeader.source_file)).all()
        out = [_summary(h) for h in headers]
        done = {h.file_sha256 for h in headers}
        failed = s.scalars(select(ProcessingRun).where(ProcessingRun.status != "done")
                           .order_by(ProcessingRun.started_at.desc())).all()
        seen: set[str] = set()
        for r in failed:  # runs that never produced a document (latest per file)
            if r.file_sha256 in done or r.source_file in seen:
                continue
            seen.add(r.source_file)
            out.append({"id": None, "source_file": r.source_file, "origin": r.origin, "status": r.status,
                        "error": r.error, "needs_review": True, "reason_count": 0})
        return out


def _header(s, doc_id: str) -> DocumentHeader:
    try:
        uid = uuid.UUID(doc_id)
    except ValueError:
        raise HTTPException(404, "no such document")
    h = s.get(DocumentHeader, uid)
    if h is None:
        raise HTTPException(404, "no such document")
    return h


@router.get("/documents/{doc_id}")
def get_document(doc_id: str) -> dict:
    settings = get_settings()
    with session_scope() as s:
        h = _header(s, doc_id)
        if not h.result_path or not Path(h.result_path).exists():
            raise HTTPException(410, "result file missing; reprocess the document")
        result = json.loads(Path(h.result_path).read_text(encoding="utf-8"))
        fields = s.scalars(select(FieldConfidence).where(FieldConfidence.header_id == h.id)).all()
        page_dir = settings.cache_dir / h.file_sha256
        pages = []
        if page_dir.is_dir():
            from PIL import Image

            for p in sorted(page_dir.glob("page-*.png"), key=lambda x: int(x.stem.split("-")[1])):
                with Image.open(p) as img:
                    pages.append({"n": int(p.stem.split("-")[1]), "width_px": img.width, "height_px": img.height})
        result["id"] = str(h.id)
        result["origin"] = h.origin  # 'upload' bills can be deleted from the UI
        result["pages"] = pages
        comparison = page_dir / "ocr-comparison.json"  # what each OCR reader read (scanned pages only)
        result["ocr"] = json.loads(comparison.read_text(encoding="utf-8")) if comparison.is_file() else None
        result["fields"] = [
            {"key": f.field_name, "value": f.value_text, "confidence": str(f.confidence), "page": f.page,
             "bbox": f.bbox, "text_span": f.text_span, "extractor": f.extractor, "signals": f.signals}
            for f in fields
        ]
        return result


def _explain_inputs(doc_id: str) -> tuple[dict, str]:
    """The facts the explanation may use, and the file hash its cache is kept under."""
    from app.verify.explain import facts

    doc = get_document(doc_id)
    with session_scope() as s:
        sha = _header(s, doc_id).file_sha256
    return facts(doc, doc.get("fields") or []), sha


@router.get("/documents/{doc_id}/explanation")
def get_explanation(doc_id: str) -> dict:
    """The model's explanation of the review reasons, if one was asked for these facts."""
    from app.verify.explain import cached

    f, sha = _explain_inputs(doc_id)
    found = cached(get_settings().cache_dir, sha, f)
    if found is None:
        raise HTTPException(404, "no explanation yet")
    return found


@router.post("/documents/{doc_id}/explanation")
def create_explanation(doc_id: str) -> dict:
    """Ask the model to explain, in plain language, why this bill needs review. Advice only:
    nothing it says changes the stored result."""
    from app.pipeline.extract import get_router
    from app.verify.explain import explain

    f, sha = _explain_inputs(doc_id)
    if not f["review_reasons"] and f["adds_up"]:
        return {"markdown": "**Nothing to explain:** this bill has no review reasons and its arithmetic checks pass.",
                "provider": None, "ms": 0, "created_at": None}
    r = get_router()
    if not r:
        raise HTTPException(503, "no model provider is configured (LLM_PROVIDERS)")
    out, attempts = explain(r, f, get_settings().cache_dir, sha)
    if out is None:
        why = "; ".join(f"{a['name']}: {a['error']}" for a in attempts)
        wait = r.retry_in_s()
        if wait is not None:
            wait = max(1, math.ceil(wait))
            raise HTTPException(429, f"the model is rate-limited; try again in {wait}s ({why})",
                                headers={"Retry-After": str(wait)})
        raise HTTPException(503, f"no model answered: {why}")
    return out


@router.get("/documents/{doc_id}/pages/{n}.png")
def page_image(doc_id: str, n: int) -> FileResponse:
    with session_scope() as s:
        h = _header(s, doc_id)
        path = get_settings().cache_dir / h.file_sha256 / f"page-{n}.png"
    if not path.exists():
        raise HTTPException(404, "page image not available; reprocess the document")
    return FileResponse(path, media_type="image/png")


def _process(path: Path, origin: str, use_model: bool | None = None) -> dict:
    from app.pipeline.run import ModelUnavailable, process_file

    try:
        result = process_file(path, origin=origin, use_model=use_model)  # type: ignore[arg-type]
    except UnsupportedFile as exc:
        raise HTTPException(415, str(exc))
    except ModelUnavailable as exc:
        # the stored result is unchanged; say why, and when to try again if the provider said
        if exc.retry_in_s is not None:
            wait = max(1, math.ceil(exc.retry_in_s))
            raise HTTPException(429, f"the model is rate-limited; try again in {wait}s ({exc})",
                                headers={"Retry-After": str(wait)})
        raise HTTPException(503, f"no model answered: {exc}")
    sha = hashlib.sha256(path.read_bytes()).hexdigest()
    with session_scope() as s:
        doc_id = s.scalar(select(DocumentHeader.id).where(DocumentHeader.file_sha256 == sha))
    return {"id": str(doc_id), **result.model_dump(mode="json")}


@router.get("/progress/{token}")
def get_progress(token: str) -> dict:
    """How far the upload sent with ?progress=<token> has got (see pipeline/progress.py)."""
    from app.pipeline import progress

    entry = progress.get(token) if progress.valid(token) else None
    if entry is None:
        raise HTTPException(404, "no upload with this progress token")
    return entry


@router.post("/documents", status_code=201)
def upload(file: UploadFile, progress: str | None = None) -> dict:
    # a plain 'def' route: FastAPI runs it in a worker thread, so OCR / a model call does not
    # block the event loop (and /api/health keeps answering)
    from app.pipeline import progress as progress_

    with progress_.track(progress):
        progress_.step("file", "Checking the file type and size")
        return _upload(file)


def _upload(file: UploadFile) -> dict:
    data = file.file.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise HTTPException(413, f"file larger than {MAX_BYTES} bytes")
    if sniff(data[:8]) is None:
        raise HTTPException(415, "not a PDF, PNG, JPEG or TIFF")
    sha = hashlib.sha256(data).hexdigest()
    with session_scope() as s:
        existing = s.scalar(select(DocumentHeader).where(DocumentHeader.file_sha256 == sha))
        if existing is not None and existing.origin == "samples":
            # the same bytes as a sample: return it rather than overwrite the sample's record
            return {"id": str(existing.id), "already_processed": True}
    name = SAFE_NAME.sub("_", Path(file.filename or "upload").name).strip("._") or "upload"
    target = get_settings().uploads_dir / sha / name  # unique per content, keeps the original name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    try:
        return _process(target, "upload")
    except Exception:
        target.unlink(missing_ok=True)  # nothing half-stored is left behind
        raise


def _inside(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False


@router.delete("/documents/{doc_id}", status_code=204)
def delete_document(doc_id: str) -> None:
    """Delete an uploaded bill: its rows (lines and field confidences cascade), its processing
    runs, its result file, the uploaded file and its page images. Sample bills are refused:
    they are read again from samples/ at every start, so a delete would not last."""
    settings = get_settings()
    with session_scope() as s:
        h = _header(s, doc_id)
        if h.origin != "upload":
            raise HTTPException(409, "sample bills are read again from samples/ at every start; "
                                     "remove the file from samples/ to drop one")
        sha, stored, result = h.file_sha256, h.storage_path, h.result_path
        s.delete(h)
        s.flush()
        shared = s.scalar(select(DocumentHeader.id).where(DocumentHeader.file_sha256 == sha)) is not None
        if not shared:
            s.execute(delete(ProcessingRun).where(ProcessingRun.file_sha256 == sha, ProcessingRun.origin == "upload"))
    # files after the rows are gone; each only inside its own directory, never a path from elsewhere
    if result and _inside(Path(result), settings.results_dir):
        Path(result).unlink(missing_ok=True)
    if stored and _inside(Path(stored), settings.uploads_dir):
        folder = Path(stored).parent
        Path(stored).unlink(missing_ok=True)
        if folder.resolve() != settings.uploads_dir.resolve() and not any(folder.iterdir()):
            folder.rmdir()
    page_dir = settings.cache_dir / sha
    if not shared and sha and _inside(page_dir, settings.cache_dir) and page_dir.is_dir():
        shutil.rmtree(page_dir, ignore_errors=True)


MAX_OCR_CHECK_PAGES = 12  # about 10-15 s a page: a long statement would outlast the request


@router.post("/documents/{doc_id}/ocr-comparison")
def run_ocr_comparison(doc_id: str) -> dict:
    """Run Tesseract and RapidOCR on a text-layer PDF's pages and compare them with its text
    (scanned bills get their comparison while they are read). Nothing about the bill's result
    changes. Kept until the file is reprocessed into a different reading."""
    from app.layout.build import OcrUnavailable, ocr_page
    from app.layout.pdf_text import read_pdf_words
    from app.layout.types import PageLayout
    from app.output import ocr_comparison

    settings = get_settings()
    with session_scope() as s:
        h = _header(s, doc_id)
        stored, sha = h.storage_path, h.file_sha256
        boxes = {f.field_name: (f.page, f.bbox) for f in
                 s.scalars(select(FieldConfidence).where(FieldConfidence.header_id == h.id)).all() if f.page and f.bbox}
    if not stored or not Path(stored).is_file():
        raise HTTPException(410, "the original file is no longer available")
    path = Path(stored)
    if not path.read_bytes()[:5].startswith(b"%PDF"):
        raise HTTPException(409, "this file is an image: it was read by OCR, and its comparison is made then")
    text_pages = [PageLayout(page=i + 1, width=w, height=ht, words=words)
                  for i, (w, ht, words) in enumerate(read_pdf_words(path))]
    pages = [p for p in text_pages if p.words][:MAX_OCR_CHECK_PAGES]
    if not pages:
        raise HTTPException(409, "this PDF has no text layer: it was read by OCR, and its comparison is made then")
    out_dir = settings.cache_dir / sha / "ocr-check"  # not the page images the UI shows
    try:
        ocr_pages = [ocr_page(path, p.page, "pdf", out_dir) for p in pages]
    except OcrUnavailable as exc:
        raise HTTPException(503, f"OCR is not available: {exc}") from None
    comparison = ocr_comparison.build_text_layer_check(text_pages, ocr_pages, boxes)
    if len([p for p in text_pages if p.words]) > MAX_OCR_CHECK_PAGES:
        comparison["note"] = f"only the first {MAX_OCR_CHECK_PAGES} pages were compared"
    ocr_comparison.write(settings.cache_dir / sha / ocr_comparison.FILE_NAME, comparison)
    return comparison


@router.post("/documents/{doc_id}/reprocess")
def reprocess(doc_id: str, model: bool = False) -> dict:
    """model=true: read this document with the model as well (the UI's "Check with model")."""
    with session_scope() as s:
        h = _header(s, doc_id)
        stored, origin = h.storage_path, h.origin
    if not stored or not Path(stored).is_file():
        raise HTTPException(410, "the original file is no longer available")
    return _process(Path(stored), origin, use_model=True if model else None)
