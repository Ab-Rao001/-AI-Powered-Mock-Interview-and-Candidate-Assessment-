"""Panel interviews: several members take turns, the model writes each member's block in their voice, and answers are
cross-questioned up to twice by the member who asked."""
from types import SimpleNamespace

from fastapi.testclient import TestClient

import app.main as main
from app.database import Base, SessionLocal, engine
from app.models import Interview, Question
from app.routers import interviews as interviews_router
from app.services import levels, panel, question_bank, questions
from app.services.seed import seed_roles

client = TestClient(main.app)

TOPICS = [
    "the 18th Amendment", "the National Finance Commission award", "the Indus Waters Treaty", "the Council of Common Interests",
    "circular debt in the power sector", "the Right to Information law", "climate adaptation after the 2022 floods",
    "the Senate's role in legislation", "the Supreme Judicial Council", "provincial police reforms", "Gwadar port",
    "the Benazir Income Support Programme", "the tax-to-GDP ratio", "the 2023 population census", "land record computerisation",
    "the Single National Curriculum", "the National Accountability Bureau", "water storage and dams", "polio eradication",
    "the Shanghai Cooperation Organisation", "the Auditor-General's reports", "local government elections", "the Election Commission",
    "the China-Pakistan Economic Corridor", "the State Bank's independence", "public procurement rules", "Afghan transit trade",
    "the Federal Shariat Court", "rescue services in Punjab", "the Higher Education Commission", "district price control committees",
]
TEMPLATES = [
    "What do you know about {}?", "Why does {} matter for good governance in Pakistan?", "Explain the main criticism of {}.",
    "How would you brief a minister on {} in two minutes?", "Which institution is responsible for {}, and how well does it work?",
]


class FakeModel:
    """Stands in for the question writer: distinct questions, and a record of which member each call wrote for."""

    def __init__(self):
        self.calls, self.n = [], 0

    def __call__(self, role, interview, resume, syllabus, sources, excerpts, count, news=0, panelist=None, asked=None):
        self.calls.append({"member": panelist.key if panelist else None, "count": count, "asked": list(asked or []),
                           "news_sources": sum(1 for s in sources if questions.is_news(s))})
        out = []
        for _ in range(count):
            topic, template = TOPICS[self.n % len(TOPICS)], TEMPLATES[self.n % len(TEMPLATES)]
            self.n += 1
            out.append({"question": template.format(topic), "topic": topic, "category": panelist.category if panelist else "",
                        "difficulty": interview.difficulty, "points": "facts; analysis", "source_title": "", "source_url": "",
                        "method": "ai"})
        return out


def setup_module():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    seed_roles(db)
    question_bank.seed(db)
    db.close()
    question_bank.invalidate()


def register(email):
    reg = client.post("/api/auth/register", json={"full_name": "Panel Tester", "email": email, "password": "password123", "accept_terms": True})
    token = client.post("/api/auth/verify-email", json={"token": reg.json()["verification_token"]}).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def role_id(headers, name):
    return next(r["id"] for r in client.get("/api/roles", headers=headers).json() if r["role_name"] == name)


def start_panel(headers, monkeypatch, role_name="Civil Services (CSS/PMS)", minutes=15, source="role", model=True):
    queued = []
    monkeypatch.setattr(interviews_router, "llm_available", lambda task: model)
    monkeypatch.setattr(interviews_router, "write_rest_later", queued.append)
    created = client.post("/api/interviews", headers=headers, json={
        "job_role_id": role_id(headers, role_name), "interview_type": "Situational judgment", "difficulty": "Intermediate",
        "duration_minutes": minutes, "answer_mode": "text", "question_source": source, "start_now": True,
        "interview_format": "panel",
    })
    assert created.status_code == 200, created.text
    return created.json(), queued


def test_plan_gives_every_member_a_block_and_adds_up():
    for category, members in (("government", 4), ("technical", 3)):
        for minutes, total in panel.QUESTIONS.items():
            plan = panel.plan(SimpleNamespace(category=category), total)
            assert len(plan) == members and sum(c for _, c in plan) == total
            assert all(c >= 2 for _, c in plan) and plan[0][1] >= 3  # the chair opens, asks, and closes
    assert [m.key for m, _ in panel.plan(SimpleNamespace(category="government"), 16)] == ["chair", "expert", "affairs", "psychologist"]


def test_panel_starts_with_the_chair_and_each_member_asks_in_turn(monkeypatch):
    headers = register("panel@example.com")
    model = FakeModel()
    monkeypatch.setattr(questions, "_from_llm", model)
    interview, queued = start_panel(headers, monkeypatch)
    assert interview["interview_format"] == "panel" and interview["interview_type"] == "Government"
    assert [m["title"] for m in interview["panel"]] == ["Chairman", "Subject specialist", "Pakistan & current affairs member", "Psychologist"]
    assert interview["questions_status"] == "writing" and queued == [interview["id"]]
    first = interview["questions"][0]
    assert first["topic"] == panel.OPENING_TOPIC and first["panelist"] == "chair" and first["panelist_title"] == "Chairman"
    assert all(q["panelist"] == "chair" for q in interview["questions"])

    questions.write_rest(interview["id"], pace=False)  # the whole panel (paced writing: tests/test_adaptive.py)
    after = client.get(f"/api/interviews/{interview['id']}", headers=headers).json()
    assert after["questions_status"] == "ready"
    asked = after["questions"]
    assert len(asked) == panel.question_count(15) == after["planned_questions"]
    order = [q["panelist"] for q in asked]
    # Blocks in the panel's order, and the chair closes.
    assert order[:-1] == sorted(order[:-1], key=["chair", "expert", "affairs", "psychologist"].index)
    assert asked[-1]["panelist"] == "chair" and asked[-1]["topic"] == panel.CLOSING_TOPIC
    assert len({q["question_text"] for q in asked}) == len(asked)
    # The model wrote for each member in their own voice, knowing what had been asked; only the affairs member saw the news.
    assert {c["member"] for c in model.calls} == {"expert", "affairs", "psychologist"}
    assert all(c["asked"] for c in model.calls)
    assert all(c["count"] <= panel.CHUNK for c in model.calls)


def test_each_block_is_saved_as_soon_as_it_is_written(monkeypatch):
    headers = register("panel-blocks@example.com")
    monkeypatch.setattr(questions, "_from_llm", FakeModel())
    interview, _ = start_panel(headers, monkeypatch, role_name="Software Engineer", minutes=40)
    seen = []
    original = questions.panel_chunks

    def watching(*args, **kwargs):
        for rows in original(*args, **kwargs):
            db = SessionLocal()
            seen.append(db.query(Question).filter(Question.interview_id == interview["id"]).count())
            db.close()
            yield rows

    monkeypatch.setattr(questions, "panel_chunks", watching)
    questions.write_rest(interview["id"], pace=False)  # the whole panel (paced writing: tests/test_adaptive.py)
    assert seen == sorted(seen) and len(set(seen)) == len(seen) > 3  # more questions were saved before each new block
    after = client.get(f"/api/interviews/{interview['id']}", headers=headers).json()
    # The panel's questions, then the candidate's own questions for the panel (a hiring panel, not a commission board).
    assert len(after["questions"]) == panel.question_count(40) + 1
    assert after["questions"][-1]["topic"] == levels.ASK_TOPIC
    assert {q["panelist"] for q in after["questions"]} == {"manager", "lead", "hr"}


def test_without_a_model_the_panel_is_built_at_once_from_the_bank(monkeypatch):
    headers = register("panel-bank@example.com")
    interview, queued = start_panel(headers, monkeypatch, model=False)
    assert interview["questions_status"] == "ready" and not queued
    asked = interview["questions"]
    assert asked[0]["topic"] == panel.OPENING_TOPIC and asked[-1]["topic"] == panel.CLOSING_TOPIC
    assert all(q["panelist"] for q in asked)
    assert len({q["question_text"] for q in asked}) == len(asked)


def test_a_member_cross_questions_twice_then_moves_on(monkeypatch):
    headers = register("panel-cross@example.com")
    monkeypatch.setattr(questions, "_from_llm", FakeModel())
    interview, _ = start_panel(headers, monkeypatch)
    prompts = []
    replies = iter(["You said the 1973 Constitution is federal. Which article lists the federal subjects?",
                    "If the provinces have those powers, why do they still depend on the NFC award?"])

    def model(system, user, task="questions", schema=None, personal=None):
        prompts.append((system, user, task))
        return {"follow_up": next(replies)}

    monkeypatch.setattr(questions, "complete_json", model)
    monkeypatch.setattr(questions, "local_busy", lambda task: False)
    main_q = interview["questions"][0]
    answer = lambda qid, text: client.post(f"/api/interviews/{interview['id']}/answers", headers=headers,
                                           json={"question_id": qid, "answer_text": text, "answer_mode": "text"}).json()
    first = answer(main_q["id"], "I studied law in Multan. The 1973 Constitution makes Pakistan a federation.")["follow_up"]
    assert first["is_followup"] and first["panelist"] == "chair" and first["panelist_title"] == "Chairman"
    assert "Chairman" in prompts[0][0] and prompts[0][2] == "follow_up"
    second = answer(first["id"], "The Federal Legislative List in the Fourth Schedule.")["follow_up"]
    assert second and second["parent_question_id"] == first["id"]
    # The second cross-question sees the whole exchange so far.
    assert "Multan" in prompts[1][1] and "Fourth Schedule" in prompts[1][1]
    third = answer(second["id"], "Because most taxes are collected federally.")["follow_up"]
    assert third is None and len(prompts) == 2  # pressed twice: the member moves on
    after = client.get(f"/api/interviews/{interview['id']}", headers=headers).json()
    ids = [q["id"] for q in after["questions"]]
    assert ids[:3] == [main_q["id"], first["id"], second["id"]]  # each cross-question right after what it presses


def test_a_strong_answer_is_not_cross_questioned(monkeypatch):
    headers = register("panel-null@example.com")
    monkeypatch.setattr(questions, "_from_llm", FakeModel())
    interview, _ = start_panel(headers, monkeypatch)
    monkeypatch.setattr(questions, "complete_json", lambda *a, **k: {"follow_up": None})
    monkeypatch.setattr(questions, "local_busy", lambda task: False)
    reply = client.post(f"/api/interviews/{interview['id']}/answers", headers=headers, json={
        "question_id": interview["questions"][0]["id"], "answer_text": "A complete and specific answer.", "answer_mode": "text"})
    assert reply.json()["follow_up"] is None


def test_cross_question_rejects_a_repeat_and_skips_a_second_level_without_a_model(monkeypatch):
    role = SimpleNamespace(role_name="Civil Services (CSS/PMS)", category="government")
    row = SimpleNamespace(interview_type="Government")
    q = Question(question_text="What is the role of the Council of Common Interests?", reference_points="", category="Government",
                 panelist="expert", source_excerpt="")
    monkeypatch.setattr(questions, "local_busy", lambda task: False)
    monkeypatch.setattr(questions, "complete_json", lambda *a, **k: {"follow_up": "What is the role of the Council of Common Interests?"})
    assert questions.cross_question(q, "It settles disputes.", [], row, role, 0) is None
    monkeypatch.setattr(questions, "complete_json", lambda *a, **k: None)  # no model answered
    assert questions.cross_question(q, "It settles disputes.", [("Main?", "Answer.")], row, role, 1) is None


BACKEND = SimpleNamespace(role_name="Backend Developer", category="technical", requirements="Python, APIs, SQL, PostgreSQL, "
                          "authentication, testing, caching, Git", interview_type="Technical", difficulty="Intermediate",
                          question_source="role")
# Written for the HR partner by the fine-tuned models on 2026-12-13: technical questions, the technical lead's.
DRIFTED = [
    "Can you explain how you would use Docker to containerize a Python backend application, and what steps you would take?",
    "What is the primary purpose of using Redis as a caching layer in a high-traffic application?",
    "Describe a time when you had to debug a complex issue in a Python backend application.",
    "How would you design a REST API endpoint for retrieving user data from a PostgreSQL database?",
    "How do you ensure that your backend code is maintainable over time?",
    "Describe a situation where you had to optimize frontend performance. What specific techniques did you use?",
    "How do you handle version control conflicts when working on a frontend project with multiple developers?",
]
FRONTEND = SimpleNamespace(requirements="HTML, CSS, JavaScript, React, accessibility, Git, testing, performance, REST APIs")
HR_QUESTIONS = [
    "Tell me about a time you disagreed with a teammate in a code review. How did you resolve it?",
    "How do you react when your work is criticised in front of the team?",
    "Where do you see your career in five years, and why this company?",
    "Describe a mistake you made on a project and what you learned from it.",
    "How do you handle a performance review that you feel is unfair?",
    "What does our code of conduct mean to you in daily work?",
    "Tell me about a time a teammate pushed back on your Git workflow. How did you settle it?",
    "Tell me about a time when you made a mistake in your code that affected users. What did you learn?",
]


def test_the_hr_partner_refuses_technical_questions():
    hr, lead = panel.member(BACKEND, "hr"), panel.member(BACKEND, "lead")
    assert all(panel.technical(hr, q, BACKEND) for q in DRIFTED)
    assert not any(panel.technical(hr, q, BACKEND) for q in HR_QUESTIONS)
    assert not any(panel.technical(lead, q, BACKEND) for q in DRIFTED)  # the technical lead may ask them
    assert panel.technical(hr, "How would you set up a React component?", FRONTEND)
    assert panel.technical(hr, "How do you ensure your work is accessible to users with disabilities?", FRONTEND)
    assert not panel.technical(hr, "How do you react when a teammate questions your decision?", FRONTEND)


def test_refused_hr_questions_are_asked_for_again(monkeypatch):
    calls = []
    replies = iter([
        {"questions": [{"question": DRIFTED[0], "difficulty": "Medium"}, {"question": HR_QUESTIONS[0], "difficulty": "Medium"},
                       {"question": DRIFTED[3], "difficulty": "Medium"}]},
        {"questions": [{"question": HR_QUESTIONS[2], "difficulty": "Easy"}, {"question": DRIFTED[1], "difficulty": "Easy"},
                       {"question": HR_QUESTIONS[3], "difficulty": "Easy"}]},
    ])

    def model(system, user, task="questions", schema=None, personal=None):
        calls.append((system, user))
        return next(replies)

    monkeypatch.setattr(questions, "complete_json", model)
    out = questions._from_llm(BACKEND, BACKEND, None, None, [], [], 3, panelist=panel.member(BACKEND, "hr"))
    assert [q["question"] for q in out] == [HR_QUESTIONS[0], HR_QUESTIONS[2], HR_QUESTIONS[3]]
    assert len(calls) == 2  # one retry, then the member's bank fills any gap
    assert "never ask how a tool" in calls[0][0] and "Number of questions: 2" in calls[1][1]
    assert DRIFTED[0] in calls[1][1]  # the refused questions are not to be written again


def test_single_interviews_keep_their_format_in_a_real_interview_frame(monkeypatch):
    headers = register("panel-single@example.com")
    monkeypatch.setattr(interviews_router, "llm_available", lambda task: False)
    created = client.post("/api/interviews", headers=headers, json={
        "job_role_id": role_id(headers, "Software Engineer"), "interview_type": "Technical", "duration_minutes": 15,
        "answer_mode": "text", "question_source": "role", "start_now": True,
    }).json()
    assert created["interview_format"] == "single" and created["panel"] == []
    assert created["interview_type"] == "Technical" and all(q["panelist"] == "" for q in created["questions"])
    # Opening ("tell me about yourself"), the role's questions, then the candidate's own questions (not scored).
    assert len(created["questions"]) <= questions.question_count(15) + 1
    assert created["questions"][0]["topic"] == levels.OPENING_TOPIC
    assert created["questions"][-1]["topic"] == levels.ASK_TOPIC


def test_unknown_format_is_refused():
    headers = register("panel-bad@example.com")
    bad = client.post("/api/interviews", headers=headers, json={
        "job_role_id": role_id(headers, "Software Engineer"), "interview_type": "Technical", "duration_minutes": 15,
        "answer_mode": "text", "question_source": "role", "start_now": True, "interview_format": "committee",
    })
    assert bad.status_code == 400
