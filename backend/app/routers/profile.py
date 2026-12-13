from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.database import get_db
from app.deps import get_current_user
from app.models import JobRole, User
from app.services import presence
from app.security import create_access_token, hash_password, verify_password

EXPERIENCE_LEVELS = {"Student", "Fresh graduate", "Entry level", "Experienced"}

router = APIRouter(prefix="/api/profile", tags=["profile"])


class ProfileIn(BaseModel):
    full_name: str | None = Field(default=None, min_length=2, max_length=150)
    education: str | None = Field(default=None, max_length=255)
    field_of_study: str | None = Field(default=None, max_length=255)
    experience_level: str | None = Field(default=None, max_length=50)
    preferred_category: str | None = Field(default=None, max_length=50)
    target_role_id: str | None = Field(default=None, max_length=36)
    consent_audio: bool | None = None
    consent_video: bool | None = None
    consent_profile_analysis: bool | None = None
    theme: str | None = Field(default=None, max_length=20)
    notify_email: bool | None = None
    practice_reminders: bool | None = None
    professional_summary: str | None = Field(default=None, max_length=4000)
    profile_links: str | None = Field(default=None, max_length=2000)


class PasswordIn(BaseModel):
    current_password: str
    new_password: str = Field(min_length=8, max_length=128)


@router.patch("")
def update_profile(body: ProfileIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    data = body.model_dump(exclude_unset=True)
    if data.get("preferred_category") and data["preferred_category"] not in {"technical", "government"}:
        raise HTTPException(400, "Preferred category must be technical or government")
    if data.get("theme") and data["theme"] not in {"auto", "light", "dark"}:
        raise HTTPException(400, "Unknown theme")
    if data.get("experience_level") and data["experience_level"] not in EXPERIENCE_LEVELS:
        raise HTTPException(400, "Unknown experience level")
    if "target_role_id" in data:
        if data["target_role_id"] and not db.get(JobRole, data["target_role_id"]):
            raise HTTPException(400, "Select a valid job role")
        user.target_role_id = data.pop("target_role_id") or None
    for key, value in data.items():
        if value is None:
            # null clears an optional text field; it never blanks the name or a boolean setting.
            if key == "full_name" or not isinstance(getattr(user, key), str):
                continue
            value = ""
        setattr(user, key, value.strip() if isinstance(value, str) else value)
    db.commit()
    db.refresh(user)
    from app.routers.auth import _public_user

    return _public_user(user)


@router.post("/password")
def change_password(body: PasswordIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if not verify_password(body.current_password, user.password_hash):
        raise HTTPException(400, "Current password is incorrect")
    user.password_hash = hash_password(body.new_password)
    # Signs out every other session; this one continues with the new token.
    user.token_version = (user.token_version or 0) + 1
    db.commit()
    return {"message": "Password updated. Other sessions were signed out.", "access_token": create_access_token(user.id, user.token_version)}


@router.get("/export")
def export_data(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Everything stored about the signed-in account, in one JSON document (uploaded files are listed, not embedded)."""
    from app.models import Interview, Notification, Resume, SupportMessage, Syllabus
    from app.routers.auth import _public_user
    from app.services.documents import loads

    def when(value):
        return value.isoformat() if value else None

    def answer(q):
        r = q.response
        out = {"question": q.question_text, "category": q.category, "topic": q.topic, "difficulty": q.difficulty,
               "follow_up": q.is_followup, "source": q.source_title, "answer": None}
        if r:
            out["answer"] = {
                "text": r.answer_text, "mode": r.answer_mode, "duration_seconds": r.duration_seconds, "submitted_at": when(r.submitted_at),
                "scores": [{"relevance": s.relevance, "accuracy": s.accuracy, "completeness": s.completeness,
                            "communication": s.communication, "subject_knowledge": s.subject_knowledge, "clarity": s.clarity,
                            "method": s.method, "feedback": s.comments, "suggested_rewrite": s.rewrite} for s in r.scores],
                "speech": {"words_per_minute": r.speech.words_per_minute, "filler_count": r.speech.filler_count,
                           "pace": r.speech.pace_feedback, "clarity": r.speech.clarity_feedback,
                           "volume_db": r.speech.volume_db, "pitch_variation_semitones": r.speech.pitch_variation,
                           "voice": r.speech.voice_feedback} if r.speech else None,
                "camera_coaching": {**{f: getattr(r.presence, f) for f in presence.FIELDS}, "seconds_watched": r.presence.seconds,
                                    "feedback": r.presence.feedback} if r.presence else None,
            }
        return out

    resumes = db.query(Resume).filter(Resume.user_id == user.id).all()
    syllabi = db.query(Syllabus).filter(Syllabus.user_id == user.id).all()
    interviews = db.query(Interview).filter(Interview.user_id == user.id).all()
    return {
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "profile": {**_public_user(user), "terms_version": user.terms_version, "terms_accepted_at": when(user.terms_accepted_at)},
        "resumes": [{
            "file_name": r.file_name, "uploaded_at": when(r.uploaded_at), "extracted_text": r.extracted_text,
            "analyses": [{"role": a.role.role_name if a.role else "", "match_score": a.match_score, "method": a.method,
                          "strengths": loads(a.strengths, []), "improvement_areas": loads(a.improvement_areas, []),
                          "missing_skills": loads(a.missing_skills, []), "suggestions": loads(a.suggestions, []),
                          "created_at": when(a.created_at)} for a in r.analyses],
        } for r in resumes],
        "study_material": [{"title": s.title, "file_name": s.file_name, "uploaded_at": when(s.uploaded_at),
                            "subjects": loads(s.subjects_json, []), "topics": loads(s.topics_json, [])} for s in syllabi],
        "interviews": [{
            "role": i.role.role_name if i.role else "", "type": i.interview_type, "difficulty": i.difficulty,
            "status": i.status, "answer_mode": i.answer_mode, "scheduled_at": when(i.scheduled_at),
            "started_at": when(i.started_at), "completed_at": when(i.completed_at),
            "questions": [answer(q) for q in sorted(i.questions, key=lambda q: (q.order_index, q.is_followup))],
            "assessment": {"overall_score": i.assessment.overall_score, "feedback": i.assessment.feedback,
                           "criteria": {d.criterion: d.score for d in i.assessment.details},
                           "report": loads(i.assessment.report.report_content, {}) if i.assessment.report else None}
            if i.assessment else None,
        } for i in interviews],
        "notifications": [{"message": n.message, "created_at": when(n.created_at)}
                          for n in db.query(Notification).filter(Notification.user_id == user.id).all()],
        "support_messages": [{"subject": m.subject, "message": m.body, "created_at": when(m.created_at)}
                             for m in db.query(SupportMessage).filter(SupportMessage.user_id == user.id).all()],
    }


@router.delete("")
def delete_account(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    from app.models import SupportMessage

    # File blobs are outside the relational cascade; remove them before deleting references.
    for resume in user.resumes:
        if resume.file_path:
            Path(resume.file_path).unlink(missing_ok=True)
    for syllabus in user.syllabi:
        if syllabus.file_path:
            Path(syllabus.file_path).unlink(missing_ok=True)
    for interview in user.interviews:
        report = interview.assessment.report if interview.assessment else None
        if report and report.pdf_path:
            Path(report.pdf_path).unlink(missing_ok=True)
    db.query(SupportMessage).filter(SupportMessage.user_id == user.id).delete(synchronize_session=False)
    db.delete(user)
    db.commit()
    return {"message": "Account and related records were deleted"}
