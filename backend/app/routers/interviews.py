import json
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session, joinedload

from app.database import get_db
from app.deps import get_current_user
from app.models import (
    AnswerScore,
    Assessment,
    DeliverySample,
    Interview,
    InterviewResponse,
    JobRole,
    Notification,
    Question,
    Report,
    ResearchSource,
    Resume,
    SpeechAnalysis,
    Syllabus,
    User,
)
from app.services.assessment import build_assessment, score_answer
from app.services.documents import dumps, loads
from app.services.questions import build_questions, follow_up
from app.services.reports_pdf import write_report_pdf
from app.services.speech import analyze_speech

router = APIRouter(prefix="/api/interviews", tags=["interviews"])


class InterviewIn(BaseModel):
    job_role_id: str
    interview_type: str
    difficulty: str = "Intermediate"
    duration_minutes: int = 25
    answer_mode: str = "text"
    coding_language: str = "JavaScript"
    question_source: str = "mixed"
    syllabus_id: str | None = None
    resume_id: str | None = None
    selected_topics: list[str] = []
    scheduled_at: datetime | None = None
    start_now: bool = True


class AnswerIn(BaseModel):
    question_id: str
    answer_text: str = Field(min_length=1, max_length=12000)
    answer_mode: str = "text"
    duration_seconds: int = Field(default=0, ge=0, le=7200)
    transcript_confidence: float = Field(default=1.0, ge=0, le=1)


class DeliveryIn(BaseModel):
    brightness: float = Field(default=0, ge=0, le=1)
    motion: float = Field(default=0, ge=0, le=100)
    face_detected: bool = False
    face_centered: bool = False


class RescheduleIn(BaseModel):
    scheduled_at: datetime


def _owned(db: Session, interview_id: str, user: User) -> Interview:
    row = (
        db.query(Interview)
        .options(joinedload(Interview.role), joinedload(Interview.questions).joinedload(Question.response).joinedload(InterviewResponse.speech))
        .filter(Interview.id == interview_id, Interview.user_id == user.id)
        .first()
    )
    if not row:
        raise HTTPException(404, "Interview not found")
    return row


def _question_out(q: Question) -> dict:
    response = None
    if q.response:
        speech = None
        if q.response.speech:
            speech = {
                "words_per_minute": q.response.speech.words_per_minute,
                "filler_count": q.response.speech.filler_count,
                "clarity_feedback": q.response.speech.clarity_feedback,
                "pace_feedback": q.response.speech.pace_feedback,
                "pause_observations": q.response.speech.pause_observations,
                "filler_word_observations": q.response.speech.filler_word_observations,
            }
        response = {
            "id": q.response.id,
            "answer_text": q.response.answer_text,
            "answer_mode": q.response.answer_mode,
            "duration_seconds": q.response.duration_seconds,
            "submitted_at": q.response.submitted_at.isoformat(),
            "speech": speech,
        }
    return {
        "id": q.id,
        "question_text": q.question_text,
        "category": q.category,
        "difficulty": q.difficulty,
        "topic": q.topic,
        "source_title": q.source_title,
        "source_url": q.source_url,
        "is_followup": q.is_followup,
        "parent_question_id": q.parent_question_id,
        "is_coding": q.is_coding,
        "code_example": q.code_example,
        "order_index": q.order_index,
        "response": response,
    }


def _interview_out(row: Interview, include_questions: bool = False) -> dict:
    answered = sum(1 for q in row.questions if q.response)
    data = {
        "id": row.id,
        "role_name": row.role.role_name if row.role else "",
        "job_role_id": row.job_role_id,
        "interview_type": row.interview_type,
        "difficulty": row.difficulty,
        "duration_minutes": row.duration_minutes,
        "answer_mode": row.answer_mode,
        "coding_language": row.coding_language,
        "question_source": row.question_source,
        "status": _display_status(row),
        "raw_status": row.status,
        "scheduled_at": row.scheduled_at.isoformat() if row.scheduled_at else None,
        "started_at": row.started_at.isoformat() if row.started_at else None,
        "completed_at": row.completed_at.isoformat() if row.completed_at else None,
        "question_count": len([q for q in row.questions if not q.is_followup]),
        "answered_count": answered,
        "syllabus_id": row.syllabus_id,
        "resume_id": row.resume_id,
    }
    if include_questions:
        data["questions"] = [_question_out(q) for q in sorted(row.questions, key=lambda q: (q.order_index, q.is_followup))]
    if row.assessment:
        data["overall_score"] = row.assessment.overall_score
        data["report_id"] = row.assessment.report.id if row.assessment.report else None
    else:
        data["overall_score"] = None
        data["report_id"] = None
    return data


def _display_status(row: Interview) -> str:
    if row.status == "completed" and row.assessment:
        return "Ready"
    if row.status == "completed":
        return "Processing"
    if row.status == "cancelled":
        return "Incomplete"
    if row.status == "in_progress":
        return "In progress"
    if row.status == "paused":
        return "Paused"
    return "Scheduled"


@router.get("")
def list_interviews(
    q: str = "",
    status: str = "all",
    sort: str = "newest",
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    rows = (
        db.query(Interview)
        .options(joinedload(Interview.role), joinedload(Interview.questions), joinedload(Interview.assessment).joinedload(Assessment.report))
        .filter(Interview.user_id == user.id)
        .all()
    )
    items = [_interview_out(r) for r in rows]
    if q:
        needle = q.lower()
        items = [i for i in items if needle in i["role_name"].lower() or needle in i["interview_type"].lower()]
    if status != "all":
        items = [i for i in items if i["status"] == status]
    items.sort(key=lambda i: i["started_at"] or i["scheduled_at"] or "", reverse=sort != "oldest")
    return items


@router.post("")
def create_interview(body: InterviewIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    role = db.get(JobRole, body.job_role_id)
    if not role:
        raise HTTPException(400, "Select a valid job role")
    if body.interview_type not in {
        "Technical",
        "Behavioral",
        "Mixed",
        "Coding challenge",
        "System design",
        "HR / General",
        "Role knowledge",
        "Case study",
        "Government",
        "Pakistan Affairs",
        "General Knowledge",
        "Current Affairs",
        "Situational judgment",
    }:
        raise HTTPException(400, "Unknown interview type")
    if body.difficulty not in {"Beginner", "Intermediate", "Advanced"}:
        raise HTTPException(400, "Unknown difficulty")
    if body.duration_minutes not in {15, 25, 40}:
        raise HTTPException(400, "Duration must be 15, 25, or 40 minutes")
    if body.answer_mode not in {"video", "voice", "text"}:
        raise HTTPException(400, "Unknown answer format")
    if body.answer_mode == "video":
        raise HTTPException(400, "Video interviews are not available yet")
    if body.answer_mode == "voice" and not user.consent_audio:
        raise HTTPException(400, "Allow voice input in Settings before a voice or video interview")
    if body.question_source not in {"mixed", "role", "syllabus", "bank"}:
        raise HTTPException(400, "Unknown question source")
    if body.coding_language not in {"JavaScript", "Python", "Java", "C++"}:
        raise HTTPException(400, "Unknown coding language")
    if len(body.selected_topics) > 24 or any(len(t) > 150 for t in body.selected_topics):
        raise HTTPException(400, "Choose up to 24 topics")
    scheduled_at = body.scheduled_at
    if not body.start_now:
        if scheduled_at is None:
            raise HTTPException(400, "Choose a date and time for the scheduled interview")
        if scheduled_at.tzinfo is None:
            scheduled_at = scheduled_at.replace(tzinfo=timezone.utc)
        if scheduled_at <= datetime.now(timezone.utc):
            raise HTTPException(400, "Choose a future date and time")
    syllabus = None
    if body.syllabus_id:
        syllabus = db.get(Syllabus, body.syllabus_id)
        if not syllabus or syllabus.user_id != user.id:
            raise HTTPException(400, "Study material not found")
        available = set(loads(syllabus.topics_json, []))
        if any(topic not in available for topic in body.selected_topics):
            raise HTTPException(400, "Choose topics from the uploaded study material")
    resume = None
    if body.resume_id:
        resume = db.get(Resume, body.resume_id)
        if not resume or resume.user_id != user.id:
            raise HTTPException(400, "Resume not found")
    if body.question_source == "syllabus" and not syllabus:
        raise HTTPException(400, "Upload study material or choose another question source")
    sources = (
        db.query(ResearchSource)
        .filter(ResearchSource.job_role_id == role.id, ResearchSource.user_id == user.id)
        .all()
    )
    stale_before = datetime.now(timezone.utc) - timedelta(days=1)
    is_stale = any((s.retrieved_at if s.retrieved_at.tzinfo else s.retrieved_at.replace(tzinfo=timezone.utc)) < stale_before for s in sources)
    if body.question_source in {"role", "mixed"} and (not sources or is_stale):
        from app.services.research import collect_sources

        for old in sources:
            db.delete(old)
        sources = collect_sources(role, user.id)
        for source in sources:
            db.add(source)
        db.flush()
    status = "in_progress" if body.start_now else "scheduled"
    interview = Interview(
        user_id=user.id,
        job_role_id=role.id,
        syllabus_id=syllabus.id if syllabus else None,
        resume_id=resume.id if resume else None,
        interview_type=body.interview_type,
        difficulty=body.difficulty,
        duration_minutes=body.duration_minutes,
        answer_mode=body.answer_mode,
        coding_language=body.coding_language,
        question_source=body.question_source,
        status=status,
        scheduled_at=scheduled_at,
        started_at=datetime.now(timezone.utc) if body.start_now else None,
        selected_topics=dumps(body.selected_topics),
    )
    db.add(interview)
    db.flush()
    questions = build_questions(interview, role, resume, syllabus, sources)
    if not questions:
        raise HTTPException(503, "Questions could not be generated. Try again.")
    for question in questions:
        db.add(question)
    if not body.start_now:
        db.add(
            Notification(
                user_id=user.id,
                message=f"Interview scheduled: {role.role_name}.",
                link="/history",
            )
        )
    db.commit()
    db.refresh(interview)
    return _interview_out(_owned(db, interview.id, user), include_questions=True)


@router.get("/{interview_id}")
def get_interview(interview_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return _interview_out(_owned(db, interview_id, user), include_questions=True)


@router.post("/{interview_id}/start")
def start_interview(interview_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    row = _owned(db, interview_id, user)
    if row.status == "completed":
        raise HTTPException(400, "This interview is already complete")
    if row.status == "cancelled":
        raise HTTPException(400, "This interview was ended")
    row.status = "in_progress"
    row.started_at = row.started_at or datetime.now(timezone.utc)
    db.commit()
    return _interview_out(_owned(db, interview_id, user), include_questions=True)


@router.post("/{interview_id}/pause")
def pause_interview(interview_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    row = _owned(db, interview_id, user)
    if row.status != "in_progress":
        raise HTTPException(400, "Only an in-progress interview can be paused")
    row.status = "paused"
    db.commit()
    return _interview_out(_owned(db, interview_id, user), include_questions=True)


@router.post("/{interview_id}/answers")
def submit_answer(interview_id: str, body: AnswerIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    row = _owned(db, interview_id, user)
    if row.status not in {"in_progress", "scheduled"}:
        raise HTTPException(400, "This interview is not accepting answers")
    if body.answer_mode not in {"text", "voice"}:
        raise HTTPException(400, "Choose typed answers or voice transcription")
    if body.answer_mode == "voice" and not user.consent_audio:
        raise HTTPException(403, "Allow voice input in Settings before using voice transcription")
    row.status = "in_progress"
    row.started_at = row.started_at or datetime.now(timezone.utc)
    question = next((q for q in row.questions if q.id == body.question_id), None)
    if not question:
        raise HTTPException(404, "Question not found")
    text = body.answer_text.strip()
    if len(text) < 2:
        raise HTTPException(400, "Write an answer before submitting")
    if question.response:
        question.response.answer_text = text
        question.response.answer_mode = body.answer_mode
        question.response.duration_seconds = body.duration_seconds
        question.response.transcript_confidence = body.transcript_confidence
        response = question.response
        if response.speech:
            db.delete(response.speech)
            db.flush()
    else:
        response = InterviewResponse(
            interview_id=row.id,
            question_id=question.id,
            answer_text=text,
            answer_mode=body.answer_mode,
            duration_seconds=max(0, body.duration_seconds),
            transcript_confidence=body.transcript_confidence,
        )
        db.add(response)
        db.flush()
    if body.answer_mode in {"voice", "video"} or body.duration_seconds:
        stats = analyze_speech(text, body.duration_seconds)
        db.add(SpeechAnalysis(response_id=response.id, **stats))
    follow = None
    existing_follow = [q for q in row.questions if q.parent_question_id == question.id]
    if not question.is_followup and not existing_follow:
        follow_text = follow_up(question, text, row.interview_type)
        if follow_text:
            follow_q = Question(
                interview_id=row.id,
                question_text=follow_text,
                category=question.category,
                difficulty=question.difficulty,
                topic=question.topic,
                reference_points=question.reference_points,
                is_followup=True,
                parent_question_id=question.id,
                order_index=question.order_index,
            )
            db.add(follow_q)
            db.flush()
            follow = _question_out(follow_q)
    db.commit()
    return {"response_id": response.id, "follow_up": follow}


@router.post("/{interview_id}/delivery")
def add_delivery(interview_id: str, body: DeliveryIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _owned(db, interview_id, user)
    raise HTTPException(501, "Camera delivery analysis is not implemented yet")


@router.post("/{interview_id}/complete")
def complete_interview(interview_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    row = _owned(db, interview_id, user)
    responses = [q.response for q in row.questions if q.response and q.response.answer_text.strip()]
    if not responses:
        row.status = "cancelled"
        row.completed_at = datetime.now(timezone.utc)
        db.commit()
        raise HTTPException(400, "Submit at least one answer before finishing")
    if row.assessment:
        return {"report_id": row.assessment.report.id if row.assessment.report else None, "interview_id": row.id}
    scores = []
    for question in row.questions:
        if not question.response:
            continue
        existing = db.query(AnswerScore).filter(AnswerScore.response_id == question.response.id).first()
        if existing:
            db.delete(existing)
            db.flush()
        score = score_answer(question, question.response, row.interview_type)
        db.add(score)
        scores.append(score)
    db.flush()
    samples = db.query(DeliverySample).filter(DeliverySample.interview_id == row.id).all()
    try:
        assessment, details, delivery = build_assessment(row, scores, samples)
    except ValueError as exc:
        raise HTTPException(400, "Assessment needs submitted answers") from exc
    db.add(assessment)
    db.flush()
    for detail in details:
        detail.assessment_id = assessment.id
        db.add(detail)
    answer_payload = []
    score_by_response = {s.response_id: s for s in scores}
    for question in sorted(row.questions, key=lambda q: q.order_index):
        if not question.response:
            continue
        sc = score_by_response.get(question.response.id)
        answer_payload.append(
            {
                "question": question.question_text,
                "answer": question.response.answer_text,
                "topic": question.topic,
                "source_title": question.source_title,
                "source_url": question.source_url,
                "is_followup": question.is_followup,
                "relevance": sc.relevance if sc else None,
                "accuracy": sc.accuracy if sc else None,
                "completeness": sc.completeness if sc else None,
                "communication": sc.communication if sc else None,
                "comments": sc.comments if sc else "",
                "rewrite": sc.rewrite if sc else "",
                "low_confidence": sc.low_confidence if sc else False,
                "speech": {
                    "pace_feedback": question.response.speech.pace_feedback,
                    "clarity_feedback": question.response.speech.clarity_feedback,
                    "filler_word_observations": question.response.speech.filler_word_observations,
                }
                if question.response.speech
                else None,
            }
        )
    recommendations = []
    weak = [d for d in details if d.score < 70]
    if any(d.criterion == "Completeness" and d.score < 70 for d in details):
        recommendations.append({"title": "Add a concrete example", "detail": "Use a short story with a result."})
    if any(d.criterion == "Communication" and d.score < 75 for d in details):
        recommendations.append({"title": "Tighten the wording", "detail": "Shorter sentences and fewer fillers."})
    if row.interview_type == "Government":
        recommendations.append({"title": "Name a Pakistan-specific example", "detail": "Mention an institution, amendment, or current issue."})
    elif row.interview_type in {"Behavioral", "HR / General"}:
        recommendations.append({"title": "Practice structured answers", "detail": "Situation, action, then result."})
    else:
        recommendations.append({"title": "Add a measurable result", "detail": "Include a number, trade-off, or constraint."})
    if not weak:
        recommendations.append({"title": "Raise the difficulty", "detail": "Try an advanced session on the same role."})
    content = {
        "role": row.role.role_name,
        "interview_type": row.interview_type,
        "difficulty": row.difficulty,
        "duration_minutes": row.duration_minutes,
        "overall_score": assessment.overall_score,
        "feedback": assessment.feedback,
        "completed_at": datetime.now(timezone.utc).isoformat(),
        "details": [{"criterion": d.criterion, "score": d.score, "comments": d.comments} for d in details],
        "answers": answer_payload,
        "recommendations": recommendations,
        "confidence_level": assessment.confidence_level,
        "nervousness_level": assessment.nervousness_level,
        "engagement_level": assessment.engagement_level,
        "delivery_note": delivery["note"],
        "delivery_output_confidence": delivery["output_confidence"],
        "disclaimer": "This assessment is practice guidance. It is not a hiring decision or a measure of personality or character.",
    }
    report = Report(assessment_id=assessment.id, report_content=json.dumps(content))
    db.add(report)
    db.flush()
    try:
        report.pdf_path = write_report_pdf(report.id, content)
    except Exception:
        report.pdf_path = ""
    row.status = "completed"
    row.completed_at = datetime.now(timezone.utc)
    db.add(Notification(user_id=user.id, message=f"Report ready: {row.role.role_name}.", link=f"/reports/{report.id}"))
    db.commit()
    return {"report_id": report.id, "interview_id": row.id, "overall_score": assessment.overall_score}


@router.post("/{interview_id}/cancel")
def cancel_interview(interview_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    row = _owned(db, interview_id, user)
    if row.status == "completed":
        raise HTTPException(400, "A completed interview cannot be cancelled")
    answered = any(q.response for q in row.questions)
    if answered:
        return complete_interview(interview_id, user, db)
    row.status = "cancelled"
    row.completed_at = datetime.now(timezone.utc)
    db.commit()
    return {"message": "Interview ended without an assessment", "interview_id": row.id}


@router.patch("/{interview_id}/schedule")
def reschedule_interview(
    interview_id: str,
    body: RescheduleIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    row = _owned(db, interview_id, user)
    if row.status != "scheduled":
        raise HTTPException(400, "Only a scheduled interview can be rescheduled")
    scheduled_at = body.scheduled_at
    if scheduled_at.tzinfo is None:
        scheduled_at = scheduled_at.replace(tzinfo=timezone.utc)
    if scheduled_at <= datetime.now(timezone.utc):
        raise HTTPException(400, "Choose a future date and time")
    row.scheduled_at = scheduled_at
    row.reminder_sent = False
    db.commit()
    return _interview_out(_owned(db, interview_id, user))


@router.get("/reports/list")
def list_reports(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = (
        db.query(Report)
        .join(Assessment)
        .join(Interview)
        .filter(Interview.user_id == user.id)
        .order_by(Report.generated_at.desc())
        .all()
    )
    return [_report_summary(r) for r in rows]


def _report_summary(report: Report) -> dict:
    content = loads(report.report_content, {})
    return {
        "id": report.id,
        "interview_id": report.assessment.interview_id,
        "role": content.get("role"),
        "interview_type": content.get("interview_type"),
        "overall_score": content.get("overall_score"),
        "generated_at": report.generated_at.isoformat(),
        "has_pdf": bool(report.pdf_path),
    }


@router.get("/reports/{report_id}")
def get_report(report_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    report = db.get(Report, report_id)
    if not report or report.assessment.interview.user_id != user.id:
        raise HTTPException(404, "Report not found")
    content = loads(report.report_content, {})
    content["id"] = report.id
    content["interview_id"] = report.assessment.interview_id
    content["has_pdf"] = bool(report.pdf_path)
    return content


@router.get("/reports/{report_id}/pdf")
def download_pdf(report_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    report = db.get(Report, report_id)
    if not report or report.assessment.interview.user_id != user.id:
        raise HTTPException(404, "Report not found")
    if not report.pdf_path:
        content = loads(report.report_content, {})
        try:
            report.pdf_path = write_report_pdf(report.id, content)
            db.commit()
        except Exception as exc:
            raise HTTPException(500, "The PDF could not be created. You can retry.") from exc
    return FileResponse(report.pdf_path, media_type="application/pdf", filename=f"interview-report-{report.id[:8]}.pdf")
