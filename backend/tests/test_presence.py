"""Camera coaching: numbers measured in the browser are stored only with camera consent, turned into plain feedback,
and reported apart from the score."""
from types import SimpleNamespace

from fastapi.testclient import TestClient

import app.main as main
from app.database import Base, SessionLocal, engine
from app.services import presence
from app.services.seed import seed_roles

client = TestClient(main.app)

STEADY = {"seconds": 40, "face_visible": 0.98, "other_person": 0, "eye_contact": 0.82, "looking_down": 0.05,
          "head_movement": 8.0, "upright": 0.9, "gesturing": 0.3, "face_touches": 0, "smiling": 0.2, "brow_tension": 0.1}
RESTLESS = {"seconds": 30, "face_visible": 0.7, "other_person": 0.2, "eye_contact": 0.3, "looking_down": 0.45,
            "head_movement": 42.0, "upright": 0.4, "gesturing": 0.8, "face_touches": 3, "smiling": 0.0, "brow_tension": 0.6}


def setup_module():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    seed_roles(db)
    db.close()


def headers(email):
    reg = client.post("/api/auth/register", json={"full_name": "Camera Tester", "email": email, "password": "password123", "accept_terms": True})
    token = client.post("/api/auth/verify-email", json={"token": reg.json()["verification_token"]}).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def interview(h):
    role = next(x for x in client.get("/api/roles", headers=h).json() if x["role_name"] == "Software Engineer")
    created = client.post("/api/interviews", headers=h, json={"job_role_id": role["id"], "interview_type": "Technical",
                                                                "duration_minutes": 15, "answer_mode": "text", "question_source": "bank"})
    assert created.status_code == 200, created.text
    return created.json()


ANSWER = ("I would profile the slow query first, add a composite index on the filtered columns, and check the plan again. "
          "On my last project this cut the report page from four seconds to under one.")


def test_notes_describe_what_was_seen_without_inferring_feelings():
    good = presence.notes(STEADY)
    assert good == ["You faced the camera 82% of the time: good eye contact."]
    bad = " ".join(presence.notes(RESTLESS))
    for seen in ("Another face", "out of the frame for 30%", "only 30%", "looked down for 45%", "head moved a lot",
                 "upright 40%", "almost all the time", "touched your face 3 times", "rarely smiled", "brow was lowered"):
        assert seen in bad, seen
    for word in ("nervous", "anxious", "confident person", "emotion", "honest", "lying"):
        assert word not in bad.lower()
    assert presence.notes({}) == []


def test_summary_weights_answers_by_time_watched():
    rows = [SimpleNamespace(**STEADY), SimpleNamespace(**RESTLESS), None]
    out = presence.summary(rows)
    assert out["answers"] == 2 and out["seconds"] == 70
    assert out["eye_contact"] == round((0.82 * 40 + 0.3 * 30) / 70, 3)
    assert out["face_touches"] == 3
    # Three touches over two answers is under the per-answer threshold, so the summary does not flag it.
    assert not any("touched" in tip for tip in out["feedback"])
    assert presence.summary([None]) is None


def test_camera_numbers_need_consent_and_stay_out_of_the_score():
    h = headers("camera@example.com")
    run = interview(h)
    first, second = run["questions"][0], run["questions"][1]
    sent = client.post(f"/api/interviews/{run['id']}/answers", headers=h, json={
        "question_id": first["id"], "answer_text": ANSWER, "answer_mode": "text", "duration_seconds": 40, "presence": RESTLESS})
    assert sent.status_code == 200, sent.text
    stored = lambda qid: next(q for q in client.get(f"/api/interviews/{run['id']}", headers=h).json()["questions"]  # noqa: E731
                              if q["id"] == qid)["response"]["presence"]
    assert stored(first["id"]) is None  # no camera consent: the numbers are dropped

    assert client.patch("/api/profile", headers=h, json={"consent_video": True}).status_code == 200
    bad = client.post(f"/api/interviews/{run['id']}/answers", headers=h, json={
        "question_id": first["id"], "answer_text": ANSWER, "answer_mode": "text", "presence": {**STEADY, "eye_contact": 1.5}})
    assert bad.status_code == 422
    for q, measured in ((first, STEADY), (second, RESTLESS)):
        sent = client.post(f"/api/interviews/{run['id']}/answers", headers=h, json={
            "question_id": q["id"], "answer_text": ANSWER, "answer_mode": "text", "duration_seconds": 40, "presence": measured})
        assert sent.status_code == 200, sent.text
    kept = stored(second["id"])
    assert kept["eye_contact"] == 0.3 and kept["face_touches"] == 3 and any("looked down" in t for t in kept["feedback"])

    # Answering again replaces the numbers rather than adding a second row.
    again = client.post(f"/api/interviews/{run['id']}/answers", headers=h, json={
        "question_id": second["id"], "answer_text": ANSWER, "answer_mode": "text", "presence": STEADY})
    assert again.status_code == 200 and stored(second["id"])["eye_contact"] == 0.82

    done = client.post(f"/api/interviews/{run['id']}/complete", headers=h)
    assert done.status_code == 200, done.text
    report = client.get(f"/api/interviews/reports/{done.json()['report_id']}", headers=h).json()
    assert report["presence"]["answers"] == 2 and report["presence"]["eye_contact"] == 0.82
    answered = [a for a in report["answers"] if a["presence"] is not None]
    assert len(answered) == 2
    # The score reads the answer, never the camera: the criteria are the six answer criteria only.
    assert [d["criterion"] for d in report["details"]] == [r["criterion"] for r in report["rubric"]]
    assert not any(word in str(report["details"]).lower() for word in ("camera", "eye contact", "posture", "smil"))
    assert client.get(f"/api/interviews/reports/{done.json()['report_id']}/pdf", headers=h).status_code == 200
    export = client.get("/api/profile/export", headers=h).json()
    assert "camera_coaching" in str(export) and "0.82" in str(export)
