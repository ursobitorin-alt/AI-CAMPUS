"""Confidential VAWG/VAB reporting and Authorised Safeguarding Officer APIs."""

from __future__ import annotations

import sqlite3
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status

from backend.auth import require_api_user
from backend.database import get_db, utc_now_iso
from backend.models import (
    SAFEGUARDING_CASE_TYPES,
    SAFEGUARDING_STATUSES,
    ConfidentialReportRequest,
    SafeguardingUpdateRequest,
)

router = APIRouter(tags=["safeguarding"])


def _generate_case_code(conn: sqlite3.Connection, case_type: str) -> str:
    prefix = f"SFG-{case_type}-"
    row = conn.execute(
        """
        SELECT case_code
        FROM confidential_cases
        WHERE case_code LIKE ?
        ORDER BY id DESC
        LIMIT 1
        """,
        (f"{prefix}%",),
    ).fetchone()
    next_num = 1
    if row is not None:
        try:
            next_num = int(row["case_code"].split("-")[-1]) + 1
        except (ValueError, IndexError):
            next_num = 1
    while True:
        candidate = f"{prefix}{next_num:04d}"
        exists = conn.execute(
            "SELECT 1 FROM confidential_cases WHERE case_code = ?",
            (candidate,),
        ).fetchone()
        if exists is None:
            return candidate
        next_num += 1


def _record_audit(
    conn: sqlite3.Connection,
    officer_user_id: int,
    action: str,
    case_id: Optional[int] = None,
    details: Optional[str] = None,
) -> None:
    conn.execute(
        """
        INSERT INTO confidential_access_audit (
            case_id, officer_user_id, action, details, accessed_at
        )
        VALUES (?, ?, ?, ?, ?)
        """,
        (case_id, officer_user_id, action, details, utc_now_iso()),
    )


def _find_case_row(conn: sqlite3.Connection, case_ref: str) -> Optional[sqlite3.Row]:
    cleaned = case_ref.strip()
    if cleaned.isdigit():
        return conn.execute(
            """
            SELECT
                c.*,
                u.full_name AS reporter_name,
                u.email AS reporter_email,
                r.name AS reporter_role
            FROM confidential_cases c
            LEFT JOIN users u ON u.id = c.reporter_user_id
            LEFT JOIN roles r ON r.id = u.role_id
            WHERE c.id = ?
            """,
            (int(cleaned),),
        ).fetchone()
    return conn.execute(
        """
        SELECT
            c.*,
            u.full_name AS reporter_name,
            u.email AS reporter_email,
            r.name AS reporter_role
        FROM confidential_cases c
        LEFT JOIN users u ON u.id = c.reporter_user_id
        LEFT JOIN roles r ON r.id = u.role_id
        WHERE upper(c.case_code) = upper(?)
        """,
        (cleaned,),
    ).fetchone()


def _serialize_case(row: sqlite3.Row) -> Dict[str, Any]:
    omitted = bool(row["is_identity_omitted"]) or row["reporter_user_id"] is None
    return {
        "id": row["id"],
        "case_code": row["case_code"],
        "case_type": row["case_type"],
        "is_identity_omitted": bool(row["is_identity_omitted"]),
        "reporter_display": (
            "Identity Omitted by Reporter"
            if omitted
            else f"{row['reporter_name']} ({row['reporter_email']})"
        ),
        "reporter_role": None if omitted else row["reporter_role"],
        "incident_summary": row["incident_summary"],
        "incident_location": row["incident_location"],
        "incident_datetime_text": row["incident_datetime_text"],
        "immediate_safety_note": row["immediate_safety_note"],
        "status": row["status"],
        "officer_notes": row["officer_notes"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


@router.post("/api/confidential-reports", status_code=status.HTTP_201_CREATED)
def submit_confidential_report(
    payload: ConfidentialReportRequest,
    user: Dict[str, Any] = Depends(require_api_user(("student", "teacher"))),
    conn: sqlite3.Connection = Depends(get_db),
) -> Dict[str, Any]:
    """Submit a confidential VAWG or VAB case isolated from ordinary tickets."""
    now = utc_now_iso()
    case_code = _generate_case_code(conn, payload.case_type)
    reporter_id = None if payload.omit_identity else user["id"]
    is_omitted_int = 1 if payload.omit_identity else 0

    conn.execute(
        """
        INSERT INTO confidential_cases (
            case_code, case_type, reporter_user_id, is_identity_omitted,
            incident_summary, incident_location, incident_datetime_text,
            immediate_safety_note, status, officer_notes, created_at, updated_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'Submitted', NULL, ?, ?)
        """,
        (
            case_code,
            payload.case_type,
            reporter_id,
            is_omitted_int,
            payload.incident_summary,
            payload.incident_location,
            payload.incident_datetime_text,
            payload.immediate_safety_note,
            now,
            now,
        ),
    )

    return {
        "message": (
            f"Confidential {payload.case_type} report recorded. Reference: {case_code}. "
            "Only Authorised Safeguarding Officers can access this record."
        ),
        "case": {
            "case_code": case_code,
            "case_type": payload.case_type,
            "is_identity_omitted": payload.omit_identity,
            "status": "Submitted",
            "created_at": now,
        },
    }


@router.get("/api/safeguarding/cases")
def list_safeguarding_cases(
    case_type: Optional[str] = Query(default=None),
    case_status: Optional[str] = Query(default=None, alias="status"),
    q: Optional[str] = Query(default=None),
    officer: Dict[str, Any] = Depends(require_api_user(("safeguarding_officer",))),
    conn: sqlite3.Connection = Depends(get_db),
) -> Dict[str, Any]:
    """List confidential VAWG/VAB cases and record an immutable audit entry."""
    clauses: List[str] = ["1 = 1"]
    params: List[Any] = []

    if case_type and case_type.strip():
        clean_type = case_type.strip().upper()
        if clean_type not in SAFEGUARDING_CASE_TYPES:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid case_type filter.")
        clauses.append("c.case_type = ?")
        params.append(clean_type)

    if case_status and case_status.strip():
        clean_status = case_status.strip()
        if clean_status not in SAFEGUARDING_STATUSES:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid status filter.")
        clauses.append("c.status = ?")
        params.append(clean_status)

    if q and q.strip():
        like_term = f"%{q.strip()}%"
        clauses.append("(c.case_code LIKE ? OR c.incident_summary LIKE ? OR c.incident_location LIKE ?)")
        params.extend([like_term, like_term, like_term])

    where_sql = " AND ".join(clauses)
    rows = conn.execute(
        f"""
        SELECT
            c.*,
            u.full_name AS reporter_name,
            u.email AS reporter_email,
            r.name AS reporter_role
        FROM confidential_cases c
        LEFT JOIN users u ON u.id = c.reporter_user_id
        LEFT JOIN roles r ON r.id = u.role_id
        WHERE {where_sql}
        ORDER BY c.created_at DESC, c.id DESC
        """,
        params,
    ).fetchall()

    filter_note = f"type={case_type or 'ALL'}, status={case_status or 'ALL'}, count={len(rows)}"
    _record_audit(conn, officer["id"], "LIST_CASES", case_id=None, details=filter_note)

    return {"cases": [_serialize_case(row) for row in rows]}


@router.get("/api/safeguarding/cases/{case_ref}")
def get_safeguarding_case(
    case_ref: str,
    officer: Dict[str, Any] = Depends(require_api_user(("safeguarding_officer",))),
    conn: sqlite3.Connection = Depends(get_db),
) -> Dict[str, Any]:
    """Retrieve a confidential case detail and log an immutable VIEW_CASE audit entry."""
    row = _find_case_row(conn, case_ref)
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Confidential case not found.")

    _record_audit(
        conn,
        officer["id"],
        "VIEW_CASE",
        case_id=row["id"],
        details=f"Opened confidential case {row['case_code']}",
    )
    return {"case": _serialize_case(row)}


@router.patch("/api/safeguarding/cases/{case_ref}")
def update_safeguarding_case(
    case_ref: str,
    payload: SafeguardingUpdateRequest,
    officer: Dict[str, Any] = Depends(require_api_user(("safeguarding_officer",))),
    conn: sqlite3.Connection = Depends(get_db),
) -> Dict[str, Any]:
    """Update confidential case status/notes and log an immutable UPDATE_CASE audit entry."""
    row = _find_case_row(conn, case_ref)
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Confidential case not found.")

    now = utc_now_iso()
    conn.execute(
        """
        UPDATE confidential_cases
        SET status = ?, officer_notes = ?, updated_at = ?
        WHERE id = ?
        """,
        (payload.status, payload.officer_notes, now, row["id"]),
    )

    _record_audit(
        conn,
        officer["id"],
        "UPDATE_CASE",
        case_id=row["id"],
        details=f"Case {row['case_code']}: status '{row['status']}' -> '{payload.status}'",
    )

    updated = _find_case_row(conn, str(row["id"]))
    assert updated is not None
    return {
        "message": f"Case {updated['case_code']} updated to {payload.status}.",
        "case": _serialize_case(updated),
    }


@router.get("/api/safeguarding/audit")
def list_safeguarding_audit(
    _officer: Dict[str, Any] = Depends(require_api_user(("safeguarding_officer",))),
    conn: sqlite3.Connection = Depends(get_db),
) -> Dict[str, Any]:
    """Return immutable safeguarding access audit entries."""
    rows = conn.execute(
        """
        SELECT
            a.id,
            a.case_id,
            c.case_code AS case_code,
            a.officer_user_id,
            u.full_name AS officer_name,
            u.email AS officer_email,
            a.action,
            a.details,
            a.accessed_at
        FROM confidential_access_audit a
        JOIN users u ON u.id = a.officer_user_id
        LEFT JOIN confidential_cases c ON c.id = a.case_id
        ORDER BY a.id DESC
        LIMIT 100
        """
    ).fetchall()
    return {"audit_entries": [dict(r) for r in rows]}
