from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session, joinedload

from app.config import settings
from app.database import get_db
from app.deps import get_current_user
from app.models import AnswerScore, Interview, InterviewResponse, Notification, Question, SupportMessage, User
from app.ml import models as ml
from app.services import llm, transcription
from app.services.assessment import RUBRIC, answer_average

router = APIRouter(prefix="/api", tags=["dashboard"])


class SupportIn(BaseModel):
    subject: str = Field(min_length=3, max_length=200)
    body: str = Field(min_length=10, max_length=4000)

    @field_validator("subject", "body", mode="before")
    @classmethod
    def trim_text(cls, value):
        return value.strip() if isinstance(value, str) else value


def _reminders(db: Session, user: User):
    if not user.practice_reminders and not user.notify_email:
        return
    now = datetime.now(timezone.utc)
    soon = (
        db.query(Interview)
        .options(joinedload(Interview.role))
        .filter(Interview.user_id == user.id, Interview.status == "scheduled", Interview.reminder_sent.is_(False))
        .all()
    )
    for row in soon:
        if not row.scheduled_at:
            continue
        when = row.scheduled_at if row.scheduled_at.tzinfo else row.scheduled_at.replace(tzinfo=timezone.utc)
        if now <= when <= now + timedelta(hours=24):
            db.add(Notification(user_id=user.id, message=f"Reminder: {row.role.role_name} interview is coming up.", link="/history"))
            row.reminder_sent = True
    db.commit()


def _topic_progress(db: Session, user: User, limit: int = 6) -> list[dict]:
    """Average answer score per question topic across completed interviews, weakest first."""
    rows = (
        db.query(Question.topic, AnswerScore)
        .join(InterviewResponse, InterviewResponse.question_id == Question.id)
        .join(AnswerScore, AnswerScore.response_id == InterviewResponse.id)
        .join(Interview, Interview.id == Question.interview_id)
        .filter(Interview.user_id == user.id, Interview.status == "completed")
        .all()
    )
    by_topic: dict[str, list[float]] = {}
    for topic, score in rows:
        if topic:
            by_topic.setdefault(topic, []).append(answer_average(score))
    out = [{"topic": t, "score": round(sum(v) / len(v), 1), "answers": len(v)} for t, v in by_topic.items()]
    return sorted(out, key=lambda item: item["score"])[:limit]


@router.get("/dashboard")
def dashboard(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _reminders(db, user)
    rows = (
        db.query(Interview)
        .options(joinedload(Interview.role), joinedload(Interview.assessment), joinedload(Interview.questions))
        .filter(Interview.user_id == user.id)
        .all()
    )
    completed = [r for r in rows if r.status == "completed" and r.assessment]
    scores = [r.assessment.overall_score for r in completed]
    by_type: dict[str, list[float]] = {}
    for row in completed:
        by_type.setdefault(row.interview_type, []).append(row.assessment.overall_score)
    category_scores = [
        {"category": name, "score": round(sum(vals) / len(vals), 1)} for name, vals in by_type.items()
    ]
    criterion = {name: [] for name in RUBRIC}
    for row in completed:
        for detail in row.assessment.details:
            if detail.criterion in criterion:
                criterion[detail.criterion].append(detail.score)
    weak = []
    for name, vals in criterion.items():
        if vals:
            weak.append({"name": name, "score": round(sum(vals) / len(vals), 1)})
    weak.sort(key=lambda x: x["score"])
    topics = _topic_progress(db, user)
    by_role: dict[str, list[float]] = {}
    for row in completed:
        by_role.setdefault(row.role.role_name if row.role else "Other", []).append(row.assessment.overall_score)
    role_scores = [{"role": name, "score": round(sum(v) / len(v), 1), "sessions": len(v)} for name, v in by_role.items()]
    recent = sorted(rows, key=lambda r: r.completed_at or r.started_at or r.scheduled_at or datetime.min.replace(tzinfo=timezone.utc), reverse=True)[:5]
    upcoming = [r for r in rows if r.status == "scheduled"]
    trend = [
        {"label": (r.completed_at.date().isoformat() if r.completed_at else ""), "score": r.assessment.overall_score}
        for r in sorted(completed, key=lambda r: r.completed_at or datetime.min.replace(tzinfo=timezone.utc))
    ]
    return {
        "full_name": user.full_name,
        "total": len(rows),
        "completed": len(completed),
        "average_score": round(sum(scores) / len(scores), 1) if scores else None,
        "latest_score": sorted(completed, key=lambda r: r.completed_at or datetime.min.replace(tzinfo=timezone.utc))[-1].assessment.overall_score if completed else None,
        "delta": round(trend[-1]["score"] - trend[0]["score"], 1) if len(trend) >= 2 else None,
        "trend": trend,
        "categories": category_scores,
        "focus": weak[:3],
        "topics": topics,
        "roles": sorted(role_scores, key=lambda r: -r["sessions"]),
        "resume_ready": any(r.is_active and r.status == "processed" for r in user.resumes),
        "recent": [
            {
                "id": r.id,
                "role_name": r.role.role_name if r.role else "",
                "interview_type": r.interview_type,
                "status": "Ready" if r.assessment else r.status,
                "when": (r.completed_at or r.started_at or r.scheduled_at).isoformat() if (r.completed_at or r.started_at or r.scheduled_at) else None,
                "score": r.assessment.overall_score if r.assessment else None,
                "report_id": r.assessment.report.id if r.assessment and r.assessment.report else None,
                "duration_minutes": r.duration_minutes,
            }
            for r in recent
        ],
        "upcoming": [
            {
                "id": r.id,
                "role_name": r.role.role_name if r.role else "",
                "scheduled_at": r.scheduled_at.isoformat() if r.scheduled_at else None,
                "interview_type": r.interview_type,
            }
            for r in upcoming
        ],
    }


@router.get("/notifications")
def notifications(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = (
        db.query(Notification)
        .filter(Notification.user_id == user.id)
        .order_by(Notification.created_at.desc())
        .limit(20)
        .all()
    )
    return [
        {"id": n.id, "message": n.message, "link": n.link, "read": n.read, "created_at": n.created_at.isoformat()}
        for n in rows
    ]


@router.post("/notifications/{note_id}/read")
def mark_read(note_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    row = db.get(Notification, note_id)
    if row and row.user_id == user.id:
        row.read = True
        db.commit()
    return {"ok": True}


@router.post("/support")
def support(body: SupportIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    db.add(SupportMessage(user_id=user.id, email=user.email, subject=body.subject.strip(), body=body.body.strip()))
    db.commit()
    return {"message": "Message saved with your account email for follow-up."}


@router.get("/ai-status")
def ai_status(user: User = Depends(get_current_user)):
    """Which AI components are active, so the UI can say what produced its results."""
    return {
        "language_models": llm.local_status(),
        "cloud_llm": llm.cloud_label(),
        "cloud_when_local_busy": bool(llm.cloud_providers()) and settings.cloud_when_local_busy,
        "speech": transcription.status(),
        "trained_models": ml.status(),
        "answer_scorer": "llm" if settings.answer_scorer == "llm" and llm.llm_available("evaluation") else "model",
        "live_research": {"wikipedia": bool(settings.http_contact), "web_search": bool(settings.tavily_api_key)},
    }


@router.get("/health")
def health():
    """For uptime monitors and the container health check: 200 only when the database answers. No details leak."""
    from sqlalchemy import text

    from app.database import engine

    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except Exception:
        return JSONResponse({"status": "unavailable"}, status_code=503)
    return {"status": "ok"}


@router.get("/progress/{progress_id}")
def live_progress(progress_id: str, user: User = Depends(get_current_user)):
    """Steps of a slow request this account started with an X-Progress-Id header."""
    from app.services import progress

    state = progress.read(progress_id, user.id)
    if state is None:
        raise HTTPException(404, "No progress for this request yet")
    return state


@router.get("/practice-plan")
def practice_plan(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Retry queue (spaced repetition), recommended next session, weekly goal and streak."""
    from app.services.practice_plan import plan

    return plan(db, user)
