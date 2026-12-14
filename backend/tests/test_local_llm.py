"""Local LLM (Ollama) client, Whisper endpoint, background pre-scoring and report summaries.

Ollama and Whisper are replaced with stubs, so these tests run without the models installed.
"""
import json
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

import app.main as main
from app.config import settings
from app.database import Base, SessionLocal, engine
from app.services import assessment, llm, questions, reports, transcription
from app.services.seed import seed_roles
from app.services.speech import analyze_speech

client = TestClient(main.app)


def setup_module():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    seed_roles(db)
    db.close()


def headers(email):
    reg = client.post("/api/auth/register", json={"full_name": "Voice Tester", "email": email, "password": "password123", "accept_terms": True})
    token = client.post("/api/auth/verify-email", json={"token": reg.json()["verification_token"]}).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


class FakeOllama:
    """Records requests; replies from a queue of (status, content)."""

    def __init__(self, *replies):
        self.replies, self.requests = list(replies), []

    def post(self, url, json=None, **_):
        self.requests.append(json)
        status, content = self.replies.pop(0)
        return httpx.Response(status, json={"message": {"content": content}} if status == 200 else {"error": "token repeat limit reached"},
                              request=httpx.Request("POST", url))


@pytest.fixture
def ollama(monkeypatch):
    monkeypatch.setattr(settings, "ollama_url", "http://ollama.test")
    monkeypatch.setattr(llm, "_ollama_ready", lambda model: True)

    def install(*replies):
        fake = FakeOllama(*replies)
        monkeypatch.setattr(llm.httpx, "post", fake.post)
        return fake
    return install


def test_tasks_are_routed_to_their_assigned_models(ollama):
    fake = ollama((200, '{"a": 1}'), (200, '{"b": 2}'))
    assert llm.complete_json("s", "u", task="cv_analysis") == {"a": 1}
    assert llm.complete_json("s", "u", task="summary") == {"b": 2}
    assert [r["model"] for r in fake.requests] == [settings.ollama_main_model, settings.ollama_light_model]
    assert fake.requests[0]["think"] is False and fake.requests[0]["format"] == "json"
    assert llm.last_model("summary") == f"ollama:{settings.ollama_light_model}"


def test_schema_is_sent_and_loops_are_retried_unconstrained(ollama):
    schema = {"type": "object", "properties": {"x": {"type": "string"}}, "required": ["x"]}
    fake = ollama((500, ""), (200, 'Sure! Here it is: {"x": "ok"} Hope that helps.'))
    assert llm.complete_json("s", "u", task="questions", schema=schema) == {"x": "ok"}
    assert fake.requests[0]["format"] == schema
    assert "format" not in fake.requests[1], "the retry runs without constrained decoding"


def test_unusable_reply_returns_none_so_callers_fall_back(ollama):
    ollama((200, "I cannot help with that."))
    assert llm.complete_json("s", "u", task="questions") is None


def test_ollama_down_falls_back_to_nothing_quickly(monkeypatch):
    monkeypatch.setattr(settings, "ollama_url", "http://127.0.0.1:9")  # nothing listens here
    monkeypatch.setattr(llm, "_ollama_checked_at", 0.0)
    assert llm.provider_for("questions") is None
    assert llm.complete_json("s", "u", task="questions") is None


def test_government_interviews_use_their_own_task(monkeypatch):
    seen = []
    monkeypatch.setattr(questions, "complete_json", lambda *a, **k: seen.append(k["task"]))
    role = SimpleNamespace(role_name="FPSC", category="Government", requirements="", description="")
    interview = SimpleNamespace(interview_type="Pakistan Affairs", difficulty="Intermediate", question_source="role")
    questions._from_llm(role, interview, None, None, [], [], 5)
    assert seen == ["government_questions"]


def test_speech_pauses_from_recording():
    stats = analyze_speech("I would first check the indexes. Then the query plan.", 20, pauses=[0.8, 2.6, 3.1], speaking_seconds=6)
    assert stats["words_per_minute"] == 100.0  # 10 words over 6 measured seconds, not the 20 s timer
    assert "2 long pause(s)" in stats["pause_observations"] and "3.1" in stats["pause_observations"]
    assert "needs an audio recording" in analyze_speech("Short answer here.", 10)["pause_observations"]


def _voice_interview(h):
    role = next(x for x in client.get("/api/roles", headers=h).json() if x["role_name"] == "Software Engineer")
    created = client.post("/api/interviews", headers=h, json={"job_role_id": role["id"], "interview_type": "Technical",
                                                                "duration_minutes": 15, "answer_mode": "voice", "question_source": "bank"})
    return created


def test_transcribe_endpoint_requires_consent_and_never_stores_audio(monkeypatch):
    h = headers("voice@example.com")
    client.patch("/api/profile", headers=h, json={"consent_audio": True})
    created = _voice_interview(h)
    assert created.status_code == 200, created.text
    interview_id = created.json()["id"]
    monkeypatch.setattr(transcription, "transcribe", lambda audio, prompt="": {
        "text": "Indexes speed up reads.", "duration_seconds": 3.0, "speaking_seconds": 2.5, "pauses": [2.2],
        "long_pauses": 1, "confidence": 0.9, "model": "whisper-small"})
    ok = client.post(f"/api/interviews/{interview_id}/transcribe", headers=h, files={"audio": ("a.webm", b"fake-audio", "audio/webm")})
    assert ok.status_code == 200 and ok.json()["text"] == "Indexes speed up reads."
    assert client.post(f"/api/interviews/{interview_id}/transcribe", headers=h, files={"audio": ("a.webm", b"", "audio/webm")}).status_code == 400

    monkeypatch.setattr(transcription, "transcribe", lambda audio, prompt="": None)
    assert client.post(f"/api/interviews/{interview_id}/transcribe", headers=h, files={"audio": ("a.webm", b"x", "audio/webm")}).status_code == 503

    other = headers("voice-other@example.com")
    assert client.post(f"/api/interviews/{interview_id}/transcribe", headers=other, files={"audio": ("a.webm", b"x", "audio/webm")}).status_code == 404
    client.patch("/api/profile", headers=h, json={"consent_audio": False})
    assert client.post(f"/api/interviews/{interview_id}/transcribe", headers=h, files={"audio": ("a.webm", b"x", "audio/webm")}).status_code == 403


def test_voice_loudness_and_pitch_give_feedback():
    assert "quiet" in analyze_speech("An answer.", 10, volume_db=-48)["voice_feedback"]
    assert "very loud" in analyze_speech("An answer.", 10, volume_db=-6)["voice_feedback"]
    steady = analyze_speech("An answer.", 10, volume_db=-24, pitch_variation=2.2)
    assert "clear, steady volume" in steady["voice_feedback"] and "varied naturally" in steady["voice_feedback"]
    assert "flat" in analyze_speech("An answer.", 10, pitch_variation=0.8)["voice_feedback"]
    assert analyze_speech("An answer.", 10)["voice_feedback"] == ""  # nothing measured, nothing said


def test_live_pieces_get_the_question_as_prompt_and_voice_measures_are_kept(monkeypatch):
    h = headers("voice-live@example.com")
    client.patch("/api/profile", headers=h, json={"consent_audio": True})
    interview = _voice_interview(h).json()
    prompts = []

    def fake(audio, prompt=""):
        prompts.append(prompt)
        return {"text": "B-tree indexes.", "duration_seconds": 2.0, "speaking_seconds": 1.6, "pauses": [],
                "long_pauses": 0, "confidence": 0.9, "model": "whisper-small"}

    monkeypatch.setattr(transcription, "transcribe", fake)
    question = interview["questions"][0]
    piece = client.post(f"/api/interviews/{interview['id']}/transcribe", headers=h,
                        files={"audio": ("piece.wav", b"RIFF-fake", "audio/wav")},
                        data={"prompt": f"{question['question_text']} I would use"})
    assert piece.status_code == 200 and prompts == [f"{question['question_text']} I would use"]

    sent = client.post(f"/api/interviews/{interview['id']}/answers", headers=h, json={
        "question_id": question["id"], "answer_text": "I would use B-tree indexes on the filtered columns.", "answer_mode": "voice",
        "duration_seconds": 30, "speaking_seconds": 8, "pauses": [0.7, 2.4], "volume_db": -47.5, "pitch_variation": 0.9})
    assert sent.status_code == 200, sent.text
    speech = next(q for q in client.get(f"/api/interviews/{interview['id']}", headers=h).json()["questions"]
                  if q["id"] == question["id"])["response"]["speech"]
    assert speech["volume_db"] == -47.5 and speech["pitch_variation"] == 0.9
    assert "quiet" in speech["voice_feedback"] and "flat" in speech["voice_feedback"]
    bad = client.post(f"/api/interviews/{interview['id']}/answers", headers=h, json={
        "question_id": question["id"], "answer_text": "Again.", "answer_mode": "voice", "volume_db": 5})
    assert bad.status_code == 422  # loudness is in dBFS, never above 0


def test_answers_are_prescored_and_report_gets_a_summary(monkeypatch):
    calls = []

    def fake_score(question, response, category, level=""):
        calls.append(response.answer_text)
        return assessment._score_row(response, {f: 70.0 for f, _ in assessment.RUBRIC.values()}, "model", "Good.", "Outline.", False)
    monkeypatch.setattr(reports, "score_answer", fake_score)
    monkeypatch.setattr(questions, "complete_json", lambda *_, **__: None)
    monkeypatch.setattr(reports, "complete_json", lambda *_, **k: {"summary": "You scored 70 overall. Relevance was steady; next, add one concrete example per answer."} if k.get("task") == "summary" else None)
    monkeypatch.setattr(reports, "last_model", lambda task: "ollama:gemma3:4b")
    monkeypatch.setattr(reports, "llm_available", lambda task: True)
    h = headers("prescore@example.com")
    role = next(x for x in client.get("/api/roles", headers=h).json() if x["role_name"] == "Software Engineer")
    interview = client.post("/api/interviews", headers=h, json={"job_role_id": role["id"], "interview_type": "Technical",
                                                                  "duration_minutes": 15, "answer_mode": "text", "question_source": "bank"}).json()
    q = interview["questions"][0]
    answer = "An index is a B-tree that speeds up lookups at the cost of slower writes, so I add them for frequent filters."
    client.post(f"/api/interviews/{interview['id']}/answers", headers=h, json={"question_id": q["id"], "answer_text": answer})
    reports._prescore_pool.submit(lambda: None).result()  # wait for the background worker
    assert calls == [answer]
    done = client.post(f"/api/interviews/{interview['id']}/complete", headers=h).json()
    assert calls == [answer], "completion reused the background score instead of scoring again"
    reports._prescore_pool.submit(lambda: None).result()  # the summary is written after completion
    report = client.get(f"/api/interviews/reports/{done['report_id']}", headers=h).json()
    assert report["summary"]["text"].startswith("You scored 70") and report["summary"]["model"] == "ollama:gemma3:4b"


def test_summary_cleanup_handles_runaway_model_output():
    # Observed with Gemma 3 4B: a curly quote "closes" the JSON string, then the text repeats until cut off.
    raw = ("You scored 48.1 overall. Clarity was your strongest area. Next, revise authentication.”} 1} "
           "You scored 48.1 overall. Clarity was your strongest area. Next, rev")
    assert reports.clean_summary(raw) == "You scored 48.1 overall. Clarity was your strongest area. Next, revise authentication."
    assert reports.clean_summary("One. One. Two. Three. Four. Five.") == "One. Two. Three. Four."


def test_ai_status_reports_components_without_loading_models(monkeypatch):
    h = headers("status@example.com")
    assert client.get("/api/ai-status").status_code == 401
    monkeypatch.setattr(llm, "_ollama_ready", lambda model: model == settings.ollama_main_model)
    monkeypatch.setattr(llm, "_ollama_models", {settings.ollama_main_model})
    body = client.get("/api/ai-status", headers=h).json()
    models = {m["role"]: m for m in body["language_models"]["models"]}
    assert models["main"]["installed"] and not models["light"]["installed"]
    assert "cv_analysis" in models["main"]["tasks"] and "summary" in models["light"]["tasks"]
    assert body["speech"]["loaded"] is False  # the status check must not load Whisper
    assert body["answer_scorer"] == "model"


def test_wikipedia_requests_carry_a_contact(monkeypatch):
    from app.services import research
    monkeypatch.setattr(settings, "http_contact", "https://example.org/project")
    assert "+https://example.org/project;" in research.user_agent()
    monkeypatch.setattr(settings, "http_contact", "")
    assert "+" not in research.user_agent()


def _pending_report(email):
    """A finished interview whose report summary is still marked "pending"."""
    h = headers(email)
    role = next(x for x in client.get("/api/roles", headers=h).json() if x["role_name"] == "Software Engineer")
    interview = client.post("/api/interviews", headers=h, json={"job_role_id": role["id"], "interview_type": "Technical",
                                                                  "duration_minutes": 15, "answer_mode": "text", "question_source": "bank"}).json()
    q = interview["questions"][0]
    client.post(f"/api/interviews/{interview['id']}/answers", headers=h, json={"question_id": q["id"], "answer_text": "Indexes speed up reads at the cost of slower writes, so I add them for frequent filters."})
    reports._prescore_pool.submit(lambda: None).result()
    done = client.post(f"/api/interviews/{interview['id']}/complete", headers=h).json()
    reports._prescore_pool.submit(lambda: None).result()
    db = SessionLocal()
    try:
        report = db.get(reports.Report, done["report_id"])
        content = json.loads(report.report_content)
        content["summary"] = {"status": "pending"}
        report.report_content = json.dumps(content)
        db.commit()
    finally:
        db.close()
    return h, done["report_id"]


def test_a_failed_summary_does_not_stay_pending(monkeypatch):
    monkeypatch.setattr(questions, "complete_json", lambda *_, **__: None)
    monkeypatch.setattr(reports, "complete_json", lambda *_, **__: None)
    h, report_id = _pending_report("summary-fail@example.com")

    def broken(content):
        raise RuntimeError("model crashed")
    monkeypatch.setattr(reports, "_summary", broken)
    reports._add_summary(report_id)
    assert client.get(f"/api/interviews/reports/{report_id}", headers=h).json()["summary"] is None


def test_pending_summaries_are_rewritten_or_dropped_at_startup(monkeypatch):
    monkeypatch.setattr(questions, "complete_json", lambda *_, **__: None)
    monkeypatch.setattr(reports, "complete_json", lambda *_, **k: {"summary": "You scored steadily; next, add one concrete example to every answer you give."} if k.get("task") == "summary" else None)
    monkeypatch.setattr(reports, "last_model", lambda task: "ollama:gemma3:4b")
    h, report_id = _pending_report("summary-resume@example.com")
    monkeypatch.setattr(reports, "llm_available", lambda task: True)
    reports.resume_pending_summaries()
    reports._prescore_pool.submit(lambda: None).result()
    assert client.get(f"/api/interviews/reports/{report_id}", headers=h).json()["summary"]["text"].startswith("You scored")

    h, report_id = _pending_report("summary-drop@example.com")
    monkeypatch.setattr(reports, "llm_available", lambda task: False)
    reports.resume_pending_summaries()
    assert client.get(f"/api/interviews/reports/{report_id}", headers=h).json()["summary"] is None


def test_an_old_pending_summary_is_not_shown_as_in_progress(monkeypatch):
    from datetime import datetime, timedelta, timezone
    monkeypatch.setattr(questions, "complete_json", lambda *_, **__: None)
    monkeypatch.setattr(reports, "complete_json", lambda *_, **__: None)
    h, report_id = _pending_report("summary-stale@example.com")
    assert client.get(f"/api/interviews/reports/{report_id}", headers=h).json()["summary"] == {"status": "pending"}
    db = SessionLocal()
    try:
        report = db.get(reports.Report, report_id)
        report.generated_at = datetime.now(timezone.utc) - timedelta(minutes=reports.SUMMARY_STALE_MINUTES + 1)
        db.commit()
    finally:
        db.close()
    assert client.get(f"/api/interviews/reports/{report_id}", headers=h).json()["summary"] is None
