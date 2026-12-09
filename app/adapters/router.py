"""Provider rotation: try LLM_PROVIDERS in order, skip the ones that do not answer.

A provider is *unavailable* when its health probe fails (cached 60 s), or after a
401/402/403/429/5xx, a timeout, or two schema-invalid replies in a row. It is then
skipped for PROVIDER_COOLDOWN_S and the next one is tried. Every attempt is recorded
(name, ok, error, ms) and stored in processing_runs.providers_tried.
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, field
from typing import Callable, TypeVar

from app.adapters.base import LlmProvider, ProviderError, SchemaInvalid
from app.config import Settings

log = logging.getLogger(__name__)
T = TypeVar("T")
HEALTH_TTL_S = 60.0


def build_provider(name: str, settings: Settings) -> LlmProvider:
    if name == "ollama":
        from app.adapters.ollama import OllamaProvider

        return OllamaProvider(settings.ollama_base_url, settings.ollama_model)
    if name == "openai_compat":
        from app.adapters.openai_compat import OpenAICompatProvider

        return OpenAICompatProvider(settings.openai_compat_base_url, settings.openai_compat_model,
                                    settings.openai_compat_api_key.get_secret_value(),
                                    label=settings.openai_compat_label,
                                    timeout_s=settings.openai_compat_timeout_s,
                                    reasoning_effort=settings.openai_compat_reasoning_effort,
                                    rate_limit_wait_s=settings.openai_compat_rate_limit_wait_s)
    raise ValueError(f"unknown provider {name!r} in LLM_PROVIDERS")


def build_vision_provider(settings: Settings):
    """The image-reading model on the OpenAI-compatible endpoint, or None when not configured."""
    if "openai_compat" not in settings.provider_order or not settings.openai_compat_vision_model:
        return None
    # Vision model requires an API key
    api_key = settings.openai_compat_api_key.get_secret_value() if settings.openai_compat_api_key else ""
    if not api_key:
        return None
    from app.adapters.openai_compat import OpenAICompatProvider

    label = settings.openai_compat_label or "openai_compat"
    return OpenAICompatProvider(settings.openai_compat_base_url, settings.openai_compat_vision_model,
                                api_key, label=f"{label}-vision",
                                timeout_s=settings.openai_compat_timeout_s,
                                rate_limit_wait_s=settings.openai_compat_rate_limit_wait_s)


@dataclass
class _State:
    healthy_until: float = 0.0
    down_until: float = 0.0
    rate_limited_until: float = 0.0  # the provider's own Retry-After: honoured even on request
    schema_failures: int = 0


@dataclass
class ProviderRouter:
    providers: list[LlmProvider]
    cooldown_s: float = 300.0
    clock: Callable[[], float] = time.monotonic
    _state: dict[str, _State] = field(default_factory=dict)
    _lock: threading.RLock = field(default_factory=threading.RLock)

    @classmethod
    def from_settings(cls, settings: Settings) -> "ProviderRouter":
        return cls([build_provider(n, settings) for n in settings.provider_order], settings.provider_cooldown_s)

    def __bool__(self) -> bool:
        return bool(self.providers)

    def _st(self, p: LlmProvider) -> _State:
        return self._state.setdefault(p.name, _State())

    def available(self, p: LlmProvider) -> bool:
        with self._lock:
            return self._available(p)

    def _available(self, p: LlmProvider) -> bool:
        st, now = self._st(p), self.clock()
        if now < st.down_until:
            return False
        if now < st.healthy_until:
            return True
        if p.health():
            st.healthy_until = now + HEALTH_TTL_S
            return True
        st.down_until = now + self.cooldown_s
        return False

    def status(self) -> dict[str, bool]:
        """Is each provider there (configured, reachable, key accepted, model offered)? The UI
        shows its model features only when one is. Read-only: never starts a cooldown (the health
        endpoint calls this while a local model may still be loading). A rate-limit pause does not
        make a provider absent: the person is told to wait instead. A recent good probe is reused,
        so a UI polling every few seconds does not send a hosted provider a request each time."""
        with self._lock:
            now, out = self.clock(), {}
            for p in self.providers:
                st = self._st(p)
                if now < st.healthy_until:
                    out[p.name] = True
                else:
                    out[p.name] = p.health()
                    if out[p.name]:
                        st.healthy_until = now + HEALTH_TTL_S
            return out

    def retry_in_s(self) -> float | None:
        """Seconds until a rate-limited provider may be asked again (the soonest), else None."""
        with self._lock:
            now = self.clock()
            waits = [st.rate_limited_until - now for st in self._state.values() if st.rate_limited_until > now]
            return min(waits) if waits else None

    def wait_until_available(self, timeout_s: float, poll_s: float = 5.0) -> bool:
        """At startup a local model may still be pulling: poll health without tripping cooldowns."""
        deadline = self.clock() + timeout_s
        while True:
            if any(p.health() for p in self.providers):
                return True
            if self.clock() >= deadline:
                return False
            time.sleep(poll_s)

    def run(self, task: Callable[[LlmProvider], T], on_request: bool = False) -> tuple[str | None, T | None, list[dict]]:
        """Call `task` on the first provider that works. Returns (name, result, attempts);
        (None, None, attempts) when every provider is unavailable or failed.

        on_request: a person asked for this one document. A cooldown from an earlier failure is
        skipped (health is probed again instead); a provider's own Retry-After is still honoured."""
        attempts: list[dict] = []
        for p in self.providers:
            st = self._st(p)
            if on_request:
                with self._lock:
                    if self.clock() >= st.rate_limited_until:
                        st.down_until = 0.0
            if not self.available(p):
                why = getattr(p, "health_error", None) or "unavailable (health check / cooldown)"
                attempts.append({"name": p.name, "ok": False, "error": why, "ms": 0})
                continue
            started = self.clock()
            try:
                result = task(p)
                st.schema_failures = 0
                attempts.append({"name": p.name, "ok": True, "error": None, "ms": int((self.clock() - started) * 1000)})
                return p.name, result, attempts
            except SchemaInvalid as exc:
                st.schema_failures += 1
                if st.schema_failures >= 2:
                    st.down_until = self.clock() + self.cooldown_s
                    st.schema_failures = 0
                err = f"schema invalid: {exc}"
            except ProviderError as exc:
                if not exc.document_only:  # a refused request says nothing about the provider's health
                    wait = self.cooldown_s
                    if exc.retry_after is not None:  # the provider said when to come back (429)
                        wait = min(max(exc.retry_after, 1.0), self.cooldown_s)
                    with self._lock:
                        st.down_until = self.clock() + wait
                        if exc.retry_after is not None:
                            st.rate_limited_until = st.down_until
                        st.healthy_until = 0.0
                err = str(exc)
            except Exception as exc:  # noqa: BLE001 - any other failure: next provider, never a crash
                with self._lock:
                    st.down_until = self.clock() + self.cooldown_s
                err = f"{type(exc).__name__}: {exc}"
            attempts.append({"name": p.name, "ok": False, "error": err[:300], "ms": int((self.clock() - started) * 1000)})
            log.warning("provider %s failed: %s", p.name, err[:200])
        return None, None, attempts
