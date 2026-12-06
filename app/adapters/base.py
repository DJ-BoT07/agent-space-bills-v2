"""The adapter boundary for language models. Swapping a hosted model for a local one is a
change of LLM_PROVIDERS / base URL, never of code that calls these."""

from __future__ import annotations

from typing import Protocol


class ProviderError(RuntimeError):
    """The provider is unavailable for now: network error, timeout, auth, quota or a 5xx.

    retry_after: seconds the provider asked us to wait (HTTP Retry-After), if it said.
    document_only: the provider is fine but refused *this* request (too large, 400/413/422):
    the next provider gets the document and this one is not put in cooldown.
    """

    def __init__(self, message: str, status: int | None = None, retry_after: float | None = None,
                 document_only: bool = False):
        super().__init__(message)
        self.status = status
        self.retry_after = retry_after
        self.document_only = document_only


class SchemaInvalid(ValueError):
    """The provider answered, but not with JSON matching the schema."""


class LlmProvider(Protocol):
    name: str

    def health(self) -> bool:
        """Cheap check that the provider answers and has the configured model (3 s timeout).
        A provider may set `health_error` to say why it is not available."""
        ...

    def extract_json(self, system: str, user: str, schema: dict, timeout_s: float) -> dict:
        """Return a JSON object for the prompt, constrained by `schema` where the provider supports it."""
        ...
