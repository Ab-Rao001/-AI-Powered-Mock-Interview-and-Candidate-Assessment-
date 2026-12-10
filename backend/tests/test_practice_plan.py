"""Practice plan: weak answers enter a retry queue, retries repeat the original question, mastery removes it."""
from fastapi.testclient import TestClient

import app.main as main
from app.database import Base, SessionLocal, engine
from app.models import AnswerScore, InterviewResponse, Question
from app.services import question_bank
from app.services.seed import seed_roles

client = TestClient(main.app)
FIELDS = ("relevance", "accuracy", "completeness", "communication", "subject_knowledge", "clarity")


def setup_module():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    seed_roles(db)
    question_bank.seed(db)
    db.close()
    question_bank.invalidate()


def register(email):
    reg = client.post("/api/auth/register", json={"full_name": "Plan Tester", "email": email, "password": "password123", "accept_terms": True})
    token = client.post("/api/auth/verify-email", json={"token": reg.json()["verification_token"]}).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def set_score(question_id, value):
    """Fix an answer's scores so the test does not depend on the scoring model."""
    db = SessionLocal()
    response = db.query(InterviewResponse).filter(InterviewResponse.question_id == question_id).one()
    for score in db.query(AnswerScore).filter(AnswerScore.response_id == response.id).all():
        for field in FIELDS:
            setattr(score, field, value)
    db.commit()
    db.close()


def run_interview(headers, interview, answers):
    for question in interview["questions"][:len(answers)]:
        out = client.post(f"/api/interviews/{interview['id']}/answers", headers=headers,
                          json={"question_id": question["id"], "answer_text": answers.pop(0)})
        assert out.status_code == 200, out.text
    done = client.post(f"/api/interviews/{interview['id']}/complete", headers=headers)
    assert done.status_code == 200, done.text
    return done.json()


def test_plan_is_empty_before_any_practice():
    headers = register("plan0@example.com")
    plan = client.get("/api/practice-plan", headers=headers).json()
    assert plan["retry_queue"] == [] and plan["recommendation"] is None and plan["this_week"] == 0
    assert client.post("/api/interviews/retry", headers=headers, json={}).status_code == 400


def test_weak_answers_are_queued_retried_and_cleared_when_mastered():
    headers = register("plan1@example.com")
    other = register("plan2@example.com")
    roles = {r["role_name"]: r for r in client.get("/api/roles", headers=headers).json()}
    interview = client.post("/api/interviews", headers=headers, json={
        "job_role_id": roles["Backend Developer"]["id"], "interview_type": "Technical", "duration_minutes": 15,
        "answer_mode": "text", "question_source": "bank"}).json()
    first, second = interview["questions"][0], interview["questions"][1]
    report = run_interview(headers, interview, ["It depends on the situation.", "I would use indexes, caching and query plans."])
    set_score(first["id"], 30)
    set_score(second["id"], 85)

    content = client.get(f"/api/interviews/reports/{report['report_id']}", headers=headers).json()
    assert {a["question_id"] for a in content["answers"]} >= {first["id"], second["id"]}

    plan = client.get("/api/practice-plan", headers=headers).json()
    assert [q["question_id"] for q in plan["retry_queue"]] == [first["id"]]
    assert plan["retry_queue"][0]["latest_score"] == 30
    assert plan["this_week"] == 1 and plan["streak_days"] == 1
    assert plan["recommendation"]["job_role_id"] == roles["Backend Developer"]["id"]

    # Nobody else can retry this candidate's questions.
    assert client.post("/api/interviews/retry", headers=other, json={"question_ids": [first["id"]]}).status_code == 404

    retry = client.post("/api/interviews/retry", headers=headers, json={}).json()
    assert retry["question_source"] == "retry" and retry["status"] == "In progress"
    assert [q["question_text"] for q in retry["questions"]] == [first["question_text"]]
    assert retry["questions"][0]["parent_question_id"] == first["id"]

    done = run_interview(headers, retry, ["A structured answer with an example and the trade-offs involved."])
    retried = client.get(f"/api/interviews/reports/{done['report_id']}", headers=headers).json()["answers"][0]
    assert retried["previous"]["average"] == 30.0 and retried["previous"]["answer"] == "It depends on the situation."
    set_score(retry["questions"][0]["id"], 82)
    plan = client.get("/api/practice-plan", headers=headers).json()
    assert plan["retry_queue"] == []
    assert plan["improvements"][0] == {"question": first["question_text"], "from": 30.0, "to": 82.0, "attempts": 2}

    # Retrying a retry repeats the original question, not a copy of a copy.
    again = client.post("/api/interviews/retry", headers=headers, json={"question_ids": [retry["questions"][0]["id"]]}).json()
    assert again["questions"][0]["parent_question_id"] == first["id"]


def test_recommendation_raises_difficulty_after_strong_sessions():
    headers = register("plan3@example.com")
    roles = {r["role_name"]: r for r in client.get("/api/roles", headers=headers).json()}
    for _ in range(2):
        interview = client.post("/api/interviews", headers=headers, json={
            "job_role_id": roles["Frontend Developer"]["id"], "interview_type": "Technical", "difficulty": "Intermediate",
            "duration_minutes": 15, "answer_mode": "text", "question_source": "bank"}).json()
        run_interview(headers, interview, ["A detailed and well structured answer."])
        db = SessionLocal()
        from app.models import Assessment
        db.query(Assessment).filter(Assessment.interview_id == interview["id"]).update({"overall_score": 88})
        db.commit()
        db.close()
    plan = client.get("/api/practice-plan", headers=headers).json()
    assert plan["recommendation"]["difficulty"] == "Advanced"
    assert "harder" in plan["recommendation"]["reason"]


def test_question_row_count_is_unchanged_by_reading_the_plan():
    db = SessionLocal()
    before = db.query(Question).count()
    db.close()
    client.get("/api/practice-plan", headers=register("plan4@example.com"))
    db = SessionLocal()
    assert db.query(Question).count() == before
    db.close()
