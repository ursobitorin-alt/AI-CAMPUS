"""Admin APIs for managing ordinary campus issue tickets only."""

from __future__ import annotations

import sqlite3
from datetime import datetime
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status

from backend.auth import require_api_user
from backend.database import get_db, utc_now_iso
from backend.models import (
    ORDINARY_CATEGORIES,
    TICKET_STATUSES,
    AdminAssignRequest,
    AdminNoteRequest,
    AdminStatusUpdateRequest,
)
from backend.routes.ticket_routes import _find_ticket_row, _hydrate_ticket

router = APIRouter(prefix="/api/admin", tags=["admin"])


def _parse_iso_utc(value: str) -> datetime:
    if value.endswith("Z"):
        value = value[:-1] + "+00:00"
    return datetime.fromisoformat(value)


def _format_avg_resolution(hours: Optional[float]) -> str:
    if hours is None:
        return "N/A"
    if hours < 1.0:
        minutes = max(1, round(hours * 60))
        return f"{minutes} min{'s' if minutes != 1 else ''}"
    return f"{hours:.1f} hrs"


def _hydrate_admin_ticket(conn: sqlite3.Connection, row: sqlite3.Row) -> Dict[str, Any]:
    data = _hydrate_ticket(conn, row)
    reporter = conn.execute(
        """
        SELECT u.full_name, u.email, r.name AS role
        FROM users u
        JOIN roles r ON r.id = u.role_id
        WHERE u.id = ?
        """,
        (row["reporter_id"],),
    ).fetchone()
    data["reporter_name"] = reporter["full_name"] if reporter else "Unknown"
    data["reporter_email"] = reporter["email"] if reporter else ""
    data["reporter_role"] = reporter["role"] if reporter else ""
    return data


@router.get("/stats")
def get_admin_stats(
    _admin: Dict[str, Any] = Depends(require_api_user(("admin",))),
    conn: sqlite3.Connection = Depends(get_db),
) -> Dict[str, Any]:
    """Compute dashboard statistics exclusively from ordinary_tickets."""
    row = conn.execute(
        """
        SELECT
            COUNT(*) AS total_reports,
            SUM(CASE WHEN status = 'Open' THEN 1 ELSE 0 END) AS open_count,
            SUM(CASE WHEN status = 'Assigned' THEN 1 ELSE 0 END) AS assigned_count,
            SUM(CASE WHEN status = 'In Progress' THEN 1 ELSE 0 END) AS in_progress_count,
            SUM(CASE WHEN status = 'Resolved' THEN 1 ELSE 0 END) AS resolved_count
        FROM ordinary_tickets
        """
    ).fetchone()

    resolved_rows = conn.execute(
        """
        SELECT created_at, resolved_at
        FROM ordinary_tickets
        WHERE status = 'Resolved' AND resolved_at IS NOT NULL
        """
    ).fetchall()

    avg_hours: Optional[float] = None
    if resolved_rows:
        durations = []
        for item in resolved_rows:
            start_dt = _parse_iso_utc(item["created_at"])
            end_dt = _parse_iso_utc(item["resolved_at"])
            diff_hours = max(0.0, (end_dt - start_dt).total_seconds() / 3600.0)
            durations.append(diff_hours)
        avg_hours = sum(durations) / len(durations)

    return {
        "total_reports": row["total_reports"] or 0,
        "open_count": row["open_count"] or 0,
        "assigned_count": row["assigned_count"] or 0,
        "in_progress_count": row["in_progress_count"] or 0,
        "resolved_count": row["resolved_count"] or 0,
        "average_resolution_hours": round(avg_hours, 2) if avg_hours is not None else None,
        "average_resolution_display": _format_avg_resolution(avg_hours),
    }


@router.get("/technicians")
def list_technicians(
    _admin: Dict[str, Any] = Depends(require_api_user(("admin",))),
    conn: sqlite3.Connection = Depends(get_db),
) -> Dict[str, Any]:
    """Return seeded active campus technicians."""
    rows = conn.execute(
        """
        SELECT id, full_name, specialty, email
        FROM technicians
        WHERE is_active = 1
        ORDER BY full_name ASC
        """
    ).fetchall()
    return {"technicians": [dict(r) for r in rows]}


@router.get("/tickets")
def list_all_ordinary_tickets(
    q: Optional[str] = Query(default=None),
    category: Optional[str] = Query(default=None),
    ticket_status: Optional[str] = Query(default=None, alias="status"),
    _admin: Dict[str, Any] = Depends(require_api_user(("admin",))),
    conn: sqlite3.Connection = Depends(get_db),
) -> Dict[str, Any]:
    """List ordinary campus tickets with optional search and filters."""
    clauses: List[str] = ["1 = 1"]
    params: List[Any] = []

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

    return {"tickets": [_hydrate_admin_ticket(conn, row) for row in rows]}


@router.get("/tickets/{ticket_ref}")
def get_admin_ticket_detail(
    ticket_ref: str,
    _admin: Dict[str, Any] = Depends(require_api_user(("admin",))),
    conn: sqlite3.Connection = Depends(get_db),
) -> Dict[str, Any]:
    """Retrieve full ordinary ticket details for admin review."""
    row = _find_ticket_row(conn, ticket_ref)
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ticket not found.")
    return {"ticket": _hydrate_admin_ticket(conn, row)}


@router.post("/tickets/{ticket_ref}/assign")
def assign_technician(
    ticket_ref: str,
    payload: AdminAssignRequest,
    admin: Dict[str, Any] = Depends(require_api_user(("admin",))),
    conn: sqlite3.Connection = Depends(get_db),
) -> Dict[str, Any]:
    """Assign or reassign a technician, enforcing reason on reassignment or reopen."""
    row = _find_ticket_row(conn, ticket_ref)
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ticket not found.")

    tech = conn.execute(
        "SELECT id, full_name FROM technicians WHERE id = ? AND is_active = 1",
        (payload.technician_id,),
    ).fetchone()
    if tech is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Selected technician not found.")

    current_status = row["status"]
    current_tech_id = row["assigned_technician_id"]
    clean_reason = (payload.reason or "").strip()

    if current_tech_id is not None and current_tech_id == tech["id"] and current_status != "Resolved":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Ticket is already assigned to this technician.",
        )

    is_reassignment = current_tech_id is not None and current_tech_id != tech["id"]
    is_reopen = current_status == "Resolved"
    if (is_reassignment or is_reopen) and not clean_reason:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="A non-empty reason is required when reassigning a technician or reopening a resolved ticket.",
        )

    now = utc_now_iso()
    if current_status in ("Open", "Resolved"):
        new_status = "Assigned"
        resolved_at = None
        history_reason = clean_reason or f"Assigned to {tech['full_name']}"
    else:
        new_status = current_status
        resolved_at = row["resolved_at"]
        history_reason = f"Reassigned to {tech['full_name']}: {clean_reason}"

    conn.execute(
        """
        UPDATE ordinary_tickets
        SET assigned_technician_id = ?, status = ?, updated_at = ?, resolved_at = ?
        WHERE id = ?
        """,
        (tech["id"], new_status, now, resolved_at, row["id"]),
    )
    conn.execute(
        """
        INSERT INTO ticket_status_history (
            ticket_id, old_status, new_status, changed_by_user_id, reason, changed_at
        )
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (row["id"], current_status, new_status, admin["id"], history_reason, now),
    )

    updated = _find_ticket_row(conn, str(row["id"]))
    assert updated is not None
    return {
        "message": f"Ticket {updated['ticket_code']} assigned to {tech['full_name']}.",
        "ticket": _hydrate_admin_ticket(conn, updated),
    }


@router.post("/tickets/{ticket_ref}/status")
def update_ticket_status(
    ticket_ref: str,
    payload: AdminStatusUpdateRequest,
    admin: Dict[str, Any] = Depends(require_api_user(("admin",))),
    conn: sqlite3.Connection = Depends(get_db),
) -> Dict[str, Any]:
    """Update ticket status while enforcing the standard workflow and reopen rules."""
    row = _find_ticket_row(conn, ticket_ref)
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ticket not found.")

    old_status = row["status"]
    new_status = payload.status
    clean_reason = (payload.reason or "").strip()
    tech_id = row["assigned_technician_id"]

    if payload.technician_id is not None:
        tech = conn.execute(
            "SELECT id FROM technicians WHERE id = ? AND is_active = 1",
            (payload.technician_id,),
        ).fetchone()
        if tech is None:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Selected technician not found.")
        if tech_id is not None and tech_id != payload.technician_id and not clean_reason:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="A non-empty reason is required when changing the assigned technician.",
            )
        tech_id = payload.technician_id

    if new_status == old_status:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Ticket is already in '{old_status}' status.",
        )

    allowed_standard = {
        "Open": {"Assigned"},
        "Assigned": {"In Progress"},
        "In Progress": {"Resolved"},
    }
    is_reopen = old_status == "Resolved" and new_status in ("Open", "Assigned")

    if not is_reopen and new_status not in allowed_standard.get(old_status, set()):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Invalid status transition from '{old_status}' to '{new_status}'. "
                "Standard flow is Open -> Assigned -> In Progress -> Resolved."
            ),
        )

    if is_reopen and not clean_reason:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="A non-empty reason is required when reopening a resolved ticket.",
        )

    if new_status == "Assigned" and tech_id is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="A technician must be selected to move a ticket to 'Assigned'.",
        )

    now = utc_now_iso()
    resolved_at = now if new_status == "Resolved" else None
    if new_status == "Open" and is_reopen and payload.technician_id is None:
        tech_id = None

    conn.execute(
        """
        UPDATE ordinary_tickets
        SET status = ?, assigned_technician_id = ?, updated_at = ?, resolved_at = ?
        WHERE id = ?
        """,
        (new_status, tech_id, now, resolved_at, row["id"]),
    )
    conn.execute(
        """
        INSERT INTO ticket_status_history (
            ticket_id, old_status, new_status, changed_by_user_id, reason, changed_at
        )
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (
            row["id"],
            old_status,
            new_status,
            admin["id"],
            clean_reason or f"Status updated from {old_status} to {new_status}",
            now,
        ),
    )

    updated = _find_ticket_row(conn, str(row["id"]))
    assert updated is not None
    return {
        "message": f"Ticket {updated['ticket_code']} updated to {new_status}.",
        "ticket": _hydrate_admin_ticket(conn, updated),
    }


@router.post("/tickets/{ticket_ref}/notes", status_code=status.HTTP_201_CREATED)
def add_resolution_note(
    ticket_ref: str,
    payload: AdminNoteRequest,
    admin: Dict[str, Any] = Depends(require_api_user(("admin",))),
    conn: sqlite3.Connection = Depends(get_db),
) -> Dict[str, Any]:
    """Append an admin resolution note to an ordinary campus ticket."""
    row = _find_ticket_row(conn, ticket_ref)
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ticket not found.")

    now = utc_now_iso()
    conn.execute(
        """
        INSERT INTO resolution_notes (ticket_id, author_user_id, note, created_at)
        VALUES (?, ?, ?, ?)
        """,
        (row["id"], admin["id"], payload.note, now),
    )
    conn.execute(
        "UPDATE ordinary_tickets SET updated_at = ? WHERE id = ?",
        (now, row["id"]),
    )

    updated = _find_ticket_row(conn, str(row["id"]))
    assert updated is not None
    return {
        "message": "Resolution note added.",
        "ticket": _hydrate_admin_ticket(conn, updated),
    }
