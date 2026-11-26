"""Application configuration loaded from environment variables."""

from __future__ import annotations

import os
import secrets
import warnings
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

FRONTEND_DIR = BASE_DIR / "frontend"
UPLOADS_DIR = BASE_DIR / "uploads" / "ordinary"
UPLOADS_DIR.mkdir(parents=True, exist_ok=True)


def _resolve_db_path() -> Path:
    raw = os.getenv("DATABASE_PATH", "college_portal.db").strip() or "college_portal.db"
    path = Path(raw)
    if not path.is_absolute():
        path = BASE_DIR / path
    return path


def _load_secret_key() -> str:
    env_key = os.getenv("SESSION_SECRET_KEY", "").strip()
    placeholder = "replace-with-a-strong-random-secret-key"
    if not env_key or env_key == placeholder:
        warnings.warn(
            "SESSION_SECRET_KEY is not set in environment/.env; using a temporary "
            "runtime secret key. Configure SESSION_SECRET_KEY in .env for persistent sessions.",
            RuntimeWarning,
            stacklevel=2,
        )
        return secrets.token_urlsafe(32)
    return env_key


DATABASE_PATH: Path = _resolve_db_path()
SESSION_SECRET_KEY: str = _load_secret_key()
SESSION_MAX_AGE_SECONDS: int = int(os.getenv("SESSION_MAX_AGE_SECONDS", "28800"))
SESSION_COOKIE_NAME: str = "college_portal_session"
PORTAL_ENV: str = os.getenv("PORTAL_ENV", "development").strip() or "development"
MAX_UPLOAD_BYTES: int = 5 * 1024 * 1024  # 5 MB
