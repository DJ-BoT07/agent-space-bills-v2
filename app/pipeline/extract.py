"""The database-free core: layout -> candidates -> assembled, verified DocumentResult.

process_file (run.py) wraps this with processing_runs bookkeeping, persistence and the
JSON file; the evaluation script and the tests call it directly.
"""

from __future__ import annotations

import re
import threading
import time
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

from app.adapters.base import ProviderError, SchemaInvalid
from app.adapters.router import ProviderRouter, build_vision_provider
from app.config import get_settings
from app.extractors.heuristic import HeuristicExtractor
from app.extractors.llm import LlmExtractor
from app.verify.merge import merge
from app.extractors.types import HEADER_KEYS, CandidateDocument
from app.layout.build import build_layout
from app.layout.types import DocLayout
from app.output.schema import DocumentResult, Provenance
from app.pipeline import progress
from app.pipeline.assemble import Assembler, FieldRecord
from app.pipeline.ingest import ingest
from app.verify.reconcile import corroboration, reconcile
from app.verify.review import review_reasons
from app.verify.score import apply_scores


@dataclass
class Extraction:
    candidate: CandidateDocument
    extractors_used: list[str]
    providers_tried: list[dict] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    agreements: set[str] = field(default_factory=set)
    disagreements: set[str] = field(default_factory=set)
    model: str | None = None  # the provider that answered, if one did
    model_asked: bool = False  # a model was asked (answered or not)
    model_notes: list[str] = field(default_factory=list)  # about the model's answer, not the bill


MODEL_ONLY = 0.75  # corroboration of a value only the model found (see verify)

_ROUTER: ProviderRouter | None = None
_ROUTER_LOCK = threading.Lock()


def get_router() -> ProviderRouter:
    """One router per process, so health caches and cooldowns persist between documents."""
    global _ROUTER
    with _ROUTER_LOCK:
        if _ROUTER is None:
            _ROUTER = ProviderRouter.from_settings(get_settings())
        return _ROUTER


_VISION = None  # (provider,) once built; a 1-tuple so "not configured" (None) is cached too


def get_vision_provider():
    global _VISION
    with _ROUTER_LOCK:
        if _VISION is None:
            _VISION = (build_vision_provider(get_settings()),)
        return _VISION[0]


def settle_ocr_disputes(layout: DocLayout, provider) -> list[dict]:
    """Show OCR'd pages with disputed words to the image-reading model (see layout/ocr/vision).
    Never fails the document: an error is recorded as a failed attempt and the words stay
    disputed. Returns the attempt, for processing_runs.providers_tried."""
    if provider is None or not any(w.ocr_check == "disagree" for p in layout.pages for w in p.words):
        return []
    from app.layout.ocr.vision import resolve_disputes

    started = time.monotonic()
    ms = lambda: int((time.monotonic() - started) * 1000)  # noqa: E731
    if not provider.health():
        return [{"name": provider.name, "ok": False, "error": getattr(provider, "health_error", None)
                 or "unavailable", "ms": 0}]
    try:
        out = resolve_disputes(layout, provider, get_settings().provider_timeout_s)
    except (ProviderError, SchemaInvalid) as exc:
        return [{"name": provider.name, "ok": False, "error": str(exc)[:300], "ms": ms()}]
    except Exception as exc:  # noqa: BLE001 - a third reader is a help, never a dependency
        return [{"name": provider.name, "ok": False, "error": f"{type(exc).__name__}: {exc}"[:300], "ms": ms()}]
    return [{"name": provider.name, "ok": True, "error": None, "ms": ms(), "model": getattr(provider, "model", None),
             "ocr_words": {"asked": out.asked, "settled": out.sided, "no_match": out.no_match, "unread": out.unread}}]


def extract_candidates(layout: DocLayout, router: ProviderRouter | None = None,
                       use_model: bool = True, on_request: bool = False, vision=None) -> Extraction:
    """The heuristic extractor always runs. If LLM_PROVIDERS is set and use_model, the first
    provider that answers runs too, and the two proposals are merged (agreement corroborates,
    disagreement flags). If every provider fails, the heuristic result stands with
    'llm_unavailable'. on_request: a person asked for the model on this document."""
    router = router if router is not None else get_router()
    asking = use_model and bool(router) and any(p.words for p in layout.pages)
    vision_attempts: list[dict] = []
    if asking:  # before the rules: they and the text model then read the settled words
        progress.step("extract", "Image model: checking the words the OCR engines read differently", fraction=0.05)
        vision_attempts = settle_ocr_disputes(layout, vision if vision is not None else get_vision_provider())
    progress.step("extract", "Rules: header, charge lines, taxes and totals", fraction=0.3 if asking else 0.2)
    heuristic = HeuristicExtractor().extract(layout)
    if not asking:
        return Extraction(candidate=heuristic, extractors_used=["heuristic"])
    settings = get_settings()
    missing = [k for k in HEADER_KEYS if not heuristic.header.get(k)]  # what the rules left null
    progress.step("extract", "AI model: reading the bill independently", fraction=0.45)
    name, model_cand, attempts = router.run(
        lambda p: LlmExtractor(p, settings.provider_timeout_s).extract(layout, missing), on_request=on_request)
    attempts = vision_attempts + attempts
    if model_cand is None:
        return Extraction(candidate=heuristic, extractors_used=["heuristic"], providers_tried=attempts,
                          notes=["llm_unavailable"], model_asked=True)
    merged = merge(layout, heuristic, model_cand)
    return Extraction(candidate=merged.candidate, extractors_used=["heuristic", f"llm:{name}"],
                      providers_tried=attempts, notes=merged.notes,
                      agreements=merged.agreements, disagreements=merged.disagreements,
                      model=name, model_asked=True, model_notes=list(model_cand.notes))


def model_check(ex: Extraction) -> dict | None:
    """What the model did on this document, for a person: which fields it confirmed, which it
    read differently, which only it found. None when no model was asked."""
    if not ex.model_asked:
        return None
    ok = next((a for a in ex.providers_tried if a.get("ok") and a.get("name") == ex.model), None)
    vision = next((a for a in ex.providers_tried if "ocr_words" in a), None)
    filled = sorted(n.split(":", 1)[1] for n in ex.notes if n.startswith("from_model:"))
    filled += [n for n in ex.notes if n.startswith("line_items_from_model:")]
    differences = []  # "extractor_disagreement:<key>: rules '<a>' vs model '<b>'"
    for n in ex.notes:
        m = re.match(r"extractor_disagreement:([^:]+): rules (.*) vs model (.*)$", n)
        if m:
            differences.append({"field": m.group(1), "rules": m.group(2).strip("'"), "model": m.group(3).strip("'")})
    return {
        "provider": ex.model,
        "ms": ok["ms"] if ok else None,
        "agreed": sorted(ex.agreements),
        "disagreed": sorted(ex.disagreements),
        "filled_by_model": filled,
        "differences": differences,
        "notes": ex.model_notes,  # e.g. 'model_answer_incomplete:line_items' (sections it left out)
        "attempts": ex.providers_tried,
        "ocr_words": vision["ocr_words"] if vision else None,  # disputed OCR words the image model settled
    }


def verify(layout: DocLayout, ex: Extraction, source_file: str, threshold: Decimal) -> tuple[DocumentResult, dict[str, FieldRecord]]:
    asm = Assembler(layout, ex.candidate).assemble()
    for page in layout.pages:
        asm.reasons.extend(f"page{page.page}:{flag}" for flag in page.quality_flags)
    recon = reconcile(asm)
    corr = corroboration(recon)
    proven = {k for k, v in corr.items() if v == 1.0}  # only passing arithmetic covers these
    all_checks_pass = recon.is_valid and all(c.passed for c in recon.checks)
    info: list[str] = []
    for note in ex.notes:
        key = note.split(":")[1] if note.startswith("extractor_disagreement:") else None
        line_level = key is not None and (key == "line_count" or key.startswith("line_items["))
        if line_level and (key in proven or all_checks_pass):
            info.append(f"{note} (the bill's arithmetic confirms the rules' value)")
        else:
            asm.reasons.append(note)
    for key in ex.agreements:  # two independent extractors agree: corroborated, unless a check failed
        rec = asm.fields.get(key)
        if rec is not None and rec.signals.get("source", 1.0) < 1.0:
            continue  # both read the same OCR words: agreement is not independent evidence
        corr.setdefault(key, 1.0)
    # A header value only the model found is printed on the page (grounding checked that), but
    # which field it belongs to is the model's judgement alone: below the review threshold, so a
    # person confirms it, unless a passing arithmetic check covers it.
    for note in ex.notes:
        if note.startswith("from_model:"):
            corr.setdefault(note.split(":", 1)[1], MODEL_ONLY)
    for key in ex.disagreements:
        line_level = key.startswith("line_items[")
        if not (line_level and key in proven):
            corr[key] = min(corr.get(key, 1.0), 0.5)
    apply_scores(asm.fields, corr)
    reasons = review_reasons(asm, recon.reasons, threshold)
    result = DocumentResult(
        document=Path(source_file).stem,
        source_file=source_file,
        header=asm.header,
        line_items=asm.lines,
        is_arithmetic_valid=recon.is_valid,
        needs_review=bool(reasons) or not recon.is_valid,
        review_reasons=reasons,
        reconciliation=recon.as_json(),
        confidence={k: r.confidence for k, r in asm.fields.items()},
        provenance={k: Provenance(page=r.page, bbox=r.bbox, text_span=r.text_span, extractor=r.extractor)
                    for k, r in asm.fields.items()},
        adjustment_3_in_amount_due=asm.adjustment_3_in_amount_due,
        extractors_used=ex.extractors_used,
        model_check=model_check(ex),
        notes=info,
    )
    return result, asm.fields


def extract_file(path: Path, cache_dir: Path, threshold: Decimal = Decimal("0.80"),
                 router: ProviderRouter | None = None) -> DocumentResult:
    """One file end to end without the database (evaluation, tests, the CLI's --dry-run)."""
    f = ingest(path)
    layout = build_layout(path, f.sha256, f.kind, cache_dir)
    result, _ = verify(layout, extract_candidates(layout, router), path.name, threshold)
    return result
