"""The AI layer must never pass fabricated content through: these tests feed it hostile LLM output."""
from types import SimpleNamespace

import httpx
import pytest

from app.services import cv_analysis, questions, research, retrieval, topics

CV_TEXT = (
    "Experience\nBackend developer intern at Arbisoft. Built REST APIs in Python with FastAPI and PostgreSQL.\n"
    "Education\nBS Computer Science, FAST NUCES, 2025.\nSkills\nPython, SQL, Git, Docker"
)


def role(**kw):
    base = dict(id="r1", role_name="Backend Developer", category="technical", description="APIs",
                requirements="Python, APIs, SQL, PostgreSQL, authentication, testing, caching, Git")
    return SimpleNamespace(**{**base, **kw})


def resume():
    return SimpleNamespace(extracted_text=CV_TEXT, sections_json="{}")


# ---- retrieval -----------------------------------------------------------------------------

def test_chunks_respect_size_and_rank_by_relevance():
    text = "\n\n".join(["Normalization removes redundancy in tables."] * 3 + ["Deadlock happens when threads wait on each other forever."] * 3)
    chunks = retrieval.chunk_text(text, max_chars=120)
    assert all(len(c) <= 120 for c in chunks)
    assert "Deadlock" in retrieval.rank_chunks("what is a deadlock", chunks, k=1)[0]


def test_select_context_returns_only_relevant_parts_of_long_documents():
    text = ("Unrelated filler about gardening. " * 200) + "\n\nIndexes speed up lookups on filtered columns."
    picked = retrieval.select_context(text, "database indexes lookups", budget=500)
    assert "Indexes speed up" in picked and len(picked) <= 500


# ---- CV analysis ---------------------------------------------------------------------------

def test_cv_analysis_discards_invented_evidence(monkeypatch):
    monkeypatch.setattr(cv_analysis, "complete_json", lambda *_, **__: {
        "findings": [
            {"text": "Real internship", "evidence": "Backend developer intern at Arbisoft", "category": "experience"},
            {"text": "Invented degree", "evidence": "MS Artificial Intelligence from Stanford", "category": "qualification"},
        ],
        "matched_requirements": [
            {"requirement": "APIs", "evidence": "Built REST APIs in Python"},
            {"requirement": "authentication", "evidence": "Implemented OAuth2 single sign-on"},  # not in CV
            {"requirement": "Kubernetes", "evidence": "Docker"},  # not a role requirement
        ],
        "improvement_areas": ["Add measurable outcomes to the internship."],
        "suggestions": ["Quantify API performance work."],
    })
    result = cv_analysis.analyze(resume(), role())
    texts = [f["text"] for f in result["strengths"]]
    assert result["method"] == "ai"
    assert "Real internship" in texts and "Invented degree" not in texts
    assert "APIs" in result["matched_requirements"]
    assert "authentication" in result["missing_skills"]
    assert "Kubernetes" not in result["matched_requirements"] + result["missing_skills"]


def test_cv_analysis_falls_back_to_rules_when_nothing_validates(monkeypatch):
    monkeypatch.setattr(cv_analysis, "complete_json", lambda *_, **__: {"findings": [{"text": "x", "evidence": "never written in the CV at all"}]})
    result = cv_analysis.analyze(resume(), role())
    assert result["method"] == "rules"
    assert 0 < result["match_score"] <= 100


# ---- topics --------------------------------------------------------------------------------

def test_topic_extraction_keeps_only_topics_found_in_the_material(monkeypatch):
    text = "DATABASE SYSTEMS:\nNormalization and indexing.\nNETWORKS:\nTCP handshake and routing."
    monkeypatch.setattr(topics, "complete_json", lambda *_, **__: {"subjects": [
        {"subject": "Databases", "topics": ["Normalization", "Quantum databases"]},
        {"subject": "Networks", "topics": ["TCP handshake"]},
    ]})
    subjects, flat, method = topics.extract_subjects(text, "CS notes")
    assert method == "ai"
    assert flat == ["Normalization", "TCP handshake"]
    assert [s["subject"] for s in subjects] == ["Databases", "Networks"]


def test_topic_extraction_without_llm_uses_headings(monkeypatch):
    monkeypatch.setattr(topics, "complete_json", lambda *_, **__: None)
    _, flat, method = topics.extract_subjects("DATABASE SYSTEMS:\nNormalization.\nNETWORKS:\nRouting.", "Notes")
    assert method == "rules" and "DATABASE SYSTEMS" in flat


# ---- questions -----------------------------------------------------------------------------

def interview(**kw):
    base = dict(id="i1", interview_type="Technical", difficulty="Intermediate", duration_minutes=15,
                question_source="mixed", selected_topics='["Indexing"]')
    return SimpleNamespace(**{**base, **kw})


SOURCE = SimpleNamespace(source_title="PostgreSQL Documentation", source_url="https://www.postgresql.org/docs/",
                         relevant_content="Indexes speed up reads.", publication_date="", source_type="curated")
SYLLABUS = SimpleNamespace(title="DB notes", extracted_text="INDEXING:\nA B-tree index speeds up range lookups on sorted keys.",
                           topics_json='["Indexing"]')


def test_llm_questions_resolve_citations_server_side_and_drop_duplicates(monkeypatch):
    monkeypatch.setattr(questions, "complete_json", lambda *_, **__: {"questions": [
        {"question": "How does a B-tree index speed up range lookups?", "topic": "Indexing", "difficulty": "Hard", "cites": ["M1"]},
        {"question": "How does a B-tree index speed up range lookups in practice?", "topic": "Indexing", "cites": ["M1"]},
        {"question": "When would an index slow down writes in PostgreSQL?", "topic": "Indexes", "cites": ["S1", "S9"],
         "source_url": "https://evil.example/fake"},
        {"question": "Short?", "cites": []},
    ]})
    built = questions.build_questions(interview(), role(), None, SYLLABUS, [SOURCE])
    texts = [q.question_text for q in built]
    assert texts[0] == "How does a B-tree index speed up range lookups?"
    assert built[0].difficulty == "Advanced" and built[0].source_title == "DB notes"
    assert sum("B-tree" in t for t in texts) == 1, "near-duplicate must be removed"
    cited = next(q for q in built if "slow down writes" in q.question_text)
    assert cited.source_url == "https://www.postgresql.org/docs/", "URL comes from the stored source, never the model"
    assert all("Short?" != t for t in texts)
    assert len(built) == questions.question_count(15)


def test_syllabus_only_questions_must_cite_the_material(monkeypatch):
    monkeypatch.setattr(questions, "complete_json", lambda *_, **__: {"questions": [
        {"question": "Explain the CAP theorem in distributed systems.", "cites": []},
    ]})
    built = questions.build_questions(interview(question_source="syllabus"), role(), None, SYLLABUS, [])
    assert all("CAP theorem" not in q.question_text for q in built)
    assert any("B-tree" in q.question_text for q in built), "falls back to excerpt-based questions"


def test_follow_up_respects_model_decision_not_to_ask(monkeypatch):
    q = SimpleNamespace(question_text="Explain indexing", reference_points="")
    monkeypatch.setattr(questions, "complete_json", lambda *_, **__: {"follow_up": None})
    assert questions.follow_up(q, "short answer", "Technical") is None
    monkeypatch.setattr(questions, "complete_json", lambda *_, **__: None)
    assert questions.follow_up(q, "short answer", "Technical"), "rule-based follow-up when no LLM"


# ---- research ------------------------------------------------------------------------------

def test_web_search_drops_untrusted_domains(monkeypatch):
    monkeypatch.setattr(research.settings, "tavily_api_key", "test-key")

    def fake_post(*_args, **_kwargs):
        return httpx.Response(200, request=httpx.Request("POST", "https://api.tavily.com/search"), json={"results": [
            {"title": "FPSC notice", "url": "https://www.fpsc.gov.pk/news/1", "content": "x" * 80, "published_date": "2026-11-01"},
            {"title": "Random blog", "url": "https://fpsc.gov.pk.attacker.example/a", "content": "y" * 80},
        ]})

    monkeypatch.setattr(research.httpx, "post", fake_post)
    found = research.search_web(role(role_name="FPSC / PPSC General Recruitment", category="government", requirements="Pakistan affairs"))
    assert found and all(item["url"].startswith("https://www.fpsc.gov.pk/") for item in found)
    assert found[0]["date"] == "2026-11-01"


def test_research_status_is_honest_without_live_sources(monkeypatch):
    monkeypatch.setattr(research.settings, "tavily_api_key", "")
    rows = research.collect_sources(role(role_name="Government Officer", category="government"))
    assert rows and all(r.source_type == "curated" for r in rows)
    status = research.research_status(rows)
    assert status["live_count"] == 0 and "not current news" in status["message"]


@pytest.mark.parametrize("quote,expected", [("built rest apis  in python", True), ("", False), ("REST", False)])
def test_quote_validation(quote, expected):
    assert retrieval.quote_in_text(quote, CV_TEXT) is expected
