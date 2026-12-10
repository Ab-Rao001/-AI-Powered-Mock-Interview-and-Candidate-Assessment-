"""Administration: access control, account management, roles, the editable question bank, and the audit log."""
from fastapi.testclient import TestClient

import app.main as main
from app.database import Base, SessionLocal, engine
from app.models import BankQuestion, User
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


def register(email, admin=False):
    reg = client.post("/api/auth/register", json={"full_name": "Admin Tester", "email": email, "password": "password123", "accept_terms": True})
    token = client.post("/api/auth/verify-email", json={"token": reg.json()["verification_token"]}).json()["access_token"]
    if admin:
        db = SessionLocal()
        db.query(User).filter(User.email == email).update({"is_admin": True})
        db.commit()
        db.close()
    return {"Authorization": f"Bearer {token}"}


def test_admin_routes_require_an_administrator():
    candidate = register("candidate1@example.com")
    for path in ("/api/admin/overview", "/api/admin/users", "/api/admin/roles", "/api/admin/questions", "/api/admin/audit"):
        assert client.get(path).status_code == 401
        assert client.get(path, headers=candidate).status_code == 403
    me = client.get("/api/auth/me", headers=candidate).json()
    assert me["is_admin"] is False


def test_overview_counts_platform_activity():
    admin = register("admin1@example.com", admin=True)
    body = client.get("/api/admin/overview", headers=admin).json()
    assert body["users"]["total"] >= 2 and body["users"]["admins"] >= 1
    assert len(body["daily"]) == 14 and {"interviews", "signups"} <= set(body["daily"][0])


def test_disabling_an_account_signs_it_out_and_blocks_sign_in():
    admin = register("admin2@example.com", admin=True)
    victim = register("candidate2@example.com")
    victim_id = client.get("/api/auth/me", headers=victim).json()["id"]
    assert client.patch(f"/api/admin/users/{victim_id}", headers=admin, json={"disabled": True}).status_code == 200
    assert client.get("/api/auth/me", headers=victim).status_code == 401  # old token revoked
    login = client.post("/api/auth/login", json={"email": "candidate2@example.com", "password": "password123"})
    assert login.status_code == 403 and "disabled" in login.json()["detail"]
    client.patch(f"/api/admin/users/{victim_id}", headers=admin, json={"disabled": False})
    assert client.post("/api/auth/login", json={"email": "candidate2@example.com", "password": "password123"}).status_code == 200
    events = client.get("/api/admin/audit", headers=admin).json()["events"]
    assert [e["detail"].get("disabled") for e in events if e["target_id"] == victim_id][:2] == [False, True]


def test_admins_cannot_lock_themselves_out():
    admin = register("admin3@example.com", admin=True)
    me = client.get("/api/auth/me", headers=admin).json()["id"]
    assert client.patch(f"/api/admin/users/{me}", headers=admin, json={"is_admin": False}).status_code == 400
    assert client.patch(f"/api/admin/users/{me}", headers=admin, json={"disabled": True}).status_code == 400


def test_user_search_never_exposes_secrets():
    admin = register("admin4@example.com", admin=True)
    found = client.get("/api/admin/users", headers=admin, params={"q": "admin4"}).json()
    assert found["total"] == 1
    assert not {"password_hash", "token_version", "professional_summary"} & set(found["users"][0])


def test_roles_can_be_added_edited_and_retired():
    admin = register("admin5@example.com", admin=True)
    candidate = register("candidate5@example.com")
    role = {"role_name": "Cloud Engineer", "category": "technical", "description": "Runs cloud infrastructure.",
            "requirements": "AWS, Linux, networking, Terraform", "coding_role": False}
    created = client.post("/api/admin/roles", headers=admin, json=role)
    assert created.status_code == 200
    assert client.post("/api/admin/roles", headers=admin, json={**role, "role_name": "cloud engineer"}).status_code == 409
    assert client.post("/api/admin/roles", headers=admin, json={**role, "category": "sports"}).status_code == 422
    role_id = created.json()["id"]
    assert any(r["id"] == role_id for r in client.get("/api/roles", headers=candidate).json())
    client.patch(f"/api/admin/roles/{role_id}", headers=admin, json={**role, "active": False})
    assert not any(r["id"] == role_id for r in client.get("/api/roles", headers=candidate).json())
    started = client.post("/api/interviews", headers=candidate, json={"job_role_id": role_id, "interview_type": "Technical",
                                                                        "duration_minutes": 15, "answer_mode": "text", "question_source": "bank"})
    assert started.status_code == 400  # retired roles are not offered for new practice
    actions = [e["action"] for e in client.get("/api/admin/audit", headers=admin).json()["events"]]
    assert "role.create" in actions and "role.update" in actions


def test_question_bank_edits_reach_new_interviews():
    admin = register("admin6@example.com", admin=True)
    candidate = register("candidate6@example.com")
    roles = {r["role_name"]: r for r in client.get("/api/roles", headers=candidate).json()}
    text = "Explain how you would roll back a failed database migration in production without losing data."
    added = client.post("/api/admin/questions", headers=admin, json={
        "question": text, "category": "Technical", "difficulty": "Intermediate", "topic": "Migrations",
        "points": "backup first; reversible migrations; test the rollback", "roles": ["Database Administrator"]})
    assert added.status_code == 200, added.text
    assert client.post("/api/admin/questions", headers=admin, json={**added.json(), "roles": ["Astronaut"]}).status_code == 400
    # Only that question is active for the role, so the bank must use it.
    db = SessionLocal()
    for row in db.query(BankQuestion).filter(BankQuestion.id != added.json()["id"]).all():
        row.active = False
    db.commit()
    db.close()
    question_bank.invalidate()
    interview = client.post("/api/interviews", headers=candidate, json={
        "job_role_id": roles["Database Administrator"]["id"], "interview_type": "Technical", "duration_minutes": 15,
        "answer_mode": "text", "question_source": "bank"}).json()
    assert any(q["question_text"] == text for q in interview["questions"])
    question_id = added.json()["id"]
    client.patch(f"/api/admin/questions/{question_id}", headers=admin, json={**added.json(), "active": False})
    assert not next(q for q in client.get("/api/admin/questions", headers=admin).json() if q["id"] == question_id)["active"]
    db = SessionLocal()
    db.query(BankQuestion).update({"active": True})
    db.commit()
    db.close()
    question_bank.invalidate()


def test_slow_requests_report_live_progress_to_their_owner_only():
    owner = register("progress1@example.com")
    other = register("progress2@example.com")
    roles = {r["role_name"]: r for r in client.get("/api/roles", headers=owner).json()}
    progress_id = "test-progress-0001"
    made = client.post("/api/interviews", headers={**owner, "X-Progress-Id": progress_id}, json={
        "job_role_id": roles["Database Administrator"]["id"], "interview_type": "Technical", "duration_minutes": 15,
        "answer_mode": "text", "question_source": "bank"})
    assert made.status_code == 200
    state = client.get(f"/api/progress/{progress_id}", headers=owner).json()
    labels = [s["label"] for s in state["steps"]]
    assert state["done"] and not state["failed"]
    assert labels[0] == "Checking your choices" and "Adding questions from the curated bank" in labels and labels[-1] == "Saving your interview"
    assert all(s["status"] == "done" for s in state["steps"])
    assert client.get(f"/api/progress/{progress_id}", headers=other).status_code == 404
    # Ending an interview with answers scores it under progress too (cancel -> complete).
    interview = made.json()
    question = interview["questions"][0]
    answered = client.post(f"/api/interviews/{interview['id']}/answers", headers=owner, json={
        "question_id": question["id"], "answer_text": "I would add a composite index and check the query plan before and after."})
    assert answered.status_code == 200, answered.text
    ended = client.post(f"/api/interviews/{interview['id']}/cancel", headers={**owner, "X-Progress-Id": "test-progress-0002"})
    assert ended.status_code == 200 and ended.json().get("report_id")
    steps = [s["label"] for s in client.get("/api/progress/test-progress-0002", headers=owner).json()["steps"]]
    assert steps[0] == "Scoring your answers" and "Writing the PDF report" in steps


def test_failed_requests_mark_the_running_step_failed():
    owner = register("progress3@example.com")
    bad = client.post("/api/interviews", headers={**owner, "X-Progress-Id": "test-progress-0003"}, json={
        "job_role_id": "missing", "interview_type": "Technical", "duration_minutes": 15, "answer_mode": "text"})
    assert bad.status_code == 400
    state = client.get("/api/progress/test-progress-0003", headers=owner).json()
    assert state["failed"] and state["steps"][-1]["status"] == "failed"
