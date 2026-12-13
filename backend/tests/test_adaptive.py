"""Adaptive difficulty: the model writes the remaining questions a block at a time, aimed at the answer scores."""
import json
from types import SimpleNamespace

from fastapi.testclient import TestClient

import app.main as main
from app.database import Base, SessionLocal, engine
from app.models import Interview
from app.routers import interviews as interviews_router
from app.services import adaptive, levels, panel, question_bank, questions, reports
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


def register(email):
    reg = client.post("/api/auth/register", json={"full_name": "Adaptive Tester", "email": email, "password": "password123", "accept_terms": True})
    token = client.post("/api/auth/verify-email", json={"token": reg.json()["verification_token"]}).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_the_rule_steps_one_level_from_recent_scores():
    assert adaptive.target("Intermediate", []) == ("Intermediate", None)
    assert adaptive.target("Intermediate", [95]) == ("Advanced", 95.0)  # a short interview reacts to one answer
    assert adaptive.target("Intermediate", [80, 90]) == ("Advanced", 85.0)
    assert adaptive.target("Intermediate", [30, 40]) == ("Beginner", 35.0)
    assert adaptive.target("Intermediate", [60, 70]) == ("Intermediate", 65.0)
    assert adaptive.target("Advanced", [90, 95]) == ("Advanced", 92.5)  # never past the top
    assert adaptive.target("Beginner", [10, 20]) == ("Beginner", 15.0)
    assert adaptive.target("Intermediate", [20, 20, 90, 90, 90]) == ("Advanced", 90.0)  # the last three count
    assert adaptive.reason("Intermediate", "Advanced", 85.0).startswith("Adjusted for this candidate")
    assert adaptive.reason("Intermediate", "Intermediate", 65.0) == ""


def test_the_report_explains_each_change():
    interview = SimpleNamespace(difficulty="Intermediate", difficulty_trail="[]")
    adaptive.record(interview, answered=2, average=85.0, chosen="Advanced")
    adaptive.record(interview, answered=3, average=88.0, chosen="Advanced")  # no change: not recorded again
    lines = adaptive.describe(adaptive.summary(interview))
    assert lines[0] == "After 2 answers averaging 85/100, the questions moved from Intermediate to Advanced."
    assert "try Advanced next time" in lines[-1]
    steady = SimpleNamespace(difficulty="Intermediate", difficulty_trail="[]")
    adaptive.record(steady, answered=2, average=62.0, chosen="Intermediate")
    assert adaptive.describe(adaptive.summary(steady)) == ["Your answers averaged 62/100, so the questions stayed at your chosen Intermediate level."]
    assert adaptive.describe(adaptive.summary(SimpleNamespace(difficulty="Beginner", difficulty_trail="[]"))) == []


class Writer:
    """Stands in for the model: records the difficulty it was asked for and writes distinct questions."""

    def __init__(self):
        self.calls = []

    def __call__(self, role, interview, resume, syllabus, sources, excerpts, count, news=0, **_kwargs):
        target = questions.difficulty_of(interview)
        self.calls.append({"difficulty": target, "reason": getattr(interview, "target_reason", "")})
        n = len(self.calls)
        subjects = ["database indexing", "cache invalidation", "API versioning", "memory leaks", "deployment rollbacks",
                    "message queues", "rate limiting", "schema migrations", "flaky tests", "load balancing"]
        return [{"question": f"Model question: how would you handle {subjects[(n + i) % len(subjects)]} in a real project you own?",
                 "topic": f"Topic {n}.{i}", "category": interview.interview_type, "difficulty": target, "points": "",
                 "source_title": "", "source_url": "", "method": "ai"} for i in range(count)]


def answer(headers, interview_id, question_id):
    done = client.post(f"/api/interviews/{interview_id}/answers", headers=headers, json={
        "question_id": question_id, "answer_mode": "text",
        "answer_text": "I would profile it first, find the slow part with real measurements, fix that, and confirm the gain with a test.",
    })
    assert done.status_code == 200, done.text


def next_open(headers, interview_id):
    data = client.get(f"/api/interviews/{interview_id}", headers=headers).json()
    return data, next((q for q in data["questions"] if not q["response"]), None)


def test_strong_answers_bring_harder_questions_and_the_report_says_so(monkeypatch):
    headers = register("adaptive@example.com")
    writer, queued = Writer(), []
    monkeypatch.setattr(interviews_router, "llm_available", lambda task: True)
    monkeypatch.setattr(interviews_router, "write_rest_later", queued.append)
    monkeypatch.setattr(questions, "_from_llm", writer)
    monkeypatch.setattr(questions.ml, "needs_follow_up", lambda *_args: False)
    monkeypatch.setattr(questions, "follow_up", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(interviews_router, "follow_up", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(reports, "background_score", lambda question, timeout=0: 90.0)  # every answer scores well
    role = next(r["id"] for r in client.get("/api/roles", headers=headers).json() if r["role_name"] == "Software Engineer")
    interview = client.post("/api/interviews", headers=headers, json={
        "job_role_id": role, "interview_type": "Technical", "difficulty": "Intermediate", "duration_minutes": 40,
        "answer_mode": "text", "question_source": "role", "start_now": True,
    }).json()
    iid = interview["id"]
    assert interview["questions_status"] == "writing" and len(interview["questions"]) == questions.STARTER_QUESTIONS

    questions.write_rest(iid)
    assert writer.calls == []  # two questions are waiting: nothing is written ahead of the answers
    for _ in range(12):
        data, current = next_open(headers, iid)
        if current is None and data["questions_status"] == "ready":
            break
        assert current is not None, "the candidate was left without a question"
        before = len(queued)
        answer(headers, iid, current["id"])
        data = client.get(f"/api/interviews/{iid}", headers=headers).json()
        if data["questions_status"] == "writing":
            assert len(queued) == before + 1  # each answer queues the next question
        questions.write_rest(iid)

    data = client.get(f"/api/interviews/{iid}", headers=headers).json()
    assert data["questions_status"] == "ready"
    topics = [q["topic"] for q in data["questions"]]
    assert topics[0] == levels.OPENING_TOPIC and topics[-2:] == [levels.CLOSING_TOPIC, levels.ASK_TOPIC]
    assert len([q for q in data["questions"] if not q["is_followup"]]) == questions.question_count(40) + 1, (writer.calls, [q["question_text"][:40] for q in data["questions"]])
    # The first questions were written before two answers were scored; later ones aimed higher, and the model was told why.
    assert writer.calls[0]["difficulty"] == "Intermediate" and writer.calls[0]["reason"] == ""
    assert writer.calls[-1]["difficulty"] == "Advanced" and "harder" in writer.calls[-1]["reason"]
    written = [q for q in data["questions"] if q["question_text"].startswith("Model question")]
    assert written[-1]["difficulty"] == "Advanced"
    db = SessionLocal()
    trail = json.loads(db.get(Interview, iid).difficulty_trail)
    db.close()
    assert trail and trail[-1]["target"] == "Advanced" and trail[-1]["average"] == 90.0

    done = client.post(f"/api/interviews/{iid}/complete", headers=headers)
    assert done.status_code == 200, done.text
    report = client.get(f"/api/interviews/reports/{done.json()['report_id']}", headers=headers).json()
    content = report.get("content") or report
    assert any("from Intermediate to Advanced" in line for line in content["adaptive"])
    assert client.get(f"/api/interviews/reports/{done.json()['report_id']}/pdf", headers=headers).status_code == 200


def test_a_panel_is_written_a_block_ahead(monkeypatch):
    headers = register("adaptive-panel@example.com")
    writer = Writer()
    monkeypatch.setattr(interviews_router, "llm_available", lambda task: True)
    monkeypatch.setattr(interviews_router, "write_rest_later", lambda _id: None)
    monkeypatch.setattr(questions, "_from_llm", writer)
    role = next(r["id"] for r in client.get("/api/roles", headers=headers).json() if r["role_name"] == "Civil Services (CSS/PMS)")
    interview = client.post("/api/interviews", headers=headers, json={
        "job_role_id": role, "interview_type": "Situational judgment", "difficulty": "Intermediate", "duration_minutes": 40,
        "answer_mode": "text", "question_source": "role", "start_now": True, "interview_format": "panel",
    }).json()
    questions.write_rest(interview["id"])
    data = client.get(f"/api/interviews/{interview['id']}", headers=headers).json()
    waiting = [q for q in data["questions"] if not q["response"]]
    assert data["questions_status"] == "writing"  # more is written as the candidate answers
    assert questions.PANEL_AHEAD <= len(waiting) < panel.question_count(40)


def test_without_a_background_score_the_fast_estimate_decides(monkeypatch):
    from app.services import assessment

    monkeypatch.setattr(reports, "background_score", lambda question, timeout=0: None)  # the LLM is still scoring
    monkeypatch.setattr(assessment, "quick_score", lambda question, answer, category: 30.0)
    answered = SimpleNamespace(is_followup=False, topic="APIs", order_index=1, response=SimpleNamespace(answer_text="Not sure."))
    opening = SimpleNamespace(is_followup=False, topic=levels.OPENING_TOPIC, order_index=0, response=SimpleNamespace(answer_text="Hi."))
    interview = SimpleNamespace(difficulty="Intermediate", difficulty_trail="[]", interview_type="Technical",
                                questions=[opening, answered])
    questions._aim(interview)
    assert interview.target_difficulty == "Beginner" and "easier" in interview.target_reason
    assert json.loads(interview.difficulty_trail) == [{"after": 1, "average": 30.0, "target": "Beginner"}]
