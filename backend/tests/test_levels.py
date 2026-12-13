"""A real interview for every experience level: the level shapes the opening, the closing and the question writer's
brief; a job interview ends with the candidate's own questions, which are coached and not scored."""
from types import SimpleNamespace

from fastapi.testclient import TestClient

import app.main as main
from app.database import Base, SessionLocal, engine
from app.routers import interviews as interviews_router
from app.services import levels, question_bank, questions
from app.services.seed import seed_roles

client = TestClient(main.app)
ENGINEER = SimpleNamespace(role_name="Software Engineer", category="technology", requirements="APIs, databases")
CSS = SimpleNamespace(role_name="Civil Services (CSS/PMS)", category="government", requirements="governance")


def setup_module():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    seed_roles(db)
    question_bank.seed(db)
    db.close()
    question_bank.invalidate()


def register(email, level=None):
    reg = client.post("/api/auth/register", json={"full_name": "Level Tester", "email": email, "password": "password123", "accept_terms": True})
    token = client.post("/api/auth/verify-email", json={"token": reg.json()["verification_token"]}).json()["access_token"]
    h = {"Authorization": f"Bearer {token}"}
    if level:
        assert client.patch("/api/profile", headers=h, json={"experience_level": level}).status_code == 200
    return h


def create(h, minutes=15, role="Software Engineer", **extra):
    role_id = next(r["id"] for r in client.get("/api/roles", headers=h).json() if r["role_name"] == role)
    return client.post("/api/interviews", headers=h, json={
        "job_role_id": role_id, "interview_type": "Technical", "duration_minutes": minutes, "answer_mode": "text",
        "question_source": "bank", "start_now": True, **extra})


def test_each_level_is_asked_what_fits_it():
    openings = {key: levels.opening(ENGINEER, key)["question"] for key in levels.KEYS}
    assert len(set(openings.values())) == len(levels.KEYS)
    assert "studying" in openings["Student"] and "final-year project" in openings["Fresh graduate"]
    assert "largest responsibility" in openings["Senior"]
    assert "never assume professional experience" in levels.brief("Student", ENGINEER)
    assert "architecture" in levels.brief("Senior", ENGINEER)
    assert "service" in levels.brief("Experienced", CSS) and "public complaints" in levels.brief("Experienced", CSS)
    assert levels.brief("", ENGINEER) == "" and levels.brief("Wizard", ENGINEER) == ""
    assert "public service" in levels.opening(CSS, "Student")["question"]
    assert levels.ask_turn(CSS) is None and levels.ask_turn(ENGINEER)["topic"] == levels.ASK_TOPIC
    assert [levels.LEVELS[k].difficulty for k in levels.KEYS] == ["Beginner", "Beginner", "Intermediate", "Intermediate", "Advanced"]


def test_the_question_writer_is_told_the_level_and_to_ask_about_the_cv(monkeypatch):
    seen = []
    monkeypatch.setattr(questions, "complete_json", lambda system, user, **_: seen.append((system, user)) or None)
    interview = SimpleNamespace(interview_type="Technical", difficulty="Advanced", question_source="role",
                                selected_topics="[]", experience_level="Senior")
    cv = SimpleNamespace(extracted_text="Led the payments team at Acme. Built the Ledger service handling 2 million transactions a day.")
    questions._from_llm(ENGINEER, interview, cv, None, [], [], 4)
    assert "Candidate level: Senior" in seen[0][1] and "architecture" in seen[0][1]
    assert "specific project, job or achievement named in the CV" in seen[0][0]


def test_a_job_interview_has_an_opening_a_closing_and_the_candidates_questions(monkeypatch):
    monkeypatch.setattr(interviews_router, "llm_available", lambda task: False)
    h = register("level-student@example.com", "Student")
    created = create(h, minutes=25)
    assert created.status_code == 200, created.text
    run = created.json()
    assert run["experience_level"] == "Student"  # taken from the profile
    topics = [q["topic"] for q in run["questions"]]
    assert topics[0] == levels.OPENING_TOPIC and "studying" in run["questions"][0]["question_text"]
    assert topics[-2:] == [levels.CLOSING_TOPIC, levels.ASK_TOPIC]
    assert len(run["questions"]) == questions.question_count(25) + 1
    assert sum("yourself" in q["question_text"].lower() for q in run["questions"]) == 1  # the bank's own is not repeated

    answer = ("I am studying computer science at NUST. For my final-year project I built a booking API in Python with a "
              "PostgreSQL database, wrote its tests, and deployed it for our department.")
    for q in run["questions"][:-1]:
        sent = client.post(f"/api/interviews/{run['id']}/answers", headers=h, json={"question_id": q["id"], "answer_text": answer})
        assert sent.status_code == 200, sent.text
    ask = run["questions"][-1]
    sent = client.post(f"/api/interviews/{run['id']}/answers", headers=h, json={
        "question_id": ask["id"], "answer_text": "Yes. What does a typical day look like for a junior engineer on the team? "
                                                 "And what would success look like in the first six months?"})
    assert sent.status_code == 200 and sent.json()["follow_up"] is None
    done = client.post(f"/api/interviews/{run['id']}/complete", headers=h)
    assert done.status_code == 200, done.text
    report = client.get(f"/api/interviews/reports/{done.json()['report_id']}", headers=h).json()
    assert report["experience_level"] == "Student"
    assert all(a["question_id"] != ask["id"] for a in report["answers"])  # not scored
    coached = report["candidate_questions"]
    assert coached["questions"] == 2 and "the day-to-day work" in coached["themes"] and "what success looks like" in coached["themes"]
    assert client.get(f"/api/interviews/reports/{done.json()['report_id']}/pdf", headers=h).status_code == 200


def test_level_can_be_chosen_per_interview_and_is_checked(monkeypatch):
    monkeypatch.setattr(interviews_router, "llm_available", lambda task: False)
    h = register("level-choice@example.com", "Student")
    senior = create(h, experience_level="Senior").json()
    assert senior["experience_level"] == "Senior" and "largest responsibility" in senior["questions"][0]["question_text"]
    assert len(senior["questions"]) == questions.question_count(15) + 1  # 15 minutes: no closing question
    assert create(h, experience_level="Wizard").status_code == 400
    css = create(h, role="Civil Services (CSS/PMS)", experience_level="Fresh graduate").json()
    assert all(q["topic"] != levels.ASK_TOPIC for q in css["questions"])  # a commission board has no such turn
    coding = create(h, interview_type="Coding challenge").json()
    assert all(q["topic"] not in {levels.OPENING_TOPIC, levels.ASK_TOPIC} for q in coding["questions"])


def test_coaching_for_the_candidates_questions():
    none = levels.coach_questions("No, thank you.")
    assert none["questions"] == 0 and "low interest" in none["notes"][0]
    money = levels.coach_questions("What is the salary and how many leaves do we get?")
    assert any("only about pay" in n for n in money["notes"])
    good = levels.coach_questions("What is the biggest challenge the team faces? How do you measure success in the first six months?")
    assert good["questions"] == 2 and not any("strong question to add" in n for n in good["notes"])
