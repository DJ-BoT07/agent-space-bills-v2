"""process_file: ingest -> layout -> extract -> assemble -> verify -> persist -> write JSON.

Each stage updates processing_runs.status, so a crash leaves a visible half-processed run.
Nothing reaches the result tables until the single transaction in persist.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from app.config import get_settings
from app.db import session_scope
from app.layout.build import build_layout
from app.models import ProcessingRun
from app.output import ocr_comparison
from app.output.json_writer import result_path, write_result
from app.output.schema import DocumentResult
from app.pipeline import progress
from app.pipeline.extract import extract_candidates, get_router, verify
from app.pipeline.ingest import ingest
from app.pipeline.persist import save_document

log = logging.getLogger(__name__)


class ModelUnavailable(Exception):
    """A person asked for the model on a document and no provider answered. The document's
    stored result is left as it was."""

    def __init__(self, attempts: list[dict], retry_in_s: float | None):
        self.attempts, self.retry_in_s = attempts, retry_in_s
        why = "; ".join(f"{a['name']}: {a['error']}" for a in attempts) or "no model provider is configured (LLM_PROVIDERS)"
        super().__init__(why)


def _set_status(run_id, status: str, error: str | None = None, providers_tried: list | None = None) -> None:
    with session_scope() as s:
        run = s.get(ProcessingRun, run_id)
        run.status = status
        if providers_tried:
            run.providers_tried = providers_tried
        if error is not None:
            run.error = error[:2000]
        if status in ("done", "failed"):
            run.finished_at = datetime.now(timezone.utc)


def process_file(path: Path, origin: Literal["samples", "upload"] = "samples",
                 use_model: bool | None = None) -> DocumentResult:
    """use_model: None follows LLM_MODE (auto: ask the model; on_demand: rules only). True: a
    person asked for the model on this document; if none answers, ModelUnavailable is raised
    and the stored result is not replaced by a rules-only one."""
    settings = get_settings()
    on_request = use_model is True
    if use_model is None:
        use_model = settings.llm_mode == "auto"
    if on_request and not get_router():
        raise ModelUnavailable([], None)
    try:
        f = ingest(path)
    except Exception as exc:  # unsupported or unreadable: still leave a failed run behind
        with session_scope() as s:
            s.add(ProcessingRun(source_file=path.name, file_sha256="", origin=origin, storage_path=str(path),
                                status="failed", error=f"{type(exc).__name__}: {exc}",
                                finished_at=datetime.now(timezone.utc)))
        raise
    with session_scope() as s:
        run = ProcessingRun(source_file=path.name, file_sha256=f.sha256, origin=origin,
                            storage_path=str(path), status="started")
        s.add(run)
        s.flush()
        run_id = run.id
    try:
        layout = build_layout(path, f.sha256, f.kind, settings.cache_dir)
        _set_status(run_id, "layout_done")

        ex = extract_candidates(layout, use_model=use_model, on_request=on_request)
        _set_status(run_id, "extracted", providers_tried=ex.providers_tried)
        if on_request and ex.model is None:
            raise ModelUnavailable(ex.providers_tried, get_router().retry_in_s())

        progress.step("verify", "Grounding every value on the page and checking the arithmetic")
        result, fields = verify(layout, ex, path.name, settings.review_threshold)
        vision = next((a for a in ex.providers_tried if a.get("ok") and "ocr_words" in a), None)
        ocr_comparison.write(settings.cache_dir / f.sha256 / ocr_comparison.FILE_NAME,
                             ocr_comparison.build(layout, {k: r.word_ids for k, r in fields.items()},
                                                  vision.get("model") if vision else None))
        progress.step("save", "Saving to the database and results/")
        target = result_path(settings.results_dir, path.name, origin, f.sha256)
        save_document(result, fields, sha256=f.sha256, origin=origin,
                      storage_path=str(path), result_path=str(target))
        write_result(result, target)
        _set_status(run_id, "done")
        log.info("processed %s: %d lines, review=%s", path.name, len(result.line_items), result.needs_review)
        return result
    except Exception as exc:
        _set_status(run_id, "failed", f"{type(exc).__name__}: {exc}")
        raise
