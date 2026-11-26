"""Authenticated HTML page serving routes."""

from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, status
from fastapi.responses import FileResponse, RedirectResponse

from backend import config
from backend.auth import get_current_user_optional, require_page_user, role_landing_page

router = APIRouter(tags=["pages"])


def _html_page(filename: str) -> FileResponse:
    path = config.FRONTEND_DIR / filename
    return FileResponse(
        path,
        media_type="text/html; charset=utf-8",
        headers={"Cache-Control": "no-store"},
    )


@router.get("/")
def root_redirect(
    user: Optional[Dict[str, Any]] = Depends(get_current_user_optional),
) -> RedirectResponse:
    """Redirect unauthenticated visitors to /login and authenticated users to their role home."""
    if user is None:
        return RedirectResponse(url="/login", status_code=status.HTTP_302_FOUND)
    return RedirectResponse(url=role_landing_page(user["role"]), status_code=status.HTTP_302_FOUND)


@router.get("/login")
def login_page() -> FileResponse:
    """Serve the public login page."""
    return _html_page("login.html")


@router.get("/home")
def home_page(_user: Dict[str, Any] = Depends(require_page_user(("student", "teacher")))) -> FileResponse:
    return _html_page("home.html")


@router.get("/report")
def report_page(_user: Dict[str, Any] = Depends(require_page_user(("student", "teacher")))) -> FileResponse:
    return _html_page("report.html")


@router.get("/solutions")
def solutions_page(
    _user: Dict[str, Any] = Depends(require_page_user(("student", "teacher", "admin"))),
) -> FileResponse:
    return _html_page("solutions.html")


@router.get("/track")
def track_page(_user: Dict[str, Any] = Depends(require_page_user(("student", "teacher")))) -> FileResponse:
    return _html_page("track.html")


@router.get("/report-vawg")
def report_vawg_page(
    _user: Dict[str, Any] = Depends(require_page_user(("student", "teacher"))),
) -> FileResponse:
    return _html_page("report-vawg.html")


@router.get("/report-vab")
def report_vab_page(
    _user: Dict[str, Any] = Depends(require_page_user(("student", "teacher"))),
) -> FileResponse:
    return _html_page("report-vab.html")


@router.get("/admin")
def admin_page(_user: Dict[str, Any] = Depends(require_page_user(("admin",)))) -> FileResponse:
    return _html_page("admin.html")


@router.get("/safeguarding")
def safeguarding_page(
    _user: Dict[str, Any] = Depends(require_page_user(("safeguarding_officer",))),
) -> FileResponse:
    return _html_page("safeguarding.html")
