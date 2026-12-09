"""Six-criterion rubric, honest method labelling, report content, and progress tracking."""
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import app.main as main
from app.database import Base, SessionLocal, engine
from app.services import assessment, questions
from app.services.seed import seed_roles

client = TestClient(main.app)
AI_SCORES = {"relevance": 80, "accuracy": 75, "completeness": 70, "subject_knowledge": 72, "clarity": 85, "communication": 90,
             "comments": "Clear answer with a relevant example.", "rewrite": "Define, example, result."}


def setup_module():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    seed_roles(db)
    db.close()


def headers(email):
    reg = client.post("/api/auth/register", json={"full_name": "Rubric Tester", "email": email, "password": "password123"})
    token = client.post("/api/auth/verify-email", json={"token": reg.json()["verification_token"]}).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def q(text="Explain database indexing", points="speed up lookups; B-tree; write cost"):
    return SimpleNamespace(question_text=text, reference_points=points)


def r(answer):
    return SimpleNamespace(id="resp", answer_text=answer, transcript_confidence=1.0)


def test_ai_scores_use_all_six_criteria(monkeypatch):
    monkeypatch.setattr(assessment, "complete_json", lambda *_, **__: AI_SCORES)
    score = assessment.score_answer(q(), r("Indexes speed up lookups using a B-tree."), "Technical")
    assert score.method == "ai"
    assert (score.subject_knowledge, score.clarity) == (72, 85)


@pytest.mark.parametrize("payload", [
    {**AI_SCORES, "clarity": 140},
    {k: v for k, v in AI_SCORES.items() if k != "subject_knowledge"},  # incomplete rubric
    {**AI_SCORES, "accuracy": "nan"},
    None,
])
def test_invalid_or_missing_ai_scores_are_labelled_as_rules(monkeypatch, payload):
    monkeypatch.setattr(assessment, "complete_json", lambda *_, **__: payload)
    score = assessment.score_answer(q(), r("Indexes speed up lookups using a B-tree structure, for example on user ids."), "Technical")
    assert score.method == "rules"
    for field, _ in assessment.RUBRIC.values():
        assert 20 <= getattr(score, field) <= 95


def test_method_summary_never_presents_rules_as_ai():
    rules_only = assessment.method_summary([SimpleNamespace(method="rules")] * 2)
    assert rules_only["ai"] == 0 and "rule-based" in rules_only["label"]
    mixed = assessment.method_summary([SimpleNamespace(method="ai"), SimpleNamespace(method="rules")])
    assert "1 answer(s) by the AI language model" in mixed["label"] and "1 answer(s) by rule-based" in mixed["label"]
    model_only = assessment.method_summary([SimpleNamespace(method="model")])
    assert model_only["model"] == 1 and "trained answer model" in model_only["label"] and "not a final judgement" in model_only["label"]


def test_completed_interview_report_and_progress(monkeypatch):
    monkeypatch.setattr(questions, "complete_json", lambda *_, **__: None)  # bank questions, rule follow-ups
    monkeypatch.setattr(assessment, "complete_json", lambda *_, **__: AI_SCORES)
    h = headers("rubric@example.com")
    role = next(x for x in client.get("/api/roles", headers=h).json() if x["role_name"] == "Database Administrator")
    created = client.post("/api/interviews", headers=h, json={
        "job_role_id": role["id"], "interview_type": "Technical", "duration_minutes": 15, "answer_mode": "text", "question_source": "bank"})
    assert created.status_code == 200, created.text
    first = created.json()["questions"][0]
    answer = ("Normalization organises tables to reduce redundancy and prevent update anomalies. For example, splitting customer "
              "addresses into their own table means one change updates every order. I applied 3NF in my final-year project with 12 tables.")
    sent = client.post(f"/api/interviews/{created.json()['id']}/answers", headers=h, json={"question_id": first["id"], "answer_text": answer})
    assert sent.status_code == 200

    done = client.post(f"/api/interviews/{created.json()['id']}/complete", headers=h)
    assert done.status_code == 200, done.text
    report = client.get(f"/api/interviews/reports/{done.json()['report_id']}", headers=h).json()
    assert [d["criterion"] for d in report["details"]] == list(assessment.RUBRIC)
    assert report["scoring_method"]["ai"] == 1 and report["scoring_method"]["rules"] == 0
    assert report["answers"][0]["scores"]["Subject knowledge"] == 72
    assert report["unanswered"] >= 1 and report["disclaimer"]
    for removed in ("confidence_level", "nervousness_level", "engagement_level"):
        assert removed not in report, "no visual/emotional inference in reports"
    assert client.get(f"/api/interviews/reports/{done.json()['report_id']}/pdf", headers=h).status_code == 200

    dashboard = client.get("/api/dashboard", headers=h).json()
    assert dashboard["topics"] and dashboard["topics"][0]["answers"] == 1
    assert dashboard["roles"][0]["role"] == "Database Administrator"
    assert {f["name"] for f in dashboard["focus"]} <= set(assessment.RUBRIC)
