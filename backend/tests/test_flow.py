from pathlib import Path

from fastapi.testclient import TestClient

import app.main as main
from app.config import STORAGE_DIR, settings
from app.database import Base, engine


def setup_module():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    from app.database import SessionLocal
    from app.services.seed import seed_roles

    db = SessionLocal()
    seed_roles(db)
    db.close()


client = TestClient(main.app)


def auth_headers(email="areeba@example.com", name="Areeba Khan"):
    reg = client.post(
        "/api/auth/register",
        json={"full_name": name, "email": email, "password": "password123"},
    )
    assert reg.status_code == 200, reg.text
    token = reg.json()["verification_token"]
    verified = client.post("/api/auth/verify-email", json={"token": token})
    assert verified.status_code == 200, verified.text
    return {"Authorization": f"Bearer {verified.json()['access_token']}"}


def test_health():
    assert client.get("/api/health").json()["status"] == "ok"


def test_register_duplicate_and_login_lock_path():
    headers = auth_headers()
    me = client.get("/api/auth/me", headers=headers)
    assert me.status_code == 200
    assert me.json()["full_name"] == "Areeba Khan"
    for _ in range(5):
        bad = client.post("/api/auth/login", json={"email": "areeba@example.com", "password": "wrong-password"})
        assert bad.status_code == 401
    locked = client.post("/api/auth/login", json={"email": "areeba@example.com", "password": "password123"})
    assert locked.status_code == 429
    dup = client.post(
        "/api/auth/register",
        json={"full_name": "Areeba Khan", "email": "areeba@example.com", "password": "password123"},
    )
    # Duplicate sign-up looks identical to a new one (no account enumeration) but issues no token.
    assert dup.status_code == 200
    assert "verification_token" not in dup.json()


def test_resume_interview_report(tmp_path, monkeypatch):
    headers = auth_headers("eiman@example.com", "Eiman Ali")
    with monkeypatch.context() as patch:
        patch.setattr(settings, "max_upload_bytes", 3)
        oversized = client.post(
            "/api/syllabi",
            headers=headers,
            data={"title": "Too large"},
            files={"file": ("oversized.txt", b"exceeds-limit", "text/plain")},
        )
    assert oversized.status_code == 413
    roles = client.get("/api/roles", headers=headers).json()
    role = next(r for r in roles if r["role_name"] == "Frontend Developer")
    cv = tmp_path / "cv.txt"
    # resumes accept pdf/docx only; build a tiny docx
    from docx import Document

    doc = Document()
    doc.add_heading("Experience", level=1)
    doc.add_paragraph("Frontend Developer intern. Built React interfaces with JavaScript, CSS, HTML, and Git.")
    doc.add_heading("Education", level=1)
    doc.add_paragraph("BS Computer Science, COMSATS University.")
    doc.add_heading("Skills", level=1)
    doc.add_paragraph("JavaScript, React, CSS, HTML, Git")
    doc.add_heading("Projects", level=1)
    doc.add_paragraph("Dashboard project using React.")
    path = tmp_path / "cv.docx"
    doc.save(path)
    with path.open("rb") as handle:
        uploaded = client.post("/api/resumes", headers=headers, files={"file": ("cv.docx", handle, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")})
    assert uploaded.status_code == 200, uploaded.text
    resume_id = uploaded.json()["id"]
    inbox = client.get("/api/notifications", headers=headers)
    assert inbox.status_code == 200
    uploaded_notice = next(item for item in inbox.json() if "finished processing" in item["message"])
    assert client.post(f"/api/notifications/{uploaded_notice['id']}/read", headers=headers).json()["ok"]
    other_user = auth_headers("other-candidate@example.com", "Other Candidate")
    assert client.delete(f"/api/resumes/{resume_id}", headers=other_user).status_code == 404
    cross_user_interview = client.post(
        "/api/interviews",
        headers=other_user,
        json={"job_role_id": role["id"], "interview_type": "Technical", "resume_id": resume_id},
    )
    assert cross_user_interview.status_code == 400
    analyzed = client.post(f"/api/resumes/{resume_id}/analyze", headers=headers, data={"job_role_id": role["id"]})
    assert analyzed.status_code == 200, analyzed.text
    assert "match_score" in analyzed.json()["analysis"]

    study = Document()
    study.add_heading("React State", level=1)
    study.add_paragraph("State is data that changes over time. Props are passed in by a parent component.")
    study_path = tmp_path / "syllabus.docx"
    study.save(study_path)
    with study_path.open("rb") as handle:
        syl = client.post(
            "/api/syllabi",
            headers=headers,
            data={"title": "Web syllabus"},
            files={"file": ("syllabus.docx", handle, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
        )
    assert syl.status_code == 200, syl.text

    research = client.post(f"/api/roles/{role['id']}/research", headers=headers)
    assert research.status_code == 200, research.text
    assert research.json()["sources"]

    created = client.post(
        "/api/interviews",
        headers=headers,
        json={
            "job_role_id": role["id"],
            "interview_type": "Technical",
            "difficulty": "Intermediate",
            "duration_minutes": 15,
            "answer_mode": "text",
            "question_source": "mixed",
            "resume_id": resume_id,
            "syllabus_id": syl.json()["id"],
            "selected_topics": syl.json()["topics"][:2],
            "start_now": True,
        },
    )
    assert created.status_code == 200, created.text
    interview = created.json()
    assert interview["questions"]
    video_request = client.post(
        "/api/interviews",
        headers=headers,
        json={"job_role_id": role["id"], "interview_type": "Technical", "answer_mode": "video"},
    )
    assert video_request.status_code == 400
    assert client.post(f"/api/interviews/{interview['id']}/delivery", headers=headers, json={}).status_code == 501
    first = interview["questions"][0]
    voice_without_consent = client.post(
        f"/api/interviews/{interview['id']}/answers",
        headers=headers,
        json={"question_id": first["id"], "answer_text": "This should be denied", "answer_mode": "voice"},
    )
    assert voice_without_consent.status_code == 403
    answer = client.post(
        f"/api/interviews/{interview['id']}/answers",
        headers=headers,
        json={
            "question_id": first["id"],
            "answer_text": "I would measure the page first, then reduce image size, split JavaScript, and cache static assets. On a React page I lifted state and cut render time by 30 percent.",
            "answer_mode": "text",
            "duration_seconds": 40,
        },
    )
    assert answer.status_code == 200, answer.text
    done = client.post(f"/api/interviews/{interview['id']}/complete", headers=headers)
    assert done.status_code == 200, done.text
    report = client.get(f"/api/interviews/reports/{done.json()['report_id']}", headers=headers)
    assert report.status_code == 200
    assert report.json()["overall_score"] > 0
    assert client.get(f"/api/interviews/{interview['id']}", headers=other_user).status_code == 404
    assert client.get(f"/api/interviews/reports/{done.json()['report_id']}", headers=other_user).status_code == 404
    pdf = client.get(f"/api/interviews/reports/{done.json()['report_id']}/pdf", headers=headers)
    assert pdf.status_code == 200
    assert pdf.headers["content-type"] == "application/pdf"
    dash = client.get("/api/dashboard", headers=headers)
    assert dash.status_code == 200
    assert dash.json()["completed"] >= 1
    assert STORAGE_DIR.exists()


def test_support_message_validation_and_submission():
    headers = auth_headers("support-candidate@example.com", "Support Candidate")
    invalid = client.post("/api/support", headers=headers, json={"subject": "   ", "body": "          "})
    assert invalid.status_code == 422
    response = client.post(
        "/api/support",
        headers=headers,
        json={"subject": "Question about reports", "body": "How can I export my report?"},
    )
    assert response.status_code == 200
    assert response.json()["message"] == "Message saved with your account email for follow-up."


def test_upload_type_uses_file_contents_and_rejects_malformed_documents():
    headers = auth_headers("upload-types@example.com", "Upload Types")
    fake_pdf = client.post("/api/resumes", headers=headers, files={"file": ("cv.pdf", b"not a PDF", "application/pdf")})
    fake_docx = client.post("/api/syllabi", headers=headers, files={"file": ("notes.docx", b"not a DOCX", "application/vnd.openxmlformats-officedocument.wordprocessingml.document")})
    invalid_text = client.post("/api/syllabi", headers=headers, files={"file": ("notes.txt", b"\xff\xfe\xfa" * 20, "text/plain")})
    assert fake_pdf.status_code == 400
    assert fake_docx.status_code == 400
    assert invalid_text.status_code == 400
