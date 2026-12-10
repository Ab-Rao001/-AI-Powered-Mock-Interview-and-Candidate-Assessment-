"""Regression tests for the audit fixes: document deletion, token revocation, migrations."""
import io
import tempfile
from pathlib import Path

from docx import Document
from fastapi.testclient import TestClient

import app.main as main
from app.database import Base, engine

client = TestClient(main.app)


def setup_module():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    from app.database import SessionLocal
    from app.services.seed import seed_roles

    db = SessionLocal()
    seed_roles(db)
    db.close()


def register(email: str, name: str = "Test Candidate") -> dict:
    reg = client.post("/api/auth/register", json={"full_name": name, "email": email, "password": "password123", "accept_terms": True})
    assert reg.status_code == 200, reg.text
    verified = client.post("/api/auth/verify-email", json={"token": reg.json()["verification_token"]})
    return {"Authorization": f"Bearer {verified.json()['access_token']}"}


def docx_bytes(*paragraphs: str) -> bytes:
    doc = Document()
    for text in paragraphs:
        doc.add_paragraph(text)
    buffer = io.BytesIO()
    doc.save(buffer)
    return buffer.getvalue()


CV = docx_bytes(
    "Experience", "Backend developer intern building Python FastAPI services with PostgreSQL and Git.",
    "Education", "BS Software Engineering, NUST.", "Skills", "Python, SQL, PostgreSQL, Git, testing",
)
SYLLABUS = b"DATABASE SYSTEMS:\nNormalization reduces redundancy in relational tables.\nINDEXING:\nIndexes speed up lookups on frequently filtered columns.\n"


def test_documents_used_by_an_interview_can_be_deleted():
    headers = register("delete-check@example.com")
    role = next(r for r in client.get("/api/roles", headers=headers).json() if r["role_name"] == "Backend Developer")
    cv = client.post("/api/resumes", headers=headers, files={"file": ("cv.docx", CV, "application/octet-stream")})
    assert cv.status_code == 200, cv.text
    study = client.post("/api/syllabi", headers=headers, data={"title": "DB"}, files={"file": ("db.txt", SYLLABUS, "text/plain")})
    assert study.status_code == 200, study.text
    interview = client.post(
        "/api/interviews",
        headers=headers,
        json={
            "job_role_id": role["id"], "interview_type": "Technical", "duration_minutes": 15, "answer_mode": "text",
            "question_source": "mixed", "resume_id": cv.json()["id"], "syllabus_id": study.json()["id"],
        },
    )
    assert interview.status_code == 200, interview.text

    assert client.delete(f"/api/resumes/{cv.json()['id']}", headers=headers).status_code == 200
    assert client.delete(f"/api/syllabi/{study.json()['id']}", headers=headers).status_code == 200
    kept = client.get(f"/api/interviews/{interview.json()['id']}", headers=headers).json()
    assert kept["resume_id"] is None and kept["syllabus_id"] is None
    assert kept["questions"], "past interview questions must survive document deletion"


def test_password_change_revokes_other_sessions():
    headers = register("rotate@example.com")
    changed = client.post(
        "/api/profile/password", headers=headers, json={"current_password": "password123", "new_password": "a-new-password"}
    )
    assert changed.status_code == 200
    assert client.get("/api/auth/me", headers=headers).status_code == 401
    fresh = {"Authorization": f"Bearer {changed.json()['access_token']}"}
    assert client.get("/api/auth/me", headers=fresh).status_code == 200


def test_duplicate_registration_does_not_reveal_account():
    register("taken@example.com")
    new = client.post("/api/auth/register", json={"full_name": "Someone", "email": "fresh@example.com", "password": "password123", "accept_terms": True})
    dup = client.post("/api/auth/register", json={"full_name": "Someone", "email": "taken@example.com", "password": "password123", "accept_terms": True})
    assert new.json()["message"] == dup.json()["message"]
    assert "verification_token" not in dup.json()


def test_interview_rejects_unknown_inputs_and_past_schedule():
    headers = register("validate@example.com")
    role = client.get("/api/roles", headers=headers).json()[0]
    base = {"job_role_id": role["id"], "interview_type": "Technical", "duration_minutes": 15, "answer_mode": "text"}
    assert client.post("/api/interviews", headers=headers, json={**base, "question_source": "web"}).status_code == 400
    assert client.post("/api/interviews", headers=headers, json={**base, "coding_language": "COBOL"}).status_code == 400
    past = client.post("/api/interviews", headers=headers, json={**base, "start_now": False, "scheduled_at": "2020-01-01T10:00:00Z"})
    assert past.status_code == 400


def test_profile_rejects_unknown_role_and_long_text():
    headers = register("profile-check@example.com")
    assert client.patch("/api/profile", headers=headers, json={"target_role_id": "not-a-role"}).status_code == 400
    assert client.patch("/api/profile", headers=headers, json={"professional_summary": "x" * 5000}).status_code == 422


def test_migrations_match_models():
    """Applying every Alembic revision to an empty database must produce exactly the models' schema."""
    from alembic import command
    from alembic.autogenerate import compare_metadata
    from alembic.config import Config
    from alembic.migration import MigrationContext
    from sqlalchemy import create_engine

    root = Path(__file__).resolve().parents[2]
    folder = tempfile.mkdtemp(prefix="interviewai-migrate-")
    url = f"sqlite:///{Path(folder, 'm.db').as_posix()}"
    config = Config(str(root / "alembic.ini"))
    config.set_main_option("script_location", str(root / "backend" / "migrations"))
    # env.py reads the URL from app.database.engine; point a fresh engine at the temp file instead.
    import app.database as database

    original = database.engine
    database.engine = create_engine(url)
    try:
        command.upgrade(config, "head")
        with database.engine.connect() as connection:
            diff = compare_metadata(MigrationContext.configure(connection, opts={"compare_type": True}), Base.metadata)
    finally:
        database.engine.dispose()
        database.engine = original
    assert diff == [], diff


def test_timestamps_are_serialised_with_utc_offset():
    """SQLite drops tzinfo; without an offset, browsers show times shifted by the local UTC offset."""
    headers = register("clock@example.com")
    created_at = client.get("/api/auth/me", headers=headers).json()["created_at"]
    assert created_at.endswith("+00:00"), created_at
