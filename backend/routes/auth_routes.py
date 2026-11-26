"""Authentication API endpoints: login, logout, and current-user lookup."""

from __future__ import annotations

import sqlite3
from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import JSONResponse, RedirectResponse

from backend import config
from backend.auth import (
    clear_session_cookie,
    create_user_session,
    require_api_user,
    revoke_session_token,
    role_landing_page,
    set_session_cookie,
)
from backend.database import get_db
from backend.models import LoginRequest
from backend.security import verify_password

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.post("/login")
def login(
    payload: LoginRequest,
    conn: sqlite3.Connection = Depends(get_db),
) -> JSONResponse:
    """Authenticate credentials against SQLite, issue server session, and set HttpOnly cookie."""
    row = conn.execute(
        """
        SELECT
            u.id AS id,
            u.full_name AS full_name,
            u.email AS email,
            u.password_hash AS password_hash,
            u.is_active AS is_active,
            r.name AS role
        FROM users u
        JOIN roles r ON r.id = u.role_id
        WHERE lower(u.email) = ?
        """,
        (payload.email,),
    ).fetchone()

    if row is None or row["is_active"] != 1 or not verify_password(payload.password, row["password_hash"]):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        )

    signed_token = create_user_session(conn, row["id"])
    redirect_url = role_landing_page(row["role"])

    response = JSONResponse(
        status_code=status.HTTP_200_OK,
        content={
            "message": "Login successful.",
            "redirect_url": redirect_url,
            "user": {
                "id": row["id"],
                "full_name": row["full_name"],
                "email": row["email"],
                "role": row["role"],
            },
        },
    )
    set_session_cookie(response, signed_token)
    return response


@router.post("/logout")
def logout(
    request: Request,
    conn: sqlite3.Connection = Depends(get_db),
) -> RedirectResponse:
    """Invalidate the server-side session, clear the cookie, and redirect to /login."""
    token = request.cookies.get(config.SESSION_COOKIE_NAME)
    revoke_session_token(conn, token)
    response = RedirectResponse(url="/login", status_code=status.HTTP_302_FOUND)
    clear_session_cookie(response)
    return response


@router.get("/me")
def me(user: Dict[str, Any] = Depends(require_api_user())) -> Dict[str, Any]:
    """Return the authenticated user's profile derived from the server-side session."""
    return {"user": user}
