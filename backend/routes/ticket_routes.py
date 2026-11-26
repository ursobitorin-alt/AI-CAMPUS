"""Ordinary campus issue ticket APIs for students and teachers."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from fastapi.responses import FileResponse

from backend import config
from backend.auth import require_api_user
from backend.database import get_db, utc_now_iso
from backend.models import ORDINARY_CATEGORIES, TICKET_STATUSES
from backend.security import (
    EXTENSION_TO_MIME,
    resolve_safe_upload_path,
    validate_and_prepare_upload,
)

router = APIRouter(prefix="/api/tickets", tags=["tickets"])


def _generate_ticket_code(conn: sqlite3.Connection) -> str:
    year = datetime.now(timezone.utc).year
    prefix = f"CMP-{year}-"
    row = conn.execute(
        """
        SELECT ticket_code
        FROM ordinary_tickets
        WHERE ticket_code LIKE ?
        ORDER BY id DESC
        LIMIT 1
        """,
        (f"{prefix}%",),
    ).fetchone()
    next_num = 1
    if row is not None:
        try:
            next_num = int(row["ticket_code"].split("-")[-1]) + 1
        except (ValueError, IndexError):
            next_num = 1
    while True:
        candidate = f"{prefix}{next_num:04d}"
        exists = conn.execute(
            "SELECT 1 FROM ordinary_tickets WHERE ticket_code = ?",
            (candidate,),
        ).fetchone()
        if exists is None:
            return candidate
        next_num += 1


def _find_ticket_row(conn: sqlite3.Connection, ticket_ref: str) -> Optional[sqlite3.Row]:
    cleaned = ticket_ref.strip()
    if cleaned.isdigit():
        return conn.execute(
            """
            SELECT
                t.*,
                tech.full_name AS assigned_technician_name,
                tech.specialty AS assigned_technician_specialty
            FROM ordinary_tickets t
            LEFT JOIN technicians tech ON tech.id = t.assigned_technician_id
            WHERE t.id = ?
            """,
            (int(cleaned),),
        ).fetchone()
    return conn.execute(
        """
        SELECT
            t.*,
            tech.full_name AS assigned_technician_name,
            tech.specialty AS assigned_technician_specialty
        FROM ordinary_tickets t
        LEFT JOIN technicians tech ON tech.id = t.assigned_technician_id
        WHERE upper(t.ticket_code) = upper(?)
        """,
        (cleaned,),
    ).fetchone()


def _hydrate_ticket(conn: sqlite3.Connection, row: sqlite3.Row) -> Dict[str, Any]:
    history_rows = conn.execute(
        """
        SELECT
            h.id,
            h.old_status,
            h.new_status,
            h.reason,
            h.changed_at,
            u.full_name AS changed_by_name,
            r.name AS changed_by_role
        FROM ticket_status_history h
        JOIN users u ON u.id = h.changed_by_user_id
        JOIN roles r ON r.id = u.role_id
        WHERE h.ticket_id = ?
        ORDER BY h.id ASC
        """,
        (row["id"],),
    ).fetchall()

    note_rows = conn.execute(
        """
        SELECT
            n.id,
            n.note,
            n.created_at,
            u.full_name AS author_name,
            r.name AS author_role
        FROM resolution_notes n
        JOIN users u ON u.id = n.author_user_id
        JOIN roles r ON r.id = u.role_id
        WHERE n.ticket_id = ?
        ORDER BY n.id ASC
        """,
        (row["id"],),
    ).fetchall()

    return {
        "id": row["id"],
        "ticket_code": row["ticket_code"],
        "category": row["category"],
        "title": row["title"],
        "description": row["description"],
        "location": row["location"],
        "has_attachment": bool(row["attachment_filename"]),
        "attachment_original_name": row["attachment_original_name"],
        "attachment_url": (
            f"/api/tickets/{row['id']}/attachment" if row["attachment_filename"] else None
        ),
        "status": row["status"],
        "assigned_technician_id": row["assigned_technician_id"],
        "assigned_technician_name": row["assigned_technician_name"],
        "assigned_technician_specialty": row["assigned_technician_specialty"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "resolved_at": row["resolved_at"],
        "status_history": [dict(h) for h in history_rows],
        "resolution_notes": [dict(n) for n in note_rows],
    }


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_ticket(
    category: str = Form(...),
    title: str = Form(...),
    description: str = Form(...),
    location: str = Form(...),
    attachment: Optional[UploadFile] = File(default=None),
    user: Dict[str, Any] = Depends(require_api_user(("student", "teacher"))),
    conn: sqlite3.Connection = Depends(get_db),
) -> Dict[str, Any]:
    """Create a new ordinary campus issue ticket with optional validated image attachment."""
    clean_category = category.strip()
    clean_title = title.strip()
    clean_description = description.strip()
    clean_location = location.strip()

    if clean_category not in ORDINARY_CATEGORIES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid category. Allowed: {', '.join(ORDINARY_CATEGORIES)}.",
        )
    if not (5 <= len(clean_title) <= 150):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Issue title must be between 5 and 150 characters.",
        )
    if not (15 <= len(clean_description) <= 3000):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Detailed description must be between 15 and 3000 characters.",
        )
    if not (3 <= len(clean_location) <= 150):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Campus location must be between 3 and 150 characters.",
        )

    attachment_filename: Optional[str] = None
    attachment_original_name: Optional[str] = None
    saved_path = None

    if attachment is not None and attachment.filename:
        data = await attachment.read(config.MAX_UPLOAD_BYTES + 1)
        if len(data) > config.MAX_UPLOAD_BYTES:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Uploaded file exceeds the 5 MB size limit.",
            )
        try:
            attachment_filename, attachment_original_name = validate_and_prepare_upload(
                attachment.filename,
                attachment.content_type,
                data,
            )
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=str(exc),
            ) from exc

        config.UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
        saved_path = config.UPLOADS_DIR / attachment_filename
        saved_path.write_bytes(data)

    now = utc_now_iso()
    ticket_code = _generate_ticket_code(conn)

    try:
        cursor = conn.execute(
            """
            INSERT INTO ordinary_tickets (
                ticket_code, reporter_id, category, title, description, location,
                attachment_filename, attachment_original_name, status,
                assigned_technician_id, created_at, updated_at, resolved_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'Open', NULL, ?, ?, NULL)
            """,
            (
                ticket_code,
                user["id"],
                clean_category,
                clean_title,
                clean_description,
                clean_location,
                attachment_filename,
                attachment_original_name,
                now,
                now,
            ),
        )
        ticket_id = cursor.lastrowid
        conn.execute(
            """
            INSERT INTO ticket_status_history (
                ticket_id, old_status, new_status, changed_by_user_id, reason, changed_at
            )
            VALUES (?, NULL, 'Open', ?, 'Ticket submitted by reporter', ?)
            """,
            (ticket_id, user["id"], now),
        )
    except Exception:
        if saved_path is not None and saved_path.exists():
            saved_path.unlink(missing_ok=True)
        raise

    created_row = _find_ticket_row(conn, str(ticket_id))
    assert created_row is not None
    return {
        "message": f"Issue submitted successfully. Reference ID: {ticket_code}",
        "ticket": _hydrate_ticket(conn, created_row),
    }


@router.get("")
def list_my_tickets(
    category: Optional[str] = Query(default=None),
    ticket_status: Optional[str] = Query(default=None, alias="status"),
    q: Optional[str] = Query(default=None),
    user: Dict[str, Any] = Depends(require_api_user(("student", "teacher"))),
    conn: sqlite3.Connection = Depends(get_db),
) -> Dict[str, Any]:
    """List only the authenticated reporter's ordinary campus tickets."""
    clauses: List[str] = ["t.reporter_id = ?"]
    params: List[Any] = [user["id"]]

    if category and category.strip():
        clean_cat = category.strip()
        if clean_cat not in ORDINARY_CATEGORIES:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid category filter.")
        clauses.append("t.category = ?")
        params.append(clean_cat)

    if ticket_status and ticket_status.strip():
        clean_status = ticket_status.strip()
        if clean_status not in TICKET_STATUSES:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid status filter.")
        clauses.append("t.status = ?")
        params.append(clean_status)

    if q and q.strip():
        like_term = f"%{q.strip()}%"
        clauses.append("(t.ticket_code LIKE ? OR t.title LIKE ? OR t.location LIKE ?)")
        params.extend([like_term, like_term, like_term])

    where_sql = " AND ".join(clauses)
    rows = conn.execute(
        f"""
        SELECT
            t.*,
            tech.full_name AS assigned_technician_name,
            tech.specialty AS assigned_technician_specialty
        FROM ordinary_tickets t
        LEFT JOIN technicians tech ON tech.id = t.assigned_technician_id
        WHERE {where_sql}
        ORDER BY t.created_at DESC, t.id DESC
        """,
        params,
    ).fetchall()

    return {"tickets": [_hydrate_ticket(conn, row) for row in rows]}


@router.get("/{ticket_ref}")
def get_my_ticket(
    ticket_ref: str,
    user: Dict[str, Any] = Depends(require_api_user(("student", "teacher"))),
    conn: sqlite3.Connection = Depends(get_db),
) -> Dict[str, Any]:
    """Return a single ticket only if owned by the authenticated student or teacher."""
    row = _find_ticket_row(conn, ticket_ref)
    if row is None or row["reporter_id"] != user["id"]:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Ticket not found.",
        )
    return {"ticket": _hydrate_ticket(conn, row)}


@router.get("/{ticket_ref}/attachment")
def download_ticket_attachment(
    ticket_ref: str,
    user: Dict[str, Any] = Depends(require_api_user(("student", "teacher", "admin"))),
    conn: sqlite3.Connection = Depends(get_db),
) -> FileResponse:
    """Serve an ordinary ticket image attachment after strict ownership or admin check."""
    row = _find_ticket_row(conn, ticket_ref)
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ticket not found.")

    if user["role"] in ("student", "teacher") and row["reporter_id"] != user["id"]:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ticket not found.")

    if not row["attachment_filename"]:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No attachment on this ticket.")

    try:
        file_path = resolve_safe_upload_path(row["attachment_filename"])
    except FileNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Attachment not found.") from exc

    media_type = EXTENSION_TO_MIME.get(file_path.suffix.lower(), "application/octet-stream")
    safe_download_name = row["attachment_original_name"] or file_path.name
    return FileResponse(
        file_path,
        media_type=media_type,
        filename=safe_download_name,
        content_disposition_type="inline",
    )
