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
    reg = client.post("/api/auth/register", json={"full_name": "Rubric Tester", "email": email, "password": "password123", "accept_terms": True})
    token = client.post("/api/auth/verify-email", json={"token": reg.json()["verification_token"]}).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def q(text="Explain database indexing", points="speed up lookups; B-tree; write cost"):
    return SimpleNamespace(question_text=text, reference_points=points)


def r(answer):
    return SimpleNamespace(id="resp", answer_text=answer, transcript_confidence=1.0)


def test_ai_scores_use_all_six_criteria(monkeypatch):
    monkeypatch.setattr(assessment, "complete_json", lambda *_, **__: AI_SCORES)
    score = assessment.score_answer(q(), r("Indexes speed up lookups using a B-tree, at some cost to writes."), "Technical")
    assert score.method == "ai"
    assert (score.subject_knowledge, score.clarity) == (72, 85)


GENEROUS = {**{field: 95 for field, _ in assessment.RUBRIC.values()},
            "comments": "The answer correctly identifies B-trees.", "rewrite": "Define, example, result."}


def use_llm_scorer(monkeypatch):
    """ANSWER_SCORER=llm with a model running (tests pin the trained scorer and have no LLM)."""
    monkeypatch.setattr(assessment.settings, "answer_scorer", "llm")
    monkeypatch.setattr(assessment, "llm_available", lambda task: True)
    monkeypatch.setattr(assessment, "complete_json", lambda *_, **__: GENEROUS)


def test_ai_cannot_credit_an_answer_that_says_nothing(monkeypatch):
    use_llm_scorer(monkeypatch)
    score = assessment.score_answer(q(), r("I would keep it simple."), "Technical")
    assert score.method == "ai"
    for field, _ in assessment.RUBRIC.values():
        assert getattr(score, field) <= 80, field  # capped by the trained model or the rules
    assert score.accuracy <= 50 and score.completeness <= 50
    assert "B-tree" not in score.comments  # the AI's description of content that is not there is dropped


def test_ai_scores_for_an_off_topic_answer_are_capped(monkeypatch):
    use_llm_scorer(monkeypatch)
    monkeypatch.setattr(assessment.ml, "answer_label_probabilities", lambda *_: {
        "correct": 0.05, "partially_correct_incomplete": 0.1, "contradictory": 0.05, "irrelevant": 0.6, "non_domain": 0.2})
    monkeypatch.setattr(assessment.ml, "missing_points", lambda *_: ["B-tree"])
    long_off_topic = "I would put a load balancer in front of the servers, cache hot reads and add read replicas to scale."
    score = assessment.score_answer(q(), r(long_off_topic), "Technical")
    assert score.relevance < 60 and score.accuracy < 60
    assert (score.clarity, score.communication) == (95, 95)  # writing criteria are not capped for a full answer
    assert "Not yet covered: B-tree" in score.comments


def test_ai_scores_stand_when_the_trained_model_finds_the_answer_on_topic(monkeypatch):
    use_llm_scorer(monkeypatch)
    monkeypatch.setattr(assessment.ml, "answer_label_probabilities", lambda *_: {
        "correct": 0.8, "partially_correct_incomplete": 0.1, "contradictory": 0.05, "irrelevant": 0.03, "non_domain": 0.02})
    score = assessment.score_answer(q(), r("Indexes speed up lookups using a B-tree, at some cost to writes."), "Technical")
    assert score.accuracy == 95 and score.comments == GENEROUS["comments"]


LOAD_BALANCER = ("I would put a load balancer in front of stateless app servers, cache hot reads in Redis, move slow work "
                 "to a queue and add read replicas, then compare p95 latency before and after.")


def off_topic_by_meaning(monkeypatch, seen=None):
    def check(question, answer, category="", pool=None):
        if seen is not None:
            seen.append(category)
        return True
    monkeypatch.setattr(assessment.ml, "answer_off_topic", check)


def test_an_answer_to_another_question_is_capped_even_when_the_ai_and_model_rate_it_relevant(monkeypatch):
    use_llm_scorer(monkeypatch)
    monkeypatch.setattr(assessment.ml, "answer_label_probabilities", lambda *_: {  # the trained model is fooled too
        "correct": 0.3, "partially_correct_incomplete": 0.4, "contradictory": 0.02, "irrelevant": 0.2, "non_domain": 0.08})
    off_topic_by_meaning(monkeypatch)
    score = assessment.score_answer(q("How do you ensure code quality?", "unit tests; code review; CI"), r(LOAD_BALANCER), "Technical")
    ceiling = assessment.model_scores({"irrelevant": 1.0}, assessment._rule_scores(q(), LOAD_BALANCER))
    assert score.method == "ai"
    assert score.relevance <= 40 and score.accuracy <= 20 and score.completeness <= 45
    assert score.accuracy == ceiling["accuracy"]
    assert (score.clarity, score.communication) == (95, 95)  # writing is judged as written
    assert score.comments == assessment.OFF_TOPIC_COMMENT


def test_the_trained_model_path_is_capped_too(monkeypatch):
    monkeypatch.setattr(assessment.ml, "answer_label_probabilities", lambda *_: {
        "correct": 0.5, "partially_correct_incomplete": 0.3, "contradictory": 0.05, "irrelevant": 0.1, "non_domain": 0.05})
    monkeypatch.setattr(assessment, "complete_json", lambda *_, **__: {"comments": "Great coverage of quality.", "rewrite": "x"})
    off_topic_by_meaning(monkeypatch)
    score = assessment.score_answer(q("How do you ensure code quality?", "unit tests; code review; CI"), r(LOAD_BALANCER), "Technical")
    assert score.method == "model" and score.accuracy <= 20
    assert score.comments == assessment.OFF_TOPIC_COMMENT  # the feedback writer cannot soften the verdict


def test_the_check_uses_the_question_category_and_skips_short_answers(monkeypatch):
    use_llm_scorer(monkeypatch)
    seen = []
    off_topic_by_meaning(monkeypatch, seen)
    story = SimpleNamespace(question_text="Describe a disagreement with a teammate.", reference_points="", category="Behavioral")
    assessment.score_answer(story, r(LOAD_BALANCER), "Technical")
    assert seen == ["Behavioral"]  # the question's own category, not the interview type
    assessment.score_answer(q(), r("Indexes use B-trees."), "Technical")
    assert seen == ["Behavioral"]  # a short answer is handled by the short-answer cap instead


def test_ai_scores_stand_when_the_answer_is_on_topic_by_meaning(monkeypatch):
    use_llm_scorer(monkeypatch)
    monkeypatch.setattr(assessment.ml, "answer_off_topic", lambda *_, **__: False)
    monkeypatch.setattr(assessment.ml, "answer_label_probabilities", lambda *_: None)
    score = assessment.score_answer(q(), r("Indexes speed up lookups using a B-tree, at some cost to writes and storage."), "Technical")
    assert score.accuracy == 95 and score.comments == GENEROUS["comments"]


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
