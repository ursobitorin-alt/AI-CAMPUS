"""Server-side session management, authentication, and RBAC dependencies."""

from __future__ import annotations

import secrets
import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, Iterable, Optional

from fastapi import Depends, HTTPException, Request, Response, status

from backend import config
from backend.database import get_db, utc_now_iso
from backend.security import sign_session_id, unsign_session_id


class PageAuthRedirect(Exception):
    """Raised when an unauthenticated browser request accesses a protected HTML page."""

    def __init__(self, target: str = "/login") -> None:
        self.target = target


def role_landing_page(role: str) -> str:
    """Return the post-login landing path for each portal role."""
    if role in ("student", "teacher"):
        return "/home"
    if role == "admin":
        return "/admin"
    if role == "safeguarding_officer":
        return "/safeguarding"
    return "/login"


def create_user_session(conn: sqlite3.Connection, user_id: int) -> str:
    """Create a persistent server-side session row and return the signed cookie token."""
    session_id = secrets.token_urlsafe(32)
    now = datetime.now(timezone.utc)
    expires = now + timedelta(seconds=config.SESSION_MAX_AGE_SECONDS)
    conn.execute(
        """
        INSERT INTO user_sessions (session_id, user_id, created_at, expires_at, revoked_at)
        VALUES (?, ?, ?, ?, NULL)
        """,
        (
            session_id,
            user_id,
            now.strftime("%Y-%m-%dT%H:%M:%SZ"),
            expires.strftime("%Y-%m-%dT%H:%M:%SZ"),
        ),
    )
    return sign_session_id(session_id)


def revoke_session_token(conn: sqlite3.Connection, token: Optional[str]) -> None:
    """Revoke a session in SQLite if the token is valid."""
    if not token:
        return
    session_id = unsign_session_id(token)
    if not session_id:
        return
    conn.execute(
        """
        UPDATE user_sessions
        SET revoked_at = ?
        WHERE session_id = ? AND revoked_at IS NULL
        """,
        (utc_now_iso(), session_id),
    )


def set_session_cookie(response: Response, signed_token: str) -> None:
    """Attach the HttpOnly SameSite=Lax session cookie to a response."""
    response.set_cookie(
        key=config.SESSION_COOKIE_NAME,
        value=signed_token,
        max_age=config.SESSION_MAX_AGE_SECONDS,
        httponly=True,
        samesite="lax",
        path="/",
        secure=(config.PORTAL_ENV == "production"),
    )


def clear_session_cookie(response: Response) -> None:
    """Remove the session cookie from the client."""
    response.delete_cookie(
        key=config.SESSION_COOKIE_NAME,
        path="/",
        httponly=True,
        samesite="lax",
    )


def get_current_user_optional(
    request: Request,
    conn: sqlite3.Connection = Depends(get_db),
) -> Optional[Dict[str, Any]]:
    """Resolve and verify the current user from the signed cookie and SQLite session table."""
    token = request.cookies.get(config.SESSION_COOKIE_NAME)
    session_id = unsign_session_id(token) if token else None
    if not session_id:
        return None

    now_iso = utc_now_iso()
    row = conn.execute(
        """
        SELECT
            u.id AS id,
            u.full_name AS full_name,
            u.email AS email,
            u.is_active AS is_active,
            r.name AS role,
            s.expires_at AS expires_at,
            s.revoked_at AS revoked_at
        FROM user_sessions s
        JOIN users u ON u.id = s.user_id
        JOIN roles r ON r.id = u.role_id
        WHERE s.session_id = ?
        """,
        (session_id,),
    ).fetchone()

    if row is None:
        return None
    if row["revoked_at"] is not None:
        return None
    if row["expires_at"] <= now_iso:
        return None
    if row["is_active"] != 1:
        return None

    return {
        "id": row["id"],
        "full_name": row["full_name"],
        "email": row["email"],
        "role": row["role"],
    }


def require_api_user(allowed_roles: Optional[Iterable[str]] = None) -> Callable[..., Dict[str, Any]]:
    """Return a FastAPI dependency enforcing authentication (401) and role authorization (403)."""
    allowed_set = set(allowed_roles) if allowed_roles is not None else None

    def _dependency(
        user: Optional[Dict[str, Any]] = Depends(get_current_user_optional),
    ) -> Dict[str, Any]:
        if user is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Authentication required.",
            )
        if allowed_set is not None and user["role"] not in allowed_set:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not have permission to access this resource.",
            )
        return user

    return _dependency


def require_page_user(allowed_roles: Optional[Iterable[str]] = None) -> Callable[..., Dict[str, Any]]:
    """Return a FastAPI dependency enforcing auth redirect (302 -> /login) and RBAC (403) on HTML pages."""
    allowed_set = set(allowed_roles) if allowed_roles is not None else None

    def _dependency(
        user: Optional[Dict[str, Any]] = Depends(get_current_user_optional),
    ) -> Dict[str, Any]:
        if user is None:
            raise PageAuthRedirect("/login")
        if allowed_set is not None and user["role"] not in allowed_set:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Access forbidden for your role.",
            )
        return user

    return _dependency
