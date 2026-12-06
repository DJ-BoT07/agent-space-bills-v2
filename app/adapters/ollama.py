"""Local models through Ollama (structured outputs via the `format` field)."""

from __future__ import annotations

import json

import httpx

from app.adapters.base import ProviderError, SchemaInvalid


class OllamaProvider:
    name = "ollama"

    def __init__(self, base_url: str, model: str, num_ctx: int = 8192):
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.num_ctx = num_ctx

    def health(self) -> bool:
        try:
            r = httpx.get(f"{self.base_url}/api/tags", timeout=3)
            r.raise_for_status()
            names = {m.get("name") for m in r.json().get("models", [])}
            return self.model in names or f"{self.model}:latest" in names
        except Exception:
            return False

    def extract_json(self, system: str, user: str, schema: dict, timeout_s: float) -> dict:
        body = {
            "model": self.model,
            "stream": False,
            "format": schema,
            "options": {"num_ctx": self.num_ctx, "temperature": 0},
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        }
        try:
            r = httpx.post(f"{self.base_url}/api/chat", json=body, timeout=timeout_s)
        except httpx.HTTPError as exc:
            raise ProviderError(f"ollama unreachable: {type(exc).__name__}") from exc
        if r.status_code >= 400:
            raise ProviderError(f"ollama HTTP {r.status_code}: {r.text[:200]}", r.status_code)
        try:
            return json.loads(r.json()["message"]["content"])
        except (KeyError, ValueError, TypeError) as exc:
            raise SchemaInvalid(f"ollama returned non-JSON content: {exc}") from exc
