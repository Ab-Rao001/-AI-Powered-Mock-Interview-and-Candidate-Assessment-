from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session, joinedload

from app.database import get_db
from app.deps import get_current_user
from app.models import (
    Assessment,
    Interview,
    InterviewResponse,
    JobRole,
    Notification,
    PresenceAnalysis,
    Question,
    Report,
    ResearchSource,
    Resume,
    SpeechAnalysis,
    Syllabus,
    User,
)
from app.services import levels, panel, presence, progress, reports, transcription
from app.services.documents import dumps, loads
from app.services.llm import llm_available
from app.services.questions import (
    GOVERNMENT_CATEGORIES,
    build_panel,
    build_single,
    cross_question,
    follow_up,
    planned_count,
    starter_questions,
    write_rest_later,
)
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
    interview_format: str = "single"  # "panel": several members take turns and cross-question (services/panel.py)
    experience_level: str | None = None  # services/levels.py; the profile's level when not given


class PresenceIn(BaseModel):
    """Camera coaching for one answer, measured in the browser (frontend/src/lib/presence.js); no video is sent."""
    seconds: float = Field(ge=0, le=7200)
    face_visible: float | None = Field(default=None, ge=0, le=1)
    other_person: float | None = Field(default=None, ge=0, le=1)
    eye_contact: float | None = Field(default=None, ge=0, le=1)
    looking_down: float | None = Field(default=None, ge=0, le=1)
    head_movement: float | None = Field(default=None, ge=0, le=1000)
    upright: float | None = Field(default=None, ge=0, le=1)
    gesturing: float | None = Field(default=None, ge=0, le=1)
    face_touches: int = Field(default=0, ge=0, le=1000)
    smiling: float | None = Field(default=None, ge=0, le=1)
    brow_tension: float | None = Field(default=None, ge=0, le=1)


class AnswerIn(BaseModel):
    question_id: str
    answer_text: str = Field(min_length=1, max_length=12000)
    answer_mode: str = "text"
    duration_seconds: int = Field(default=0, ge=0, le=7200)
    transcript_confidence: float = Field(default=1.0, ge=0, le=1)
    # From /transcribe (Whisper): silences between words and the measured speaking time.
    pauses: list[float] | None = Field(default=None, max_length=200)
    speaking_seconds: float = Field(default=0, ge=0, le=7200)
    # Measured in the browser from the microphone: speech loudness (dBFS) and pitch variation (semitones).
    volume_db: float | None = Field(default=None, ge=-100, le=0)
    pitch_variation: float | None = Field(default=None, ge=0, le=24)
    # With camera coaching on (and camera consent given): what the camera saw during the answer.
    presence: PresenceIn | None = None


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


def _presence_out(row: PresenceAnalysis | None) -> dict | None:
    if not row:
        return None
    return {**{field: getattr(row, field) for field in presence.FIELDS}, "seconds": row.seconds,
            "feedback": presence.notes({field: getattr(row, field) for field in presence.FIELDS})}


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
                "volume_db": q.response.speech.volume_db,
                "pitch_variation": q.response.speech.pitch_variation,
                "voice_feedback": q.response.speech.voice_feedback,
            }
        response = {
            "id": q.response.id,
            "answer_text": q.response.answer_text,
            "answer_mode": q.response.answer_mode,
            "duration_seconds": q.response.duration_seconds,
            "submitted_at": q.response.submitted_at.isoformat(),
            "speech": speech,
            "presence": _presence_out(q.response.presence),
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
        "panelist": q.panelist,
        "panelist_title": panel.title_of(q.panelist),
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
        "planned_questions": planned_count(row),
        "interview_format": row.interview_format,
        "experience_level": row.experience_level,
        "panel": panel.describe(row.role) if panel.is_panel(row) and row.role else [],
        "answered_count": answered,
        "syllabus_id": row.syllabus_id,
        "resume_id": row.resume_id,
        "questions_status": row.questions_status,
    }
    if include_questions:
        depth = {q.id: panel.depth(q, row.questions) for q in row.questions}
        data["questions"] = [_question_out(q) for q in sorted(row.questions, key=lambda q: (q.order_index, depth[q.id]))]
    if row.assessment:
        data["overall_score"] = row.assessment.overall_score
        data["report_id"] = row.assessment.report.id if row.assessment.report else None
    else:
        data["overall_score"] = None
        data["report_id"] = None
    return data


def _exchange(question: Question, questions: list[Question]) -> list[tuple[str, str]]:
    """The earlier (question, answer) pairs on the same main question, oldest first."""
    by_id = {q.id: q for q in questions}
    chain, current = [], by_id.get(question.parent_question_id or "")
    while current is not None and len(chain) < 10:
        chain.append((current.question_text, current.response.answer_text if current.response else ""))
        current = by_id.get(current.parent_question_id or "")
    return list(reversed(chain))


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
def create_interview(body: InterviewIn, user: User = Depends(get_current_user), db: Session = Depends(get_db),
                     progress_id: str | None = Header(None, alias="X-Progress-Id")):
    with progress.track(progress_id, user.id):
        return _create_interview(body, user, db)


def _create_interview(body: InterviewIn, user: User, db: Session):
    progress.step("Checking your choices")
    role = db.get(JobRole, body.job_role_id)
    if not role or not role.active:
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
    if body.interview_format not in {"single", "panel"}:
        raise HTTPException(400, "Unknown interview format")
    experience = body.experience_level if body.experience_level is not None else (user.experience_level or "")
    if experience and experience not in levels.KEYS:
        raise HTTPException(400, "Unknown experience level")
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
    from app.services.research import collect_sources, practised_urls, stale_after

    stale_before = datetime.now(timezone.utc) - stale_after(role)
    is_stale = any((s.retrieved_at if s.retrieved_at.tzinfo else s.retrieved_at.replace(tzinfo=timezone.utc)) < stale_before for s in sources)
    if body.question_source in {"role", "mixed"} and (not sources or is_stale):
        progress.step("Reading today's Pakistan news" if role.category == "government" else "Researching the role (Wikipedia and curated sources)")
        avoid = practised_urls(db, user.id)
        for old in sources:
            db.delete(old)
        sources = collect_sources(role, user.id, avoid)
        for source in sources:
            db.add(source)
        db.flush()
    status = "in_progress" if body.start_now else "scheduled"
    interview = Interview(
        user_id=user.id,
        job_role_id=role.id,
        syllabus_id=syllabus.id if syllabus else None,
        resume_id=resume.id if resume else None,
        # A panel covers every category; its members' own categories go on their questions.
        interview_type=("Government" if role.category == "government" else "Mixed") if body.interview_format == "panel" else body.interview_type,
        interview_format=body.interview_format,
        experience_level=experience,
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
    task = "government_questions" if interview.interview_type in GOVERNMENT_CATEGORIES else "questions"
    questions = []
    if body.question_source != "bank" and llm_available(task):
        # Start at once with questions that need no model call; the model writes the rest in the background.
        progress.step("Choosing your first questions")
        questions = starter_questions(interview, role, syllabus, sources)
        if questions:
            interview.questions_status = "writing"
    if not questions:
        questions = (build_panel(interview, role, resume, syllabus, sources) if body.interview_format == "panel"
                     else build_single(interview, role, resume, syllabus, sources))
    if not questions:
        raise HTTPException(503, "Questions could not be generated. Try again.")
    progress.step("Saving your interview")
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
    if interview.questions_status == "writing":
        write_rest_later(interview.id)
    db.refresh(interview)
    return _interview_out(_owned(db, interview.id, user), include_questions=True)


class RetryIn(BaseModel):
    question_ids: list[str] = Field(default_factory=list, max_length=8)
    answer_mode: str = "text"


@router.post("/retry")
def retry_questions(body: RetryIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Start a short session that repeats earlier questions: the chosen ones, or the top of the practice plan's queue."""
    from app.services.practice_plan import retry_queue

    if body.answer_mode not in {"text", "voice"}:
        raise HTTPException(400, "Unknown answer format")
    if body.answer_mode == "voice" and not user.consent_audio:
        raise HTTPException(400, "Allow voice input in Settings before a voice interview")
    wanted = body.question_ids or [item["question_id"] for item in retry_queue(db, user, limit=5)]
    if not wanted:
        raise HTTPException(400, "No weak answers to practise yet. Complete an interview first.")
    found = (db.query(Question).join(Interview, Question.interview_id == Interview.id)
             .filter(Question.id.in_(wanted), Interview.user_id == user.id).all())
    roots = {q.id: q for q in found}
    # A retry of a retry repeats the original question.
    originals = {q.parent_question_id for q in found if q.parent_question_id and not q.is_followup}
    if originals - set(roots):
        for q in (db.query(Question).join(Interview, Question.interview_id == Interview.id)
                  .filter(Question.id.in_(originals - set(roots)), Interview.user_id == user.id).all()):
            roots[q.id] = q
    ordered: list[Question] = []
    for question_id in wanted:
        q = roots.get(question_id)
        if q is None:
            continue
        root = roots.get(q.parent_question_id) if q.parent_question_id and not q.is_followup else q
        if root is not None and root not in ordered:
            ordered.append(root)
    if not ordered:
        raise HTTPException(404, "Question not found")
    first = db.get(Interview, ordered[0].interview_id)
    interview = Interview(
        user_id=user.id, job_role_id=first.job_role_id, interview_type=first.interview_type, difficulty=first.difficulty,
        duration_minutes=15, answer_mode=body.answer_mode, coding_language=first.coding_language, question_source="retry",
        experience_level=first.experience_level,
        status="in_progress", started_at=datetime.now(timezone.utc),
        selected_topics=dumps(sorted({q.topic for q in ordered if q.topic})),
    )
    db.add(interview)
    db.flush()
    for index, q in enumerate(ordered):
        db.add(Question(
            interview_id=interview.id, question_text=q.question_text, category=q.category, difficulty=q.difficulty,
            topic=q.topic, reference_points=q.reference_points, source_title=q.source_title, source_url=q.source_url,
            is_coding=q.is_coding, code_example=q.code_example, order_index=index, parent_question_id=q.id,
        ))
    db.commit()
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
        if response.presence:
            db.delete(response.presence)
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
        pauses = [p for p in body.pauses if 0 <= p <= 600] if body.pauses is not None else None
        spoken = body.answer_mode == "voice"  # loudness and pitch describe a spoken answer only
        stats = analyze_speech(text, body.duration_seconds, pauses, body.speaking_seconds,
                               body.volume_db if spoken else None, body.pitch_variation if spoken else None)
        db.add(SpeechAnalysis(response_id=response.id, **stats))
    if body.presence and user.consent_video and body.presence.seconds > 0:
        measured = body.presence.model_dump()
        db.add(PresenceAnalysis(response_id=response.id, **measured, feedback=presence.feedback(measured)))
    follow = None
    existing_follow = [q for q in row.questions if q.parent_question_id == question.id]
    follow_text = None
    if levels.is_ask_turn(question):
        pass  # the candidate's own questions: no follow-up, and no score (coached in the report instead)
    elif panel.is_panel(row):
        # A panel member can press an answer twice; about one cross-question per main question in all.
        depth = panel.depth(question, row.questions)
        pressed = sum(1 for q in row.questions if q.is_followup)
        if not existing_follow and depth < panel.CROSS_DEPTH and pressed < planned_count(row):
            follow_text = cross_question(question, text, _exchange(question, row.questions), row, row.role, depth)
    elif not question.is_followup and not existing_follow:
        follow_text = follow_up(question, text, row.interview_type)
    if follow_text:
        follow_q = Question(
            interview_id=row.id,
            question_text=follow_text,
            category=question.category,
            difficulty=question.difficulty,
            topic=question.topic,
            reference_points=question.reference_points,
            source_title=question.source_title,
            source_url=question.source_url,
            source_excerpt=question.source_excerpt,
            is_followup=True,
            parent_question_id=question.id,
            order_index=question.order_index,
            panelist=question.panelist,
        )
        db.add(follow_q)
        db.flush()
        follow = _question_out(follow_q)
    db.commit()
    if not levels.is_ask_turn(question):
        reports.prescore(question, row.interview_type)  # scored while the candidate answers the next question
    if row.questions_status == "writing":
        write_rest_later(row.id)  # the next block, aimed at how the answers are going (services/adaptive.py)
    return {"response_id": response.id, "follow_up": follow}


@router.post("/{interview_id}/transcribe")
async def transcribe_answer(interview_id: str, audio: UploadFile = File(...), prompt: str = Form(default="", max_length=2000),
                            user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Transcribe a recorded answer, or one piece of it while the candidate speaks, with Whisper. The audio is
    processed in memory and not stored. ``prompt``: the question and the answer so far, so the words of the subject
    and the sentence being finished are recognised."""
    row = _owned(db, interview_id, user)
    if row.answer_mode != "voice":
        raise HTTPException(400, "This interview uses typed answers")
    if not user.consent_audio:
        raise HTTPException(403, "Allow voice input in Settings before using voice transcription")
    data = await audio.read(transcription.MAX_AUDIO_BYTES + 1)
    if not data:
        raise HTTPException(400, "The recording is empty")
    if len(data) > transcription.MAX_AUDIO_BYTES:
        raise HTTPException(413, "The recording is too long; keep answers under about 10 minutes")
    try:
        result = await run_in_threadpool(transcription.transcribe, data, prompt)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    if result is None:
        raise HTTPException(503, "Speech recognition is not available on this server; type your answer instead")
    if not result["text"]:
        raise HTTPException(422, "No speech was detected in the recording")
    return result


@router.post("/{interview_id}/delivery")
def add_delivery(interview_id: str, body: DeliveryIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _owned(db, interview_id, user)
    raise HTTPException(501, "Camera delivery analysis is not implemented yet")


@router.post("/{interview_id}/complete")
def complete_interview(interview_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db),
                       progress_id: str | None = Header(None, alias="X-Progress-Id")):
    with progress.track(progress_id, user.id):
        return _complete_interview(interview_id, user, db)


def _complete_interview(interview_id: str, user: User, db: Session):
    row = _owned(db, interview_id, user)
    if row.assessment:
        return {"report_id": row.assessment.report.id if row.assessment.report else None, "interview_id": row.id,
                "overall_score": row.assessment.overall_score}
    row.questions_status = "ready"  # the background writer must not add questions to a finished interview
    if not any(q.response and q.response.answer_text.strip() for q in row.questions):
        row.status = "cancelled"
        row.completed_at = datetime.now(timezone.utc)
        db.commit()
        raise HTTPException(400, "Submit at least one answer before finishing")
    report = reports.complete(db, row)
    db.commit()
    if loads(report.report_content, {}).get("summary"):
        reports.add_summary_later(report.id)
    return {"report_id": report.id, "interview_id": row.id, "overall_score": report.assessment.overall_score}


@router.post("/{interview_id}/cancel")
def cancel_interview(interview_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db),
                     progress_id: str | None = Header(None, alias="X-Progress-Id")):
    with progress.track(progress_id, user.id):
        return _cancel_interview(interview_id, user, db)


def _cancel_interview(interview_id: str, user: User, db: Session):
    row = _owned(db, interview_id, user)
    if row.status == "completed":
        raise HTTPException(400, "A completed interview cannot be cancelled")
    answered = any(q.response for q in row.questions)
    if answered:
        return _complete_interview(interview_id, user, db)
    row.status = "cancelled"
    row.questions_status = "ready"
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
    if reports.summary_pending(content) and report.generated_at < datetime.now(timezone.utc) - timedelta(minutes=reports.SUMMARY_STALE_MINUTES):
        content["summary"] = None  # lost while the server was down; the next start writes it again or drops it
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
