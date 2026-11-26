# College Issue Reporting Portal

A full-stack, security-hardened web application built with **FastAPI**, **SQLite**, and **HTML5/CSS3/Vanilla JS** serving both API endpoints and authenticated HTML pages from a single origin (`http://127.0.0.1:8000`).

## Features

- **Mandatory Login & Single-Origin Serving:** Unauthenticated page visits redirect (`302`) to `/login`; unauthenticated API requests return `401`; unauthorized role requests return `403`.
- **Server-Side Sessions:** Signed `itsdangerous` tokens stored in `HttpOnly`, `SameSite=Lax` cookies backed by a persistent `user_sessions` table in SQLite (`bcrypt` password hashing, session revocation on logout).
- **Role-Based Access Control (RBAC):**
  - **Student & Teacher:** Report ordinary campus issues (`Hardware`, `Software`, `Network`, `Equipment`, `Facility`), browse safety-aware troubleshooting solutions, track only their own ordinary tickets, and submit confidential `VAWG` or `VAB` safeguarding reports.
  - **Admin:** Manage all ordinary campus tickets, assign/reassign technicians (requiring a reason on reassignment/reopen), enforce status transitions (`Open → Assigned → In Progress → Resolved`), add resolution notes, and view ordinary ticket statistics. Strictly isolated from confidential safeguarding cases.
  - **Authorised Safeguarding Officer:** Exclusive access to `/safeguarding` and `/api/safeguarding/*` for reviewing and updating `VAWG`/`VAB` cases with an immutable `confidential_access_audit` trail.
- **Hardened File Uploads:** Validated by extension (`.jpg`, `.jpeg`, `.png`, `.webp`), MIME type, magic-byte signature, and size (`<= 5 MB`), stored under `uploads/ordinary/` with UUID4 filenames and served only via authenticated ownership/admin checks.

## Environment Setup

1. Create and activate a Python 3.11+ virtual environment and install dependencies:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

2. Configure `.env` (optional for local dev; copy from `.env.example`):

```powershell
Copy-Item .env.example .env
```

Generate a strong `SESSION_SECRET_KEY`:

```powershell
.\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(32))"
```

If `SESSION_SECRET_KEY` is omitted in local development, the app generates a secure runtime fallback with a warning.

## Running the Portal

Start the single-origin FastAPI + Uvicorn server:

```powershell
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

Open `http://127.0.0.1:8000` in your browser.

## Demo Accounts (Seeded Idempotently on Startup)

| Role | Email | Password | Landing Route |
| :--- | :--- | :--- | :--- |
| Student | `student.demo@college.edu` | `StudentDemo!2026` | `/home` |
| Teacher | `teacher.demo@college.edu` | `TeacherDemo!2026` | `/home` |
| Admin | `admin.demo@college.edu` | `AdminDemo!2026` | `/admin` |
| Safeguarding Officer | `safeguarding.demo@college.edu` | `SafeguardDemo!2026` | `/safeguarding` |

## Running Automated Tests

```powershell
.\.venv\Scripts\python.exe -m pytest -v
```
