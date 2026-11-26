"""Security helpers: bcrypt password hashing, signed tokens, and upload validation."""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Optional, Tuple

import bcrypt
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

from backend import config

ALLOWED_IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}
ALLOWED_IMAGE_MIMES = {"image/jpeg", "image/png", "image/webp"}
EXTENSION_TO_MIME = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
}


def hash_password(plain_password: str) -> str:
    """Hash a plaintext password using bcrypt."""
    hashed = bcrypt.hashpw(plain_password.encode("utf-8"), bcrypt.gensalt(rounds=12))
    return hashed.decode("utf-8")


def verify_password(plain_password: str, password_hash: str) -> bool:
    """Verify a plaintext password against a stored bcrypt hash."""
    try:
        return bcrypt.checkpw(
            plain_password.encode("utf-8"),
            password_hash.encode("utf-8"),
        )
    except (ValueError, TypeError):
        return False


def _get_serializer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(config.SESSION_SECRET_KEY, salt="college-portal-session")


def sign_session_id(session_id: str) -> str:
    """Create a signed token wrapping a server-side session ID."""
    return _get_serializer().dumps({"sid": session_id})


def unsign_session_id(token: str, max_age: Optional[int] = None) -> Optional[str]:
    """Verify token signature and age, returning the session ID or None."""
    if not token:
        return None
    ttl = config.SESSION_MAX_AGE_SECONDS if max_age is None else max_age
    try:
        payload = _get_serializer().loads(token, max_age=ttl)
    except (BadSignature, SignatureExpired):
        return None
    if not isinstance(payload, dict):
        return None
    sid = payload.get("sid")
    return sid if isinstance(sid, str) and len(sid) >= 16 else None


def detect_image_type_from_magic(data: bytes) -> Optional[str]:
    """Identify image MIME type strictly from file header magic bytes."""
    if len(data) >= 3 and data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if len(data) >= 8 and data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def validate_and_prepare_upload(
    original_filename: str,
    content_type: Optional[str],
    data: bytes,
) -> Tuple[str, str]:
    """
    Validate an uploaded image by extension, MIME type, size, and magic bytes.

    Returns (safe_uuid_filename, sanitized_original_name).
    Raises ValueError on any validation failure.
    """
    safe_original = Path(original_filename or "").name.strip()
    if not safe_original:
        raise ValueError("Uploaded file is missing a valid filename.")

    ext = Path(safe_original).suffix.lower()
    if ext not in ALLOWED_IMAGE_EXTENSIONS:
        raise ValueError("Unsupported file extension. Allowed: .jpg, .jpeg, .png, .webp.")

    if not data:
        raise ValueError("Uploaded file is empty.")

    if len(data) > config.MAX_UPLOAD_BYTES:
        raise ValueError("Uploaded file exceeds the 5 MB size limit.")

    normalized_mime = (content_type or "").split(";")[0].strip().lower()
    if normalized_mime not in ALLOWED_IMAGE_MIMES:
        raise ValueError("Unsupported MIME type. Allowed: image/jpeg, image/png, image/webp.")

    detected_mime = detect_image_type_from_magic(data)
    if detected_mime is None:
        raise ValueError("File signature does not match a valid JPEG, PNG, or WEBP image.")

    expected_mime = EXTENSION_TO_MIME[ext]
    if detected_mime != expected_mime or normalized_mime != detected_mime:
        raise ValueError("File extension, MIME type, and file signature do not match.")

    uuid_filename = f"{uuid.uuid4().hex}{ext}"
    return uuid_filename, safe_original[:200]


def resolve_safe_upload_path(filename: str) -> Path:
    """Resolve an attachment filename safely inside UPLOADS_DIR, preventing traversal."""
    base_dir = config.UPLOADS_DIR.resolve()
    candidate = (base_dir / Path(filename).name).resolve()
    if candidate.parent != base_dir or not candidate.is_file():
        raise FileNotFoundError("Attachment file not found.")
    return candidate
