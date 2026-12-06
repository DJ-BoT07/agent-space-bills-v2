"""A plain-language explanation of why a bill needs review, written by the model on request.

The model sees only facts the pipeline already established (review reasons, failed checks,
flagged fields with their printed values) and is asked to explain them to a person, not to
re-read the bill. It is advice: it never changes a stored value, and nothing it says is used
by the pipeline. The answer is cached per document and per set of facts, so opening the tab
again costs no request; reprocessing changes the facts and so asks again.
"""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path

from app.adapters.base import SchemaInvalid
from app.adapters.router import ProviderRouter

MAX_MARKDOWN_CHARS = 8000

SYSTEM = """You help a billing clerk review a utility or telecom bill that an extraction service
read automatically. You are given ONLY the facts the service established. Explain, in plain
English Markdown, why the bill was flagged for review and what the clerk should check on the
paper bill.
Rules:
- Use only the facts given. Never invent a value, a cause or a page that is not in the facts.
- Quote values exactly as given. Do not recalculate totals unless the facts give the numbers.
- Start with a one-sentence summary in bold. Then a short "### What to check" list: one bullet
  per issue, most important first, each saying what was found and what to look at. Group
  related reasons (for example several low-confidence fields from the same scanned area).
- If the bill does not add up, say by how much, using the difference given.
- Keep it under 250 words. No preamble, no closing remarks.
Answer with JSON: {"markdown": "<your explanation>"}"""

SCHEMA = {"type": "object", "properties": {"markdown": {"type": "string"}}, "required": ["markdown"]}


def facts(result: dict, fields: list[dict]) -> dict:
    """The facts the model may use: what the service decided, and why."""
    header = result.get("header") or {}
    recon = result.get("reconciliation") or {}
    flagged = [
        {"field": f["key"], "value": f.get("value"), "confidence": f.get("confidence"),
         "signals": f.get("signals")}
        for f in fields if f.get("confidence") is not None and float(f["confidence"]) < 0.80
    ]
    return {
        "bill": result.get("document"),
        "issuer": header.get("issuer_name"),
        "amount_due_printed": header.get("declared_total"),
        "currency": header.get("base_unit"),
        "adds_up": result.get("is_arithmetic_valid"),
        "computed_total": recon.get("expected_total"),
        "difference": recon.get("diff"),
        "review_reasons": result.get("review_reasons") or [],
        "failed_checks": [
            {k: c.get(k) for k in ("name", "expected", "actual", "diff", "note")}
            for c in recon.get("checks") or [] if not c.get("passed")
        ],
        "flagged_fields": flagged[:40],
        "line_item_count": len(result.get("line_items") or []),
    }


def _cache_file(cache_dir: Path, sha256: str) -> Path:
    return cache_dir / sha256 / "explanation.json"


def _key(f: dict) -> str:
    return hashlib.sha256(json.dumps(f, sort_keys=True, default=str).encode()).hexdigest()


def cached(cache_dir: Path, sha256: str, f: dict) -> dict | None:
    path = _cache_file(cache_dir, sha256)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if data.get("facts_key") == _key(f) else None  # facts changed: stale


def explain(router: ProviderRouter, f: dict, cache_dir: Path, sha256: str) -> tuple[dict | None, list[dict]]:
    """(explanation, attempts). explanation is None when no provider answered."""
    user = "Facts established by the service (JSON):\n" + json.dumps(f, indent=1, default=str)

    def ask(p):
        data = p.extract_json(SYSTEM, user, SCHEMA, 60)
        md = data.get("markdown") if isinstance(data, dict) else None
        if not isinstance(md, str) or not md.strip():
            raise SchemaInvalid("no markdown in the answer")
        return md.strip()[:MAX_MARKDOWN_CHARS]

    started = time.monotonic()
    name, md, attempts = router.run(ask, on_request=True)
    if md is None:
        return None, attempts
    out = {"markdown": md, "provider": name, "ms": int((time.monotonic() - started) * 1000),
           "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "facts_key": _key(f)}
    path = _cache_file(cache_dir, sha256)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    return out, attempts
