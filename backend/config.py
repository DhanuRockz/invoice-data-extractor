"""Application configuration loaded from environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
FRONTEND_DIR = BASE_DIR / "frontend"
SAMPLES_DIR = BASE_DIR / "samples"
EVALUATION_DIR = BASE_DIR / "evaluation"

# Load .env if present (never raises if absent)
load_dotenv(BASE_DIR / ".env")


def _parse_bool(value: str | None, default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _parse_int(value: str | None, default: int) -> int:
    if value is None or not value.strip():
        return default
    try:
        return int(value)
    except ValueError:
        return default


def _parse_float(value: str | None, default: float) -> float:
    if value is None or not value.strip():
        return default
    try:
        return float(value)
    except ValueError:
        return default


@dataclass(frozen=True)
class Settings:
    """Immutable runtime settings sourced from environment variables."""

    app_name: str = os.getenv(
        "APP_NAME", "Invoice and Receipt Data Extraction & Validation System"
    )
    app_env: str = os.getenv("APP_ENV", "development")
    host: str = os.getenv("HOST", "127.0.0.1")
    port: int = _parse_int(os.getenv("PORT"), 8000)

    max_upload_size_mb: int = _parse_int(os.getenv("MAX_UPLOAD_SIZE_MB"), 10)
    rounding_tolerance: float = _parse_float(os.getenv("ROUNDING_TOLERANCE"), 0.02)

    ai_provider_enabled: bool = _parse_bool(os.getenv("AI_PROVIDER_ENABLED"), False)
    ai_api_key: str = os.getenv("AI_API_KEY", "").strip()
    ai_base_url: str = os.getenv("AI_BASE_URL", "https://api.openai.com/v1").strip().rstrip("/")
    ai_model: str = os.getenv("AI_MODEL", "gpt-4o-mini").strip()
    ai_timeout_seconds: int = _parse_int(os.getenv("AI_TIMEOUT_SECONDS"), 30)

    tesseract_cmd: str = os.getenv("TESSERACT_CMD", "").strip()

    allowed_extensions: tuple[str, ...] = (".pdf", ".png", ".jpg", ".jpeg")
    allowed_mime_types: tuple[str, ...] = (
        "application/pdf",
        "image/png",
        "image/jpeg",
    )

    @property
    def max_upload_size_bytes(self) -> int:
        return max(1, self.max_upload_size_mb) * 1024 * 1024

    @property
    def is_ai_configured(self) -> bool:
        placeholder_keys = {"", "your_optional_api_key_here", "changeme", "none"}
        return (
            self.ai_provider_enabled
            and self.ai_api_key.lower() not in placeholder_keys
        )


def get_settings() -> Settings:
    """Return fresh settings object reading current environment variables."""
    return Settings(
        app_name=os.getenv(
            "APP_NAME", "Invoice and Receipt Data Extraction & Validation System"
        ),
        app_env=os.getenv("APP_ENV", "development"),
        host=os.getenv("HOST", "127.0.0.1"),
        port=_parse_int(os.getenv("PORT"), 8000),
        max_upload_size_mb=_parse_int(os.getenv("MAX_UPLOAD_SIZE_MB"), 10),
        rounding_tolerance=_parse_float(os.getenv("ROUNDING_TOLERANCE"), 0.02),
        ai_provider_enabled=_parse_bool(os.getenv("AI_PROVIDER_ENABLED"), False),
        ai_api_key=os.getenv("AI_API_KEY", "").strip(),
        ai_base_url=os.getenv("AI_BASE_URL", "https://api.openai.com/v1").strip().rstrip("/"),
        ai_model=os.getenv("AI_MODEL", "gpt-4o-mini").strip(),
        ai_timeout_seconds=_parse_int(os.getenv("AI_TIMEOUT_SECONDS"), 30),
        tesseract_cmd=os.getenv("TESSERACT_CMD", "").strip(),
    )
