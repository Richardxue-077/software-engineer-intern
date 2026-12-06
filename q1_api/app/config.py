"""Runtime settings. Environment variables override the local defaults."""

import os
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


def database_path() -> Path:
    configured = os.environ.get("DATABASE_PATH")
    if configured:
        return Path(configured)
    return REPO_ROOT / "q1_api" / "var" / "app.db"


def ocr_url() -> str:
    return os.environ.get("OCR_URL", "http://127.0.0.1:9100/ocr/parse")


def onboarding_url() -> str:
    return os.environ.get("ONBOARDING_URL", "http://127.0.0.1:9200/ingest")


def ocr_timeout() -> float:
    return float(os.environ.get("OCR_TIMEOUT_SECONDS", "2"))


def ocr_max_attempts() -> int:
    return int(os.environ.get("OCR_MAX_ATTEMPTS", "8"))


def ocr_backoff() -> float:
    return float(os.environ.get("OCR_BACKOFF_SECONDS", "0.2"))


def onboarding_timeout() -> float:
    return float(os.environ.get("ONBOARDING_TIMEOUT_SECONDS", "5"))


def onboarding_max_attempts() -> int:
    return int(os.environ.get("ONBOARDING_MAX_ATTEMPTS", "6"))


def onboarding_backoff() -> float:
    return float(os.environ.get("ONBOARDING_BACKOFF_SECONDS", "0.3"))


def partner_api_key() -> str:
    return os.environ.get("PARTNER_API_KEY", "")


def partner_rate_limit() -> int:
    return int(os.environ.get("PARTNER_RATE_LIMIT", "30"))


def partner_rate_window() -> float:
    return float(os.environ.get("PARTNER_RATE_WINDOW_SECONDS", "60"))
