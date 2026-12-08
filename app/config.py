"""All runtime settings, read from environment variables (see .env.example).

Defaults are safe for `docker compose up` on a clean clone. The only secret,
OPENAI_COMPAT_API_KEY (e.g. a Groq key), has no default, is a SecretStr and is never logged.
"""

from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # env_ignore_empty: an empty variable (compose passes `${X:-}`, a copied .env.example) means "use the default"
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", env_ignore_empty=True)

    database_url: str = "postgresql+psycopg://bills:bills@localhost:5432/bills"

    samples_dir: Path = Path("samples")
    results_dir: Path = Path("results")
    uploads_dir: Path = Path("uploads")
    cache_dir: Path = Path("cache")
    process_on_start: bool = True

    review_threshold: Decimal = Decimal("0.80")

    ocr_engine: str = "tesseract"
    ocr_langs: str = "eng+deu+fra"
    ocr_min_numeric_conf: int = 70
    ocr_second_engine: str = "rapidocr"  # "rapidocr" cross-checks Tesseract's words; "none" disables
    layout_verify_text_layer: bool = False

    # Comma-separated, in priority order. Empty = heuristic extractor only.
    llm_providers: str = ""
    ollama_base_url: str = "http://ollama:11434"
    ollama_model: str = "qwen2.5:3b"
    openai_compat_base_url: str = ""
    openai_compat_api_key: SecretStr = Field(default=SecretStr(""))
    openai_compat_model: str = ""
    openai_compat_label: str = ""  # name in the audit trail, e.g. "groq"
    # A model on the same endpoint that reads images (e.g. Groq's qwen/qwen3.8-27b). When set, a
    # model check first shows it the page image and asks it to read the words the two OCR engines
    # read differently; it can only side with one of them, never add its own reading. Empty = off.
    openai_compat_vision_model: str = ""
    openai_compat_timeout_s: float | None = None  # overrides provider_timeout_s for this provider
    openai_compat_reasoning_effort: str = ""  # e.g. "low" for gpt-oss; empty = not sent
    openai_compat_rate_limit_wait_s: float = 0.0  # wait out a 429 whose Retry-After is this short
    provider_timeout_s: float = 120.0
    provider_cooldown_s: float = 300.0
    provider_startup_wait_s: float = 900.0
    # on_demand: documents are read by the rules only, and the model runs when a person asks for
    # it on one bill (the UI's "Check with model"); saves a rate-limited free tier for the bills
    # that need it. auto: every document is also sent to the model as it is processed.
    llm_mode: Literal["on_demand", "auto"] = "on_demand"

    @property
    def provider_order(self) -> list[str]:
        return [p.strip() for p in self.llm_providers.split(",") if p.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
