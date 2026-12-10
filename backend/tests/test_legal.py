"""Terms acceptance at sign-up and after an update, the public legal facts, and the full data export."""
from fastapi.testclient import TestClient

import app.main as main
from app.database import Base, SessionLocal, engine
from app.legal import TERMS_VERSION
from app.models import User
from app.services import question_bank
from app.services.seed import seed_roles

client = TestClient(main.app)


def setup_module():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    seed_roles(db)
    question_bank.seed(db)
    db.close()
    question_bank.invalidate()


def register(email, accept=True):
    return client.post("/api/auth/register", json={"full_name": "Legal Tester", "email": email, "password": "password123", "accept_terms": accept})


def signed_in(email):
    token = client.post("/api/auth/verify-email", json={"token": register(email).json()["verification_token"]}).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_sign_up_requires_accepting_the_terms():
    refused = register("no-terms@example.com", accept=False)
    assert refused.status_code == 400
    assert "Terms" in refused.json()["detail"]
    db = SessionLocal()
    assert db.query(User).filter(User.email == "no-terms@example.com").first() is None
    db.close()
    headers = signed_in("terms@example.com")
    me = client.get("/api/auth/me", headers=headers).json()
    assert me["terms_accepted"] is True
    db = SessionLocal()
    user = db.query(User).filter(User.email == "terms@example.com").one()
    assert user.terms_version == TERMS_VERSION and user.terms_accepted_at is not None
    db.close()


def test_accounts_on_an_older_version_are_asked_again():
    headers = signed_in("old-terms@example.com")
    db = SessionLocal()
    user = db.query(User).filter(User.email == "old-terms@example.com").one()
    user.terms_version = ""  # an account created before terms were recorded
    db.commit()
    db.close()
    assert client.get("/api/auth/me", headers=headers).json()["terms_accepted"] is False
    assert client.post("/api/auth/accept-terms").status_code == 401
    accepted = client.post("/api/auth/accept-terms", headers=headers)
    assert accepted.status_code == 200 and accepted.json()["terms_accepted"] is True


def test_legal_facts_are_public_and_describe_the_configuration():
    facts = client.get("/api/auth/legal").json()
    assert facts["terms_version"] == TERMS_VERSION
    assert facts["cloud_ai"] == []  # tests run without Gemini/OpenAI keys, so no answer leaves the server
    assert {"operator_name", "contact_email", "backup_retention_days", "max_upload_mb"} <= facts.keys()


def test_export_contains_answers_and_scores():
    headers = signed_in("export@example.com")
    role = client.get("/api/roles", headers=headers).json()[0]
    interview = client.post("/api/interviews", headers=headers, json={
        "job_role_id": role["id"], "interview_type": "Technical", "duration_minutes": 15, "answer_mode": "text",
        "question_source": "bank", "start_now": True,
    }).json()
    first = interview["questions"][0]
    answer = "I would profile the service, compare heap snapshots over time and look for objects that are never released."
    client.post(f"/api/interviews/{interview['id']}/answers", headers=headers,
                json={"question_id": first["id"], "answer_text": answer, "answer_mode": "text"})
    assert client.post(f"/api/interviews/{interview['id']}/complete", headers=headers).status_code == 200
    data = client.get("/api/profile/export", headers=headers).json()
    assert data["profile"]["email"] == "export@example.com"
    assert data["profile"]["terms_version"] == TERMS_VERSION
    exported = data["interviews"][0]
    answered = [q for q in exported["questions"] if q["answer"]]
    assert answered[0]["answer"]["text"] == answer
    assert answered[0]["answer"]["scores"], "the export includes how each answer was scored"
    assert exported["assessment"]["overall_score"] is not None
    assert "password_hash" not in str(data)


def test_email_counts_as_configured_only_with_a_password(monkeypatch):
    from app.config import settings
    from app.legal import legal_facts
    from app.services import mail

    monkeypatch.setattr(settings, "smtp_host", "smtp.gmail.com")
    monkeypatch.setattr(settings, "smtp_user", "owner@example.com")
    monkeypatch.setattr(settings, "smtp_password", "")
    assert not mail.configured()
    assert legal_facts()["email"] is False  # the policy must not promise emails that cannot be sent
    assert mail.send_email("someone@example.com", "s", "b") is False
    monkeypatch.setattr(settings, "smtp_password", "app-password")
    assert mail.configured() and legal_facts()["email"] is True
