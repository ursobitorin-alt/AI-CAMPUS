"""End-to-end automated security, RBAC, workflow, and isolation tests."""

from __future__ import annotations

import importlib
import os
import sys
from pathlib import Path
from typing import Dict

import pytest
from fastapi.testclient import TestClient

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Create an isolated TestClient backed by a fresh temporary SQLite DB and uploads dir."""
    db_file = tmp_path / "test_portal.db"
    uploads_dir = tmp_path / "uploads_ordinary"
    uploads_dir.mkdir(parents=True, exist_ok=True)

    monkeypatch.setenv("DATABASE_PATH", str(db_file))
    monkeypatch.setenv("SESSION_SECRET_KEY", "pytest-deterministic-secret-key-0123456789")
    monkeypatch.setenv("PORTAL_ENV", "test")

    import backend.config as config
    importlib.reload(config)
    config.DATABASE_PATH = db_file
    config.UPLOADS_DIR = uploads_dir

    import backend.main as main_mod
    importlib.reload(main_mod)

    with TestClient(main_mod.create_app()) as test_client:
        yield test_client, uploads_dir


def _login(client: TestClient, email: str, password: str):
    return client.post("/api/auth/login", json={"email": email, "password": password})


def _valid_png_bytes() -> bytes:
    # Minimal valid PNG header + IHDR chunk bytes sufficient for magic byte & signature check
    return b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15c4"


def test_unauthenticated_routes_and_security_headers(client):
    tc, _ = client

    for path in ("/", "/home", "/report", "/solutions", "/track", "/admin", "/report-vawg", "/report-vab", "/safeguarding"):
        res = tc.get(path, follow_redirects=False)
        assert res.status_code == 302, f"Expected 302 for {path}, got {res.status_code}"
        assert res.headers["location"] == "/login"
        assert res.headers["x-content-type-options"] == "nosniff"
        assert res.headers["x-frame-options"] == "DENY"

    for api_path in ("/api/auth/me", "/api/tickets", "/api/admin/stats", "/api/admin/tickets", "/api/safeguarding/cases"):
        res = tc.get(api_path)
        assert res.status_code == 401, f"Expected 401 for {api_path}, got {res.status_code}"


def test_login_redirects_cookie_flags_and_logout_invalidation(client):
    tc, _ = client

    bad = _login(tc, "student.demo@college.edu", "WrongPassword!")
    assert bad.status_code == 401

    expected_landings: Dict[str, tuple[str, str]] = {
        "student.demo@college.edu": ("StudentDemo!2026", "/home"),
        "teacher.demo@college.edu": ("TeacherDemo!2026", "/home"),
        "admin.demo@college.edu": ("AdminDemo!2026", "/admin"),
        "safeguarding.demo@college.edu": ("SafeguardDemo!2026", "/safeguarding"),
    }

    for email, (pw, landing) in expected_landings.items():
        res = _login(tc, email, pw)
        assert res.status_code == 200
        assert res.json()["redirect_url"] == landing
        set_cookie = res.headers.get("set-cookie", "")
        assert "HttpOnly" in set_cookie
        assert "SameSite=lax" in set_cookie or "SameSite=Lax" in set_cookie

        saved_cookie = tc.cookies.get("college_portal_session")
        assert saved_cookie

        logout_res = tc.post("/api/auth/logout", follow_redirects=False)
        assert logout_res.status_code == 302
        assert logout_res.headers["location"] == "/login"

        # Replay revoked session cookie directly
        tc.cookies.set("college_portal_session", saved_cookie)
        assert tc.get("/api/auth/me").status_code == 401
        assert tc.get("/home", follow_redirects=False).status_code == 302
        tc.cookies.clear()


def test_rbac_matrix_enforcement(client):
    tc, _ = client

    # Student RBAC
    assert _login(tc, "student.demo@college.edu", "StudentDemo!2026").status_code == 200
    assert tc.get("/home").status_code == 200
    assert tc.get("/report").status_code == 200
    assert tc.get("/solutions").status_code == 200
    assert tc.get("/track").status_code == 200
    assert tc.get("/report-vawg").status_code == 200
    assert tc.get("/report-vab").status_code == 200
    assert tc.get("/admin").status_code == 403
    assert tc.get("/safeguarding").status_code == 403
    assert tc.get("/api/admin/tickets").status_code == 403
    assert tc.get("/api/safeguarding/cases").status_code == 403

    # Admin RBAC
    assert _login(tc, "admin.demo@college.edu", "AdminDemo!2026").status_code == 200
    assert tc.get("/admin").status_code == 200
    assert tc.get("/solutions").status_code == 200
    assert tc.get("/api/admin/stats").status_code == 200
    assert tc.get("/home").status_code == 403
    assert tc.get("/safeguarding").status_code == 403
    assert tc.get("/api/tickets").status_code == 403
    assert tc.get("/api/safeguarding/cases").status_code == 403
    assert tc.post(
        "/api/confidential-reports",
        json={"case_type": "VAWG", "incident_summary": "Admin should be forbidden from confidential submit"},
    ).status_code == 403

    # Safeguarding Officer RBAC
    assert _login(tc, "safeguarding.demo@college.edu", "SafeguardDemo!2026").status_code == 200
    assert tc.get("/safeguarding").status_code == 200
    assert tc.get("/api/safeguarding/cases").status_code == 200
    assert tc.get("/admin").status_code == 403
    assert tc.get("/home").status_code == 403
    assert tc.get("/solutions").status_code == 403
    assert tc.get("/api/admin/tickets").status_code == 403
    assert tc.get("/api/tickets").status_code == 403


def test_ordinary_ticket_upload_ownership_and_admin_workflow(client):
    tc, uploads_dir = client

    # Student submits ticket with spoofed PNG (rejected)
    assert _login(tc, "student.demo@college.edu", "StudentDemo!2026").status_code == 200
    bad_upload = tc.post(
        "/api/tickets",
        data={
            "category": "Hardware",
            "title": "Broken Lab Monitor",
            "description": "The monitor in Science Lab B does not power on at all.",
            "location": "Science Lab B",
        },
        files={"attachment": ("evil.png", b"<html>not a png</html>", "image/png")},
    )
    assert bad_upload.status_code == 400

    # Student submits valid ticket with real PNG magic bytes
    ok_upload = tc.post(
        "/api/tickets",
        data={
            "category": "Hardware",
            "title": "Projector No Signal in Room 101",
            "description": "Ceiling projector powers on but displays No Signal from lectern HDMI.",
            "location": "Main Building Room 101",
        },
        files={"attachment": ("../../weird_name.png", _valid_png_bytes(), "image/png")},
    )
    assert ok_upload.status_code == 201
    ticket = ok_upload.json()["ticket"]
    ticket_id = ticket["id"]
    assert ticket["ticket_code"].startswith("CMP-")
    assert ticket["status"] == "Open"
    assert len(ticket["status_history"]) == 1
    assert len(list(uploads_dir.glob("*.png"))) == 1

    # Owner can view ticket and attachment
    assert tc.get(f"/api/tickets/{ticket_id}").status_code == 200
    assert tc.get(f"/api/tickets/{ticket_id}/attachment").status_code == 200

    # Teacher cannot view Student's ticket or attachment
    assert _login(tc, "teacher.demo@college.edu", "TeacherDemo!2026").status_code == 200
    assert tc.get("/api/tickets").json()["tickets"] == []
    assert tc.get(f"/api/tickets/{ticket_id}").status_code == 404
    assert tc.get(f"/api/tickets/{ticket_id}/attachment").status_code == 404

    # Safeguarding officer cannot download ordinary ticket attachment
    assert _login(tc, "safeguarding.demo@college.edu", "SafeguardDemo!2026").status_code == 200
    assert tc.get(f"/api/tickets/{ticket_id}/attachment").status_code == 403

    # Admin workflow checks
    assert _login(tc, "admin.demo@college.edu", "AdminDemo!2026").status_code == 200
    stats0 = tc.get("/api/admin/stats").json()
    assert stats0["total_reports"] == 1
    assert stats0["average_resolution_display"] == "N/A"

    techs = tc.get("/api/admin/technicians").json()["technicians"]
    assert len(techs) >= 4
    tech1, tech2 = techs[0]["id"], techs[1]["id"]

    # Invalid skip transition Open -> Resolved
    assert (
        tc.post(f"/api/admin/tickets/{ticket_id}/status", json={"status": "Resolved"}).status_code
        == 400
    )

    # Assign technician -> Open moves to Assigned
    assign1 = tc.post(f"/api/admin/tickets/{ticket_id}/assign", json={"technician_id": tech1})
    assert assign1.status_code == 200
    assert assign1.json()["ticket"]["status"] == "Assigned"

    # Reassign without reason -> rejected
    assert (
        tc.post(f"/api/admin/tickets/{ticket_id}/assign", json={"technician_id": tech2}).status_code
        == 400
    )
    # Reassign with reason -> accepted
    reassign = tc.post(
        f"/api/admin/tickets/{ticket_id}/assign",
        json={"technician_id": tech2, "reason": "Specialist unavailable today"},
    )
    assert reassign.status_code == 200

    # Assigned -> In Progress -> Resolved
    assert (
        tc.post(f"/api/admin/tickets/{ticket_id}/status", json={"status": "In Progress"}).status_code
        == 200
    )
    assert (
        tc.post(f"/api/admin/tickets/{ticket_id}/status", json={"status": "Resolved"}).status_code
        == 200
    )

    # Reopen without reason -> rejected
    assert (
        tc.post(f"/api/admin/tickets/{ticket_id}/status", json={"status": "Open"}).status_code
        == 400
    )
    # Reopen with reason -> accepted
    reopen = tc.post(
        f"/api/admin/tickets/{ticket_id}/status",
        json={"status": "Assigned", "reason": "Issue recurred after restart"},
    )
    assert reopen.status_code == 200
    assert reopen.json()["ticket"]["status"] == "Assigned"

    # Resolve again and add resolution note
    assert (
        tc.post(f"/api/admin/tickets/{ticket_id}/status", json={"status": "In Progress"}).status_code
        == 200
    )
    assert (
        tc.post(f"/api/admin/tickets/{ticket_id}/status", json={"status": "Resolved"}).status_code
        == 200
    )
    note_res = tc.post(
        f"/api/admin/tickets/{ticket_id}/notes",
        json={"note": "Replaced faulty wall HDMI coupler and tested lectern output."},
    )
    assert note_res.status_code == 201

    stats1 = tc.get("/api/admin/stats").json()
    assert stats1["resolved_count"] == 1
    assert stats1["average_resolution_display"] != "N/A"

    # Student sees full history and resolution note on track endpoint
    assert _login(tc, "student.demo@college.edu", "StudentDemo!2026").status_code == 200
    tracked = tc.get(f"/api/tickets/{ticket_id}").json()["ticket"]
    assert tracked["status"] == "Resolved"
    assert len(tracked["resolution_notes"]) == 1
    assert len(tracked["status_history"]) >= 5


def test_confidential_safeguarding_isolation_and_audit(client):
    tc, _ = client

    # Student submits VAWG with omit_identity=True
    assert _login(tc, "student.demo@college.edu", "StudentDemo!2026").status_code == 200
    vawg = tc.post(
        "/api/confidential-reports",
        json={
            "case_type": "VAWG",
            "omit_identity": True,
            "incident_summary": "Confidential harassment incident reported near north courtyard.",
            "incident_location": "North Courtyard",
        },
    )
    assert vawg.status_code == 201
    vawg_code = vawg.json()["case"]["case_code"]
    assert vawg_code.startswith("SFG-VAWG-")

    # Teacher submits VAB with omit_identity=False
    assert _login(tc, "teacher.demo@college.edu", "TeacherDemo!2026").status_code == 200
    vab = tc.post(
        "/api/confidential-reports",
        json={
            "case_type": "VAB",
            "omit_identity": False,
            "incident_summary": "Student disclosed bullying and physical intimidation outside sports hall.",
            "incident_location": "Sports Hall",
        },
    )
    assert vab.status_code == 201
    vab_code = vab.json()["case"]["case_code"]
    assert vab_code.startswith("SFG-VAB-")

    # Admin must NEVER see confidential counts, cases, or search matches
    assert _login(tc, "admin.demo@college.edu", "AdminDemo!2026").status_code == 200
    admin_stats = tc.get("/api/admin/stats").json()
    assert admin_stats["total_reports"] == 0
    assert tc.get(f"/api/admin/tickets?q={vawg_code}").json()["tickets"] == []
    assert tc.get("/api/admin/tickets?q=courtyard").json()["tickets"] == []

    # Safeguarding officer reviews and updates cases, generating immutable audit trail
    assert _login(tc, "safeguarding.demo@college.edu", "SafeguardDemo!2026").status_code == 200
    list_res = tc.get("/api/safeguarding/cases")
    assert list_res.status_code == 200
    cases = list_res.json()["cases"]
    assert len(cases) == 2

    vawg_detail = tc.get(f"/api/safeguarding/cases/{vawg_code}").json()["case"]
    assert vawg_detail["reporter_display"] == "Identity Omitted by Reporter"

    vab_detail = tc.get(f"/api/safeguarding/cases/{vab_code}").json()["case"]
    assert "teacher.demo@college.edu" in vab_detail["reporter_display"]

    upd = tc.patch(
        f"/api/safeguarding/cases/{vawg_code}",
        json={"status": "Under Review", "officer_notes": "Assigned to senior safeguarding lead."},
    )
    assert upd.status_code == 200
    assert upd.json()["case"]["status"] == "Under Review"

    audit = tc.get("/api/safeguarding/audit").json()["audit_entries"]
    actions = [entry["action"] for entry in audit]
    assert "LIST_CASES" in actions
    assert "VIEW_CASE" in actions
    assert "UPDATE_CASE" in actions
