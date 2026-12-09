"""How far an upload has got, for the UI's progress bar.

The browser sends a random token with the upload and polls GET /api/progress/<token> while
the request runs. Pipeline stages report here; the token is held in a context variable for
the request's worker thread, so deep code (a page's OCR passes) can report without it being
passed around. Without a token every call is a no-op.

The overall percentage is weighted by how long each stage usually takes: reading the pages
(OCR above all) is most of the time.
"""

from __future__ import annotations

import re
import threading
import time
from contextlib import contextmanager
from contextvars import ContextVar

# (stage, first %, last %): reading pages dominates; a model call, when one is made, is next
STAGES = {
    "file": (0, 3),
    "layout": (3, 78),
    "extract": (78, 92),
    "verify": (92, 96),
    "save": (96, 100),
}
LABELS = {"file": "Checking the file", "layout": "Reading the pages", "extract": "Finding the fields",
          "verify": "Checking the arithmetic", "save": "Saving the result"}
TOKEN = re.compile(r"^[A-Za-z0-9-]{8,64}$")
KEEP_S = 600  # a finished entry is kept this long for a late poll

_current: ContextVar[str | None] = ContextVar("progress_token", default=None)
_entries: dict[str, dict] = {}
_lock = threading.Lock()


def valid(token: str | None) -> bool:
    return bool(token and TOKEN.match(token))


@contextmanager
def track(token: str | None):
    """Report this request's progress under `token` (ignored when missing or malformed)."""
    if not valid(token):
        yield
        return
    now = time.time()
    with _lock:
        for k in [k for k, e in _entries.items() if now - e["updated"] > KEEP_S]:
            del _entries[k]
        _entries[token] = {"stage": "file", "label": LABELS["file"], "detail": None, "percent": 0,
                           "page": None, "pages": None, "started": now, "updated": now, "finished": False}
    reset = _current.set(token)
    try:
        yield
    finally:
        _current.reset(reset)
        _update(token, finished=True)


def _update(token: str, **values) -> None:
    with _lock:
        e = _entries.get(token)
        if e is not None:
            e.update(values, updated=time.time())


def step(stage: str, detail: str | None = None, page: int | None = None, pages: int | None = None,
         fraction: float = 0.0) -> None:
    """Enter `stage` (or move within it): fraction 0..1 of the stage, or of `page` of `pages`."""
    token = _current.get()
    if token is None:
        return
    lo, hi = STAGES[stage]
    done = ((page - 1) + fraction) / pages if page and pages else fraction
    with _lock:
        e = _entries.get(token)
        if e is None:
            return
        percent = max(e["percent"], round(lo + (hi - lo) * min(max(done, 0.0), 1.0)))  # never backwards
        e.update(stage=stage, label=LABELS[stage], detail=detail, percent=percent,
                 page=page if pages else e["page"] if stage == e["stage"] else None,
                 pages=pages if pages else e["pages"] if stage == e["stage"] else None, updated=time.time())


def within_page(fraction: float, detail: str) -> None:
    """Inside the page being read (OCR passes): keeps the page number, advances within it."""
    token = _current.get()
    if token is None:
        return
    with _lock:
        e = _entries.get(token)
        page, pages = (e or {}).get("page"), (e or {}).get("pages")
    step("layout", detail, page, pages, fraction)


def get(token: str) -> dict | None:
    with _lock:
        e = _entries.get(token)
        if e is None:
            return None
        return {**e, "elapsed_s": round(time.time() - e["started"], 1)}
