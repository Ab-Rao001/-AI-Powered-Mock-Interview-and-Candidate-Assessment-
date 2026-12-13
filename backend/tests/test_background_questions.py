"""With an AI model available, an interview starts at once with bank questions and the model writes the rest later."""
from fastapi.testclient import TestClient

import app.main as main
from app.database import Base, SessionLocal, engine
from app.models import Interview
from app.routers import interviews as interviews_router
from app.services import question_bank, questions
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
    reg = client.post("/api/auth/register", json={"full_name": "Writer Tester", "email": email, "password": "password123", "accept_terms": True})
    token = client.post("/api/auth/verify-email", json={"token": reg.json()["verification_token"]}).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


MODEL_QUESTIONS = [
    {"question": "How would you design pagination for a REST endpoint that lists millions of orders?", "topic": "APIs"},
    {"question": "Explain how a database index speeds up a query and what it costs on writes.", "topic": "Databases"},
    {"question": "Walk through how you would find the cause of a memory leak in a long-running service.", "topic": "Debugging"},
    {"question": "What makes a unit test reliable, and how do you keep tests from becoming flaky?", "topic": "Testing"},
    {"question": "Describe how you would roll out a risky change to production safely.", "topic": "Delivery"},
]


def fake_llm(role, interview, resume, syllabus, sources, excerpts, count, news=0, **_kwargs):
    return [{**item, "category": interview.interview_type, "difficulty": interview.difficulty, "points": "",
             "source_title": "", "source_url": "", "method": "ai"} for item in MODEL_QUESTIONS[:count]]


def start(headers, monkeypatch, queued):
    monkeypatch.setattr(interviews_router, "llm_available", lambda task: True)
    monkeypatch.setattr(interviews_router, "write_rest_later", queued.append)
    monkeypatch.setattr(questions, "_from_llm", fake_llm)
    role = client.get("/api/roles", headers=headers).json()[0]
    created = client.post("/api/interviews", headers=headers, json={
        "job_role_id": role["id"], "interview_type": "Technical", "difficulty": "Intermediate", "duration_minutes": 15,
        "answer_mode": "text", "question_source": "role", "start_now": True,
    })
    assert created.status_code == 200, created.text
    return created.json()


def test_interview_starts_with_bank_questions_and_model_adds_the_rest(monkeypatch):
    headers = register("writer@example.com")
    queued = []
    interview = start(headers, monkeypatch, queued)
    assert interview["questions_status"] == "writing"
    assert len(interview["questions"]) == questions.STARTER_QUESTIONS
    assert queued == [interview["id"]]
    starters = [q["question_text"] for q in interview["questions"]]

    questions.write_rest(interview["id"], pace=False)  # all of it (paced writing: tests/test_adaptive.py)
    after = client.get(f"/api/interviews/{interview['id']}", headers=headers).json()
    assert after["questions_status"] == "ready"
    texts = [q["question_text"] for q in after["questions"]]
    assert texts[:2] == starters  # the questions already shown keep their place
    assert len(texts) == questions.question_count(15)
    assert len(set(texts)) == len(texts)
    assert texts[2] == MODEL_QUESTIONS[0]["question"]
    assert [q["order_index"] for q in after["questions"]] == sorted(q["order_index"] for q in after["questions"])


def test_finished_interview_gets_no_late_questions(monkeypatch):
    headers = register("writer-done@example.com")
    queued = []
    interview = start(headers, monkeypatch, queued)
    first = interview["questions"][0]
    client.post(f"/api/interviews/{interview['id']}/answers", headers=headers,
                json={"question_id": first["id"], "answer_text": "An index is a sorted structure that lets the database find rows quickly.", "answer_mode": "text"})
    done = client.post(f"/api/interviews/{interview['id']}/complete", headers=headers)
    assert done.status_code == 200, done.text
    questions.write_rest(interview["id"])
    db = SessionLocal()
    row = db.get(Interview, interview["id"])
    assert row.questions_status == "ready"
    assert len([q for q in row.questions if not q.is_followup]) == questions.STARTER_QUESTIONS
    db.close()


def test_failed_model_still_marks_the_interview_ready(monkeypatch):
    headers = register("writer-fail@example.com")
    queued = []
    interview = start(headers, monkeypatch, queued)

    def broken(*_args, **_kwargs):
        raise RuntimeError("model crashed")

    monkeypatch.setattr(questions, "_from_llm", broken)
    questions.write_rest(interview["id"], pace=False)
    after = client.get(f"/api/interviews/{interview['id']}", headers=headers).json()
    assert after["questions_status"] == "ready"  # the candidate is never left waiting forever
    assert len(after["questions"]) >= questions.STARTER_QUESTIONS


def test_bank_only_interview_is_built_at_once(monkeypatch):
    headers = register("writer-bank@example.com")
    monkeypatch.setattr(interviews_router, "llm_available", lambda task: True)
    role = client.get("/api/roles", headers=headers).json()[0]
    created = client.post("/api/interviews", headers=headers, json={
        "job_role_id": role["id"], "interview_type": "Technical", "duration_minutes": 15, "answer_mode": "text",
        "question_source": "bank", "start_now": True,
    }).json()
    assert created["questions_status"] == "ready"
    assert len(created["questions"]) >= 3


def test_follow_up_does_not_wait_for_a_busy_local_model(monkeypatch):
    from app.models import Question

    def must_not_call(*_args, **_kwargs):
        raise AssertionError("the local model is busy; the follow-up must not queue behind it")

    monkeypatch.setattr(questions, "complete_json", must_not_call)
    monkeypatch.setattr(questions, "local_busy", lambda task: True)
    vague = "I would try some things and see what works."
    q = Question(question_text="How would you speed up a slow query?", reference_points="", category="Technical")
    text = questions.follow_up(q, vague, "Technical")
    assert text is None or len(text) > 8
    with_points = Question(question_text="How would you speed up a slow query?", reference_points="Use an index; read the query plan",
                           category="Technical")
    monkeypatch.setattr(questions.ml, "needs_follow_up", lambda *_args: True)
    worded = questions.follow_up(with_points, vague, "Technical")
    assert worded and len(worded) > 8  # worded from the key points or a template, never by the busy model


def test_local_model_counts_running_requests(monkeypatch):
    from app.services import llm

    monkeypatch.setattr(llm, "_chain", lambda task, personal=None: ["ollama:qwen3:4b"])
    seen = []
    monkeypatch.setattr(llm, "_ollama", lambda *args: seen.append(llm.local_busy("follow_up")) or {"ok": True})
    assert not llm.local_busy("follow_up")
    assert llm.complete_json("s", "u", task="evaluation") == {"ok": True}
    assert seen == [True]  # busy while a request runs
    assert not llm.local_busy("follow_up")  # and free again afterwards
    monkeypatch.setattr(llm, "_chain", lambda task, personal=None: ["groq", "ollama:qwen3:4b"])
    assert not llm.local_busy("follow_up")  # cloud providers do not queue
