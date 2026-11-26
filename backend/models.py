"""Domain constants, validation models, and SQL schema definitions."""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator

ROLES = ("student", "teacher", "admin", "safeguarding_officer")

ORDINARY_CATEGORIES = ("Hardware", "Software", "Network", "Equipment", "Facility")
TICKET_STATUSES = ("Open", "Assigned", "In Progress", "Resolved")

SAFEGUARDING_CASE_TYPES = ("VAWG", "VAB")
SAFEGUARDING_STATUSES = ("Submitted", "Under Review", "Action Taken", "Closed")

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS roles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    full_name TEXT NOT NULL,
    email TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    role_id INTEGER NOT NULL,
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    FOREIGN KEY (role_id) REFERENCES roles(id) ON DELETE RESTRICT
);

CREATE TABLE IF NOT EXISTS user_sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL UNIQUE,
    user_id INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    revoked_at TEXT,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS technicians (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    full_name TEXT NOT NULL,
    specialty TEXT NOT NULL,
    email TEXT NOT NULL UNIQUE,
    is_active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS ordinary_tickets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ticket_code TEXT NOT NULL UNIQUE,
    reporter_id INTEGER NOT NULL,
    category TEXT NOT NULL CHECK (category IN ('Hardware', 'Software', 'Network', 'Equipment', 'Facility')),
    title TEXT NOT NULL,
    description TEXT NOT NULL,
    location TEXT NOT NULL,
    attachment_filename TEXT,
    attachment_original_name TEXT,
    status TEXT NOT NULL DEFAULT 'Open' CHECK (status IN ('Open', 'Assigned', 'In Progress', 'Resolved')),
    assigned_technician_id INTEGER,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    resolved_at TEXT,
    FOREIGN KEY (reporter_id) REFERENCES users(id) ON DELETE RESTRICT,
    FOREIGN KEY (assigned_technician_id) REFERENCES technicians(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS ticket_status_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ticket_id INTEGER NOT NULL,
    old_status TEXT,
    new_status TEXT NOT NULL,
    changed_by_user_id INTEGER NOT NULL,
    reason TEXT,
    changed_at TEXT NOT NULL,
    FOREIGN KEY (ticket_id) REFERENCES ordinary_tickets(id) ON DELETE CASCADE,
    FOREIGN KEY (changed_by_user_id) REFERENCES users(id) ON DELETE RESTRICT
);

CREATE TABLE IF NOT EXISTS resolution_notes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ticket_id INTEGER NOT NULL,
    author_user_id INTEGER NOT NULL,
    note TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (ticket_id) REFERENCES ordinary_tickets(id) ON DELETE CASCADE,
    FOREIGN KEY (author_user_id) REFERENCES users(id) ON DELETE RESTRICT
);

CREATE TABLE IF NOT EXISTS confidential_cases (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    case_code TEXT NOT NULL UNIQUE,
    case_type TEXT NOT NULL CHECK (case_type IN ('VAWG', 'VAB')),
    reporter_user_id INTEGER,
    is_identity_omitted INTEGER NOT NULL DEFAULT 0 CHECK (is_identity_omitted IN (0, 1)),
    incident_summary TEXT NOT NULL,
    incident_location TEXT,
    incident_datetime_text TEXT,
    immediate_safety_note TEXT,
    status TEXT NOT NULL DEFAULT 'Submitted' CHECK (status IN ('Submitted', 'Under Review', 'Action Taken', 'Closed')),
    officer_notes TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (reporter_user_id) REFERENCES users(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS confidential_access_audit (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    case_id INTEGER,
    officer_user_id INTEGER NOT NULL,
    action TEXT NOT NULL,
    details TEXT,
    accessed_at TEXT NOT NULL,
    FOREIGN KEY (case_id) REFERENCES confidential_cases(id) ON DELETE SET NULL,
    FOREIGN KEY (officer_user_id) REFERENCES users(id) ON DELETE RESTRICT
);

CREATE INDEX IF NOT EXISTS idx_ordinary_tickets_reporter ON ordinary_tickets(reporter_id);
CREATE INDEX IF NOT EXISTS idx_ordinary_tickets_status ON ordinary_tickets(status);
CREATE INDEX IF NOT EXISTS idx_ticket_history_ticket ON ticket_status_history(ticket_id);
CREATE INDEX IF NOT EXISTS idx_resolution_notes_ticket ON resolution_notes(ticket_id);
CREATE INDEX IF NOT EXISTS idx_user_sessions_sid ON user_sessions(session_id);
CREATE INDEX IF NOT EXISTS idx_confidential_cases_type ON confidential_cases(case_type);
CREATE INDEX IF NOT EXISTS idx_confidential_audit_officer ON confidential_access_audit(officer_user_id);
"""


class LoginRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=254)
    password: str = Field(..., min_length=1, max_length=200)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        cleaned = value.strip().lower()
        if "@" not in cleaned or "." not in cleaned.split("@", 1)[-1]:
            raise ValueError("Please provide a valid email address.")
        return cleaned


class AdminAssignRequest(BaseModel):
    technician_id: int = Field(..., ge=1)
    reason: Optional[str] = Field(default=None, max_length=500)


class AdminStatusUpdateRequest(BaseModel):
    status: Literal["Open", "Assigned", "In Progress", "Resolved"]
    reason: Optional[str] = Field(default=None, max_length=500)
    technician_id: Optional[int] = Field(default=None, ge=1)


class AdminNoteRequest(BaseModel):
    note: str = Field(..., min_length=2, max_length=2000)

    @field_validator("note")
    @classmethod
    def strip_note(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("Resolution note must be at least 2 characters.")
        return cleaned


class ConfidentialReportRequest(BaseModel):
    case_type: Literal["VAWG", "VAB"]
    omit_identity: bool = False
    incident_summary: str = Field(..., min_length=15, max_length=4000)
    incident_location: Optional[str] = Field(default=None, max_length=200)
    incident_datetime_text: Optional[str] = Field(default=None, max_length=150)
    immediate_safety_note: Optional[str] = Field(default=None, max_length=1000)

    @field_validator("incident_summary")
    @classmethod
    def clean_summary(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 15:
            raise ValueError("Incident summary must be at least 15 characters.")
        return cleaned

    @field_validator("incident_location", "incident_datetime_text", "immediate_safety_note")
    @classmethod
    def clean_optional_text(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned if cleaned else None


class SafeguardingUpdateRequest(BaseModel):
    status: Literal["Submitted", "Under Review", "Action Taken", "Closed"]
    officer_notes: Optional[str] = Field(default=None, max_length=4000)

    @field_validator("officer_notes")
    @classmethod
    def clean_notes(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned if cleaned else None
