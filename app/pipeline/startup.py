"""Processes SAMPLES_DIR in the background once the API is serving.

The API starts first so /api/health and the UI answer during ingest. Each file is
handled in its own try/except: one bad file never stops the others or the server.
"""

import logging
import threading
from dataclasses import dataclass, field
from pathlib import Path

from app.config import get_settings

log = logging.getLogger(__name__)

SUPPORTED_SUFFIXES = {".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff"}


@dataclass
class IngestState:
    total: int = 0
    done: int = 0
    failed: int = 0
    running: bool = False
    current: str | None = None
    errors: dict[str, str] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def snapshot(self) -> dict:
        with self._lock:
            return {
                "total": self.total,
                "done": self.done,
                "failed": self.failed,
                "running": self.running,
                "current": self.current,
                "errors": dict(self.errors),
            }


state = IngestState()


def discover(samples_dir: Path) -> list[Path]:
    if not samples_dir.is_dir():
        return []
    return sorted(
        p for p in samples_dir.iterdir() if p.is_file() and p.suffix.lower() in SUPPORTED_SUFFIXES
    )


def process_one(path: Path) -> None:
    from app.pipeline.run import process_file

    process_file(path, origin="samples")


def ingest_samples() -> None:
    settings = get_settings()
    from app.pipeline.extract import get_router

    router = get_router()
    if router and settings.llm_mode == "auto":
        # a local model may still be downloading (compose 'llm' profile): wait for it rather than
        # silently processing everything with the rules only
        log.info("ingest: waiting up to %ss for a model provider", settings.provider_startup_wait_s)
        if not router.wait_until_available(settings.provider_startup_wait_s):
            log.warning("ingest: no provider answered; documents get the heuristic result + llm_unavailable")
    files = discover(settings.samples_dir)
    with state._lock:
        state.total, state.done, state.failed, state.running = len(files), 0, 0, True
    log.info("ingest: %d file(s) in %s", len(files), settings.samples_dir)
    for path in files:
        with state._lock:
            state.current = path.name
        try:
            process_one(path)
            with state._lock:
                state.done += 1
        except Exception as exc:  # noqa: BLE001 - isolate every file
            log.exception("ingest: %s failed", path.name)
            with state._lock:
                state.failed += 1
                state.errors[path.name] = f"{type(exc).__name__}: {exc}"
    with state._lock:
        state.running, state.current = False, None
    log.info("ingest finished: %d done, %d failed", state.done, state.failed)


def start_background_ingest() -> threading.Thread:
    thread = threading.Thread(target=ingest_samples, name="ingest", daemon=True)
    thread.start()
    return thread
