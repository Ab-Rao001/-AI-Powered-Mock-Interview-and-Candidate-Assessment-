"""Tests for the trained models (app/ml). They run the real models and are skipped when the
embedding model or the trained artifacts are not available on this machine."""
import importlib.util
import json
from types import SimpleNamespace

import pytest

from app.config import settings
from app.ml import embedder
from app.ml import models as ml
from app.services import assessment, cv_analysis, questions, topics

pytestmark = pytest.mark.skipif(
    importlib.util.find_spec("fastembed") is None or not (settings.ml_cache_dir.exists() and any(settings.ml_cache_dir.iterdir())),
    reason="embedding model not downloaded (run ml/train_models.py first)",
)


@pytest.fixture(autouse=True)
def models_on(monkeypatch):
    monkeypatch.setattr(settings, "ml_enabled", True)
    monkeypatch.setattr(embedder, "_failed", False)
    for module in (assessment, questions, topics, cv_analysis):
        if hasattr(module, "complete_json"):
            monkeypatch.setattr(module, "complete_json", lambda *_, **__: None)  # no LLM: the models alone
    if not all(ml.status()[k] for k in ("answer_scorer", "follow_up", "cv_classifier")):
        pytest.skip("trained artifacts missing")


QUESTION = SimpleNamespace(
    question_text="What is database normalization and why is it used?",
    reference_points="Organising tables to reduce redundancy; prevents update, insert and delete anomalies; normal forms such as 1NF, 2NF and 3NF",
)
GOOD = ("Normalization organises data into tables so that each fact is stored once, which reduces redundancy. "
        "It prevents update, insert and delete anomalies. We apply normal forms like 1NF, 2NF and 3NF to get there.")
OFF_TOPIC = "I enjoy playing cricket with my friends at the weekend and watching films."


def response(text):
    return SimpleNamespace(id="r1", answer_text=text, transcript_confidence=1.0)


def test_answer_model_ranks_correct_answer_above_off_topic():
    good = assessment.score_answer(QUESTION, response(GOOD), "Technical")
    bad = assessment.score_answer(QUESTION, response(OFF_TOPIC), "Technical")
    assert good.method == bad.method == "model"
    assert good.accuracy > bad.accuracy + 20
    assert good.relevance > bad.relevance
    assert assessment.answer_average(good) > assessment.answer_average(bad)
    for score in (good, bad):
        for field, _ in assessment.RUBRIC.values():
            assert 5 <= getattr(score, field) <= 98


def test_label_probabilities_are_a_distribution():
    probs = ml.answer_label_probabilities(QUESTION.question_text, QUESTION.reference_points, GOOD)
    assert set(probs) == set(ml.LABEL_VALUE)
    assert abs(sum(probs.values()) - 1) < 1e-6


def test_missing_points_names_uncovered_key_points():
    partial = "Normalization reduces redundancy by storing each fact once."
    missing = ml.missing_points(QUESTION.reference_points, partial)
    assert any("normal forms" in point for point in missing)
    assert not any("reduce redundancy" in point for point in missing)


def test_follow_up_model_asks_after_weak_answer_only():
    question = SimpleNamespace(**vars(QUESTION))
    assert questions.follow_up(question, OFF_TOPIC, "Technical")
    assert questions.follow_up(question, GOOD, "Technical") is None


def test_cv_classifier_and_semantic_evidence():
    cv = ("Python developer with four years of experience.\nBuilt REST APIs with Django and FastAPI for an e-commerce platform.\n"
          "Wrote data pipelines in pandas and deployed services with Docker on AWS.\nDesigned PostgreSQL schemas and wrote unit tests with pytest.\n"
          "Education: BS Computer Science, University of the Punjab.") * 2
    predicted = ml.classify_cv(cv)
    assert predicted[0]["category"] in {"Python Developer", "Information Technology", "Java Developer", "DevOps", "Data Science"}
    assert abs(sum(p["probability"] for p in ml.classify_cv(cv, top=43)) - 1) < 0.01

    role = SimpleNamespace(role_name="Backend Developer", description="Builds server-side services", requirements="Relational databases, Automated testing")
    resume = SimpleNamespace(extracted_text=cv, sections_json="{}")
    result = cv_analysis.analyze(resume, role)
    assert result["method"] == "model"
    assert "Automated testing" in result["matched_requirements"], "matched by meaning (pytest line)"
    for finding in result["strengths"]:
        if finding["evidence"]:
            assert finding["evidence"] in cv, "evidence must be a verbatim CV line"
    assert result["role_fit"]["fit"] is not None and result["role_fit"]["categories"]


def test_government_role_gets_no_fabricated_fit():
    role = SimpleNamespace(role_name="Civil Services (CSS/PMS)", description="", requirements="")
    fit = cv_analysis.role_fit("Graduate in public administration with experience in district management and policy research. " * 5, role)
    assert fit["fit"] is None and fit["categories"]


def test_topic_grouping_uses_only_document_headings():
    text = "\n".join([
        "DATABASE SYSTEMS", "Normalization", "SQL Joins", "Transactions and ACID", "Indexing",
        "COMPUTER NETWORKS", "TCP and UDP", "Routing Protocols", "OSI Model", "Network Security",
        "PAKISTAN AFFAIRS", "18th Amendment", "Federalism in Pakistan", "Constitution of 1973",
    ]) + "\nSome body text about each heading follows here."
    subjects, flat, method = topics.extract_subjects(text, "Notes")
    assert method == "structure"
    assert subjects[0] == {"subject": "DATABASE SYSTEMS", "topics": ["Normalization", "SQL Joins", "Transactions and ACID", "Indexing"]}
    assert flat and all(topic in text for topic in flat)


def test_topics_without_subject_headings_are_grouped_by_meaning():
    text = "\n".join([
        "Normalization", "Tables are split so each fact is stored once.", "SQL Joins", "Inner and outer joins combine rows from tables.",
        "TCP and UDP", "Transport protocols for sending packets over a network.", "Routing Protocols", "Routers exchange paths using OSPF and BGP.",
        "Deadlocks", "Processes wait for each other holding locks.", "Process Scheduling", "The CPU scheduler picks which process runs next.",
        "Indexing", "B-tree indexes speed up database lookups.", "OSI Model", "Seven network layers from physical to application.",
    ])
    subjects, flat, method = topics.extract_subjects(text, "Notes")
    assert method == "model" and len(flat) == 8, "no topic is dropped"
    group_of = {topic: i for i, s in enumerate(subjects) for topic in s["topics"]}
    assert group_of["Normalization"] == group_of["SQL Joins"] == group_of["Indexing"]
    assert group_of["TCP and UDP"] == group_of["Routing Protocols"] != group_of["Deadlocks"]


def test_hybrid_retrieval_finds_paraphrased_passage():
    from app.services.retrieval import hybrid_rank

    chunks = ["Photosynthesis converts light energy into chemical energy in plants.",
              "Provinces received greater legislative autonomy after the concurrent list was abolished in 2010.",
              "Binary search runs in logarithmic time on a sorted array."]
    assert hybrid_rank("devolution of power to provinces", chunks, k=1) == [chunks[1]]


def test_metrics_are_recorded_and_beat_the_baseline():
    metrics = json.loads((ml.ARTIFACTS / "metrics.json").read_text(encoding="utf-8"))
    uq = metrics["answer_scorer"]["test"]["test-uq"]
    assert uq["macro_f1"] > uq["majority_baseline"]["macro_f1"]
    cv = metrics["cv_classifier"]["test"]
    assert cv["accuracy"] > cv["majority_baseline"]["accuracy"]


def test_llm_cv_claims_need_supporting_evidence():
    """Observed with base Qwen3-4B: true quotes paired with unrelated claims. The check must reject those."""
    api_line = "Built REST APIs in Python with FastAPI and Django for a logistics company."
    docker_line = "Containerised services with Docker and deployed them to AWS."
    assert not cv_analysis.supports("experience with authentication", api_line, "authentication")
    assert not cv_analysis.supports("Has caching experience", docker_line)
    assert cv_analysis.supports("Has testing experience", "Wrote unit and integration tests with pytest in GitHub Actions.")
    assert cv_analysis.supports("experience with Python", api_line, "Python")


def test_key_points_reads_prose_and_lists():
    prose = ("A strong answer would cover practices such as writing unit tests, using version control with Git, "
             "and conducting code reviews to maintain high standards.")
    assert ml.key_points(prose) == ["writing unit tests", "using version control with Git",
                                    "conducting code reviews to maintain high standards"]
    assert ml.key_points("missing data (e.g., random, systematic), outliers") == ["missing data (e.g., random, systematic)", "outliers"]
    assert ml.key_points("logs; timing; database queries") == ["logs", "timing", "database queries"]
    assert ml.split_points("logs; timing; database queries") == ["database queries"]


CODE_QUALITY = "How do you ensure code quality during the development process?"


@pytest.mark.parametrize("question, answer, category", [
    (CODE_QUALITY, "I write unit tests for each change, run them in CI on every pull request, and ask a teammate to review "
                   "the code before merging. Linters catch style issues early.", "Technical"),
    (CODE_QUALITY, "Mostly I test things manually and fix bugs when users report them, though I know reviews would help.", "Technical"),
    ("Describe a disagreement with a teammate and how you resolved it.",
     "In my final-year project my partner wanted to rewrite the backend two weeks before the deadline. I listened to his "
     "reasons, we listed the risks together and agreed to fix only the two slowest endpoints. We submitted on time.", "Behavioral"),
])
def test_genuine_answers_are_not_called_off_topic(question, answer, category):
    assert ml.answer_off_topic(question, answer, category) is False


@pytest.mark.parametrize("answer", [
    "I would use a load balancer in front of stateless app servers, cache hot reads in Redis, put slow work on a queue, "
    "and scale the database with read replicas. I would measure p95 latency before and after each change.",
    "I am a hardworking and dedicated person. I always give my hundred percent and I believe in teamwork, honesty and "
    "continuous learning. I am confident that I can handle any challenge that comes my way in this role.",
])
def test_answers_to_something_else_are_called_off_topic(answer):
    assert ml.answer_off_topic(CODE_QUALITY, answer, "Technical") is True


def test_off_topic_check_stays_silent_without_the_model(monkeypatch):
    monkeypatch.setattr(settings, "ml_enabled", False)
    monkeypatch.setattr(embedder, "_model", None)
    assert ml.answer_off_topic(CODE_QUALITY, "Anything at all about load balancers and caches.", "Technical") is False
