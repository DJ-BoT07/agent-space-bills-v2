"""Any OpenAI-compatible chat endpoint: Groq, OpenAI, OpenRouter, Gemini's OpenAI endpoint,
and self-hosted vLLM / LM Studio. Only the base URL, model and (optional) key differ, so
moving from hosted to on-premise is configuration.

Plain HTTP (httpx), not a vendor SDK: SDKs retry 429/5xx on their own, which would hide a
failing provider from the router's cooldown and delay the fall-over to the next one.
"""

from __future__ import annotations

import json
import time

import httpx

from app.adapters.base import ProviderError, SchemaInvalid

# The request itself was refused (too large, bad parameter): another provider may take it.
DOCUMENT_ONLY_STATUSES = {400, 413, 422}
MAX_RATE_LIMIT_WAITS = 6  # per request: a long bill on a free tier waits a few times, never forever


def _retry_after(r: httpx.Response) -> float | None:
    for header in ("retry-after", "x-ratelimit-reset-requests", "x-ratelimit-reset-tokens"):
        value = r.headers.get(header)
        if not value:
            continue
        try:
            return float(value.rstrip("s"))
        except ValueError:
            continue
    return None


def _error_code(r: httpx.Response) -> str:
    """The provider's error code only ('json_validate_failed', 'rate_limit_exceeded'), never
    the message: messages can echo the request."""
    try:
        err = r.json().get("error") or {}
        return str(err.get("code") or err.get("type") or "")[:60]
    except Exception:  # noqa: BLE001 - a non-JSON error body has no code
        return ""


class OpenAICompatProvider:
    def __init__(self, base_url: str, model: str, api_key: str = "", label: str = "",
                 timeout_s: float | None = None, reasoning_effort: str = "", rate_limit_wait_s: float = 0.0,
                 sleep=time.sleep):
        self.base_url = base_url.rstrip("/")
        # reasoning models (e.g. gpt-oss) can spend the whole reply on thinking and return a cut
        # JSON object; "low" keeps the answer complete and the request inside a free tier's
        # tokens-per-minute. Sent only when set: other models reject the parameter.
        self.reasoning_effort = reasoning_effort
        self.model = model
        self.name = label or "openai_compat"  # e.g. 'groq', so the audit trail says which service
        self.timeout_s = timeout_s
        self.health_error: str | None = None
        self._key = api_key  # never logged, never part of an error message
        self._schema_supported: bool | None = None  # learnt from the first json_schema reply
        # A 429 whose Retry-After is at most this many seconds is waited out, not failed: a bill
        # sent page by page can exceed a free tier's tokens-per-minute on its own. 0 = never wait.
        self.rate_limit_wait_s = rate_limit_wait_s
        self._sleep = sleep

    def _headers(self) -> dict:
        return {"Authorization": f"Bearer {self._key}"} if self._key else {}

    def health(self) -> bool:
        if not self.base_url or not self.model:
            self.health_error = "not configured: OPENAI_COMPAT_BASE_URL and OPENAI_COMPAT_MODEL are required"
            return False
        try:
            r = httpx.get(f"{self.base_url}/models", headers=self._headers(), timeout=3)
        except Exception as exc:  # noqa: BLE001
            self.health_error = f"unreachable: {type(exc).__name__}"
            return False
        if r.status_code in (401, 403):
            self.health_error = (f"auth failed (HTTP {r.status_code}): " +
                                 ("OPENAI_COMPAT_API_KEY is not set" if not self._key else "key rejected"))
            return False
        if r.status_code != 200:
            self.health_error = f"health probe HTTP {r.status_code}"
            return False
        # Hosted providers retire models: a model the endpoint does not list would fail every
        # request with 404 model_not_found. Say so here. An endpoint that lists no models
        # (some self-hosted servers) is given the benefit of the doubt.
        try:
            offered = {m.get("id") for m in r.json().get("data", []) if isinstance(m, dict)}
        except (ValueError, AttributeError):
            offered = set()
        if offered and self.model not in offered:
            self.health_error = f"model not offered by the endpoint: {self.model} (set OPENAI_COMPAT_MODEL)"
            return False
        self.health_error = None
        return True

    def extract_json(self, system: str, user: str, schema: dict, timeout_s: float) -> dict:
        return self._extract(system, user, schema, timeout_s)

    def extract_json_with_images(self, system: str, user: str, images: list[str], schema: dict,
                                 timeout_s: float) -> dict:
        """The same, with page images (data: URLs) for a model that reads images."""
        content = [{"type": "text", "text": user}] + [{"type": "image_url", "image_url": {"url": u}} for u in images]
        return self._extract(system, content, schema, timeout_s)

    def _extract(self, system: str, user: str | list, schema: dict, timeout_s: float) -> dict:
        timeout = self.timeout_s or timeout_s
        # JSON mode only promises *some* JSON object: without the schema in the prompt a model
        # invents its own keys. So the json_object request carries the schema as text.
        with_schema = f"{system}\nAnswer with one JSON object that matches this JSON Schema:\n{json.dumps(schema)}"
        formats = [{"type": "json_object"}]  # every OpenAI-compatible endpoint we target supports this
        if self._schema_supported is not False:
            formats.insert(0, {"type": "json_schema", "json_schema": {"name": "bill", "schema": schema}})
        for fmt in formats:
            sys_text = system if fmt["type"] == "json_schema" else with_schema
            messages = [{"role": "system", "content": sys_text}, {"role": "user", "content": user}]
            body = {"model": self.model, "temperature": 0, "messages": messages, "response_format": fmt}
            if self.reasoning_effort:
                body["reasoning_effort"] = self.reasoning_effort
            r = self._post(body, timeout)
            code = _error_code(r) if r.status_code >= 400 else ""
            if r.status_code == 400 and fmt["type"] == "json_schema" and code != "json_validate_failed":
                self._schema_supported = False  # this model has no structured outputs: plain JSON mode
                continue
            if r.status_code == 400 and code == "json_validate_failed":
                if fmt["type"] == "json_schema":
                    continue  # the model's reply missed the strict schema once: JSON mode, schema in the prompt
                raise SchemaInvalid(f"{self.name} produced invalid JSON")
            if r.status_code in DOCUMENT_ONLY_STATUSES:
                raise ProviderError(f"{self.name} refused this request: HTTP {r.status_code} {code}".rstrip(),
                                    r.status_code, document_only=True)
            if r.status_code >= 400:
                raise ProviderError(f"{self.name} HTTP {r.status_code} {code}".rstrip(), r.status_code,
                                    retry_after=_retry_after(r) if r.status_code == 429 else None)
            if fmt["type"] == "json_schema":
                self._schema_supported = True
            try:
                return json.loads(r.json()["choices"][0]["message"]["content"])
            except (KeyError, IndexError, ValueError, TypeError) as exc:
                raise SchemaInvalid(f"{self.name} returned non-JSON content: {type(exc).__name__}") from None
        raise ProviderError(f"{self.name} failed")

    def _post(self, body: dict, timeout: float) -> httpx.Response:
        for _ in range(MAX_RATE_LIMIT_WAITS + 1):
            try:
                r = httpx.post(f"{self.base_url}/chat/completions", json=body, headers=self._headers(), timeout=timeout)
            except httpx.TimeoutException:
                raise ProviderError(f"{self.name} timed out after {timeout:.0f}s") from None
            except httpx.HTTPError as exc:
                # 'from None': the httpx request (with the Authorization header) must not ride along
                raise ProviderError(f"{self.name} unreachable: {type(exc).__name__}") from None
            wait = _retry_after(r) if r.status_code == 429 else None
            if wait is None or wait > self.rate_limit_wait_s:
                return r
            self._sleep(wait + 0.5)
        return r
