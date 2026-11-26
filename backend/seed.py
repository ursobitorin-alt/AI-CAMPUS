"""Idempotent database seeding for roles, demo accounts, and technicians."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from backend.database import db_session, utc_now_iso
from backend.models import ROLES
from backend.security import hash_password

DEMO_USERS = (
    ("Maya Patel (Student)", "student.demo@college.edu", "StudentDemo!2026", "student"),
    ("Dr. Liam O'Connor (Teacher)", "teacher.demo@college.edu", "TeacherDemo!2026", "teacher"),
    ("Jordan Reyes (Campus Admin)", "admin.demo@college.edu", "AdminDemo!2026", "admin"),
    (
        "Elena Vance (Safeguarding Officer)",
        "safeguarding.demo@college.edu",
        "SafeguardDemo!2026",
        "safeguarding_officer",
    ),
)

DEMO_TECHNICIANS = (
    ("Marcus Chen", "Hardware & Workstations", "m.chen.tech@college.edu"),
    ("Priya Nair", "Software & Academic Systems", "p.nair.tech@college.edu"),
    ("Devon Brooks", "Campus Network & Wi-Fi", "d.brooks.tech@college.edu"),
    ("Hannah Alverez", "Lab & AV Equipment", "h.alverez.tech@college.edu"),
    ("Samuel Osei", "Facilities & Infrastructure", "s.osei.tech@college.edu"),
)


def seed_database(db_path: Optional[Path] = None) -> None:
    """Idempotently populate roles, demo user accounts, and technicians."""
    now = utc_now_iso()
    with db_session(db_path) as conn:
        for role_name in ROLES:
            conn.execute(
                "INSERT OR IGNORE INTO roles (name) VALUES (?)",
                (role_name,),
            )

        role_rows = conn.execute("SELECT id, name FROM roles").fetchall()
        role_map = {row["name"]: row["id"] for row in role_rows}

        for full_name, email, plain_password, role_name in DEMO_USERS:
            existing = conn.execute(
                "SELECT id FROM users WHERE email = ?",
                (email,),
            ).fetchone()
            if existing is None:
                conn.execute(
                    """
                    INSERT INTO users (full_name, email, password_hash, role_id, is_active, created_at)
                    VALUES (?, ?, ?, ?, 1, ?)
                    """,
                    (full_name, email, hash_password(plain_password), role_map[role_name], now),
                )

        for full_name, specialty, email in DEMO_TECHNICIANS:
            conn.execute(
                """
                INSERT OR IGNORE INTO technicians (full_name, specialty, email, is_active)
                VALUES (?, ?, ?, 1)
                """,
                (full_name, specialty, email),
            )
