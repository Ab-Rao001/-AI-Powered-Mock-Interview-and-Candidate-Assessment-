import uuid
from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime as SADateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import TypeDecorator

from app.database import Base


class UTCDateTime(TypeDecorator):
    """Timezone-aware datetime that always comes back in UTC.

    SQLite stores no timezone, so values would otherwise load as naive datetimes and be
    serialised without an offset, which browsers then misread as local time.
    """

    impl = SADateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is not None and value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc) if value is not None else None

    def process_result_value(self, value, dialect):
        if value is not None and value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value


def DateTime(timezone: bool = True):  # noqa: N802 - drop-in for the SQLAlchemy type used below
    return UTCDateTime()


def utcnow():
    return datetime.now(timezone.utc)


def new_id():
    return str(uuid.uuid4())


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    full_name: Mapped[str] = mapped_column(String(150))
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(Text)
    email_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    education: Mapped[str] = mapped_column(String(255), default="")
    field_of_study: Mapped[str] = mapped_column(String(255), default="")
    experience_level: Mapped[str] = mapped_column(String(50), default="Fresh graduate")
    preferred_category: Mapped[str] = mapped_column(String(50), default="technical")
    target_role_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("job_roles.id"), nullable=True)
    consent_audio: Mapped[bool] = mapped_column(Boolean, default=False)
    consent_video: Mapped[bool] = mapped_column(Boolean, default=False)
    consent_profile_analysis: Mapped[bool] = mapped_column(Boolean, default=False)
    theme: Mapped[str] = mapped_column(String(20), default="auto")
    notify_email: Mapped[bool] = mapped_column(Boolean, default=True)
    practice_reminders: Mapped[bool] = mapped_column(Boolean, default=False)
    failed_attempts: Mapped[int] = mapped_column(Integer, default=0)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    professional_summary: Mapped[str] = mapped_column(Text, default="")
    profile_links: Mapped[str] = mapped_column(Text, default="")
    # Incremented on password change/reset; tokens carrying an older version are rejected.
    token_version: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    # Administration: admins manage roles, the question bank and accounts; disabled accounts cannot sign in.
    is_admin: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    disabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    terms_version: Mapped[str] = mapped_column(String(20), default="", server_default="")
    terms_accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    resumes: Mapped[list["Resume"]] = relationship(back_populates="user", cascade="all, delete-orphan")
    syllabi: Mapped[list["Syllabus"]] = relationship(back_populates="user", cascade="all, delete-orphan")
    interviews: Mapped[list["Interview"]] = relationship(back_populates="user", cascade="all, delete-orphan")
    notifications: Mapped[list["Notification"]] = relationship(back_populates="user", cascade="all, delete-orphan")


class EmailToken(Base):
    __tablename__ = "email_tokens"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True)
    token: Mapped[str] = mapped_column(String(128), unique=True, index=True)
    purpose: Mapped[str] = mapped_column(String(20))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used: Mapped[bool] = mapped_column(Boolean, default=False)


class JobRole(Base):
    __tablename__ = "job_roles"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    role_name: Mapped[str] = mapped_column(String(150), unique=True)
    category: Mapped[str] = mapped_column(String(50))
    description: Mapped[str] = mapped_column(Text, default="")
    requirements: Mapped[str] = mapped_column(Text, default="")
    coding_role: Mapped[bool] = mapped_column(Boolean, default=False)
    # Retired roles stay for past interviews and reports but are not offered for new practice.
    active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1")

    sources: Mapped[list["ResearchSource"]] = relationship(back_populates="role", cascade="all, delete-orphan")


class ResearchSource(Base):
    __tablename__ = "research_sources"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    job_role_id: Mapped[str] = mapped_column(String(36), ForeignKey("job_roles.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True)
    source_title: Mapped[str] = mapped_column(String(255))
    source_url: Mapped[str] = mapped_column(Text, default="")
    retrieved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    relevant_content: Mapped[str] = mapped_column(Text, default="")
    publication_date: Mapped[str] = mapped_column(String(40), default="")
    # "live" = fetched from an external source at retrieved_at; "curated" = static reference text shipped with the app.
    source_type: Mapped[str] = mapped_column(String(20), default="curated", server_default="curated")

    role: Mapped["JobRole"] = relationship(back_populates="sources")


class Resume(Base):
    __tablename__ = "resumes"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True)
    file_name: Mapped[str] = mapped_column(String(255))
    file_path: Mapped[str] = mapped_column(Text)
    extracted_text: Mapped[str] = mapped_column(Text, default="")
    sections_json: Mapped[str] = mapped_column(Text, default="{}")
    status: Mapped[str] = mapped_column(String(30), default="processed")
    error_message: Mapped[str] = mapped_column(Text, default="")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    uploaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    user: Mapped["User"] = relationship(back_populates="resumes")
    analyses: Mapped[list["ResumeAnalysis"]] = relationship(back_populates="resume", cascade="all, delete-orphan")


class ResumeAnalysis(Base):
    __tablename__ = "resume_analyses"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    resume_id: Mapped[str] = mapped_column(String(36), ForeignKey("resumes.id", ondelete="CASCADE"), index=True)
    job_role_id: Mapped[str] = mapped_column(String(36), ForeignKey("job_roles.id"))
    match_score: Mapped[float] = mapped_column(Float, default=0)
    strengths: Mapped[str] = mapped_column(Text, default="[]")
    improvement_areas: Mapped[str] = mapped_column(Text, default="[]")
    missing_skills: Mapped[str] = mapped_column(Text, default="[]")
    suggestions: Mapped[str] = mapped_column(Text, default="[]")
    profile_findings: Mapped[str] = mapped_column(Text, default="[]")
    # "ai" (validated LLM findings), "model" (trained models) or "rules".
    method: Mapped[str] = mapped_column(String(20), default="rules", server_default="rules")
    # Trained CV classifier output: {"categories": [...], "role_categories": [...], "fit": float|None}
    role_fit: Mapped[str] = mapped_column(Text, default="{}", server_default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    resume: Mapped["Resume"] = relationship(back_populates="analyses")
    role: Mapped["JobRole"] = relationship()


class Syllabus(Base):
    __tablename__ = "syllabi"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(255))
    file_name: Mapped[str] = mapped_column(String(255), default="")
    file_path: Mapped[str] = mapped_column(Text, default="")
    extracted_text: Mapped[str] = mapped_column(Text, default="")
    topics_json: Mapped[str] = mapped_column(Text, default="[]")
    # [{"subject": str, "topics": [str]}]; topics_json stays the flat list used for selection.
    subjects_json: Mapped[str] = mapped_column(Text, default="[]", server_default="[]")
    topic_method: Mapped[str] = mapped_column(String(20), default="rules", server_default="rules")
    status: Mapped[str] = mapped_column(String(30), default="processed")
    error_message: Mapped[str] = mapped_column(Text, default="")
    uploaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    user: Mapped["User"] = relationship(back_populates="syllabi")


class Interview(Base):
    __tablename__ = "interviews"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True)
    job_role_id: Mapped[str] = mapped_column(String(36), ForeignKey("job_roles.id"))
    syllabus_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("syllabi.id"), nullable=True)
    resume_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("resumes.id"), nullable=True)
    interview_type: Mapped[str] = mapped_column(String(50))
    difficulty: Mapped[str] = mapped_column(String(30), default="Intermediate")
    duration_minutes: Mapped[int] = mapped_column(Integer, default=25)
    answer_mode: Mapped[str] = mapped_column(String(20), default="video")
    coding_language: Mapped[str] = mapped_column(String(30), default="JavaScript")
    question_source: Mapped[str] = mapped_column(String(30), default="mixed")
    status: Mapped[str] = mapped_column(String(30), default="scheduled")
    scheduled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reminder_sent: Mapped[bool] = mapped_column(Boolean, default=False)
    selected_topics: Mapped[str] = mapped_column(Text, default="[]")
    # "writing" while the AI writes the remaining questions in the background (the first ones are ready at once).
    questions_status: Mapped[str] = mapped_column(String(20), default="ready", server_default="ready")
    # "single": one interviewer; "panel": several members taking turns, with cross-questions (services/panel.py).
    interview_format: Mapped[str] = mapped_column(String(20), default="single", server_default="single")
    # The candidate's experience for this interview (services/levels.py): shapes the questions; "" when not given.
    experience_level: Mapped[str] = mapped_column(String(50), default="", server_default="")
    # Adaptive difficulty (services/adaptive.py): each change of target difficulty, as JSON [{after, average, target}].
    difficulty_trail: Mapped[str] = mapped_column(Text, default="[]", server_default="[]")

    user: Mapped["User"] = relationship(back_populates="interviews")
    role: Mapped["JobRole"] = relationship()
    questions: Mapped[list["Question"]] = relationship(back_populates="interview", cascade="all, delete-orphan")
    assessment: Mapped["Assessment | None"] = relationship(back_populates="interview", uselist=False, cascade="all, delete-orphan")
    delivery_samples: Mapped[list["DeliverySample"]] = relationship(back_populates="interview", cascade="all, delete-orphan")


class Question(Base):
    __tablename__ = "questions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    interview_id: Mapped[str] = mapped_column(String(36), ForeignKey("interviews.id", ondelete="CASCADE"), index=True)
    question_text: Mapped[str] = mapped_column(Text)
    category: Mapped[str] = mapped_column(String(100), default="")
    difficulty: Mapped[str] = mapped_column(String(30), default="Intermediate")
    topic: Mapped[str] = mapped_column(String(150), default="")
    reference_points: Mapped[str] = mapped_column(Text, default="")
    source_title: Mapped[str] = mapped_column(String(255), default="")
    source_url: Mapped[str] = mapped_column(Text, default="")
    # The facts of the report a current-affairs question was written from; the answer is assessed against them.
    source_excerpt: Mapped[str] = mapped_column(Text, default="")
    is_followup: Mapped[bool] = mapped_column(Boolean, default=False)
    parent_question_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    is_coding: Mapped[bool] = mapped_column(Boolean, default=False)
    code_example: Mapped[str] = mapped_column(Text, default="")
    order_index: Mapped[int] = mapped_column(Integer, default=0)
    asked: Mapped[bool] = mapped_column(Boolean, default=False)
    # The panel member who asks it (services/panel.py keys, e.g. "chair"); empty outside a panel interview.
    panelist: Mapped[str] = mapped_column(String(30), default="", server_default="")

    interview: Mapped["Interview"] = relationship(back_populates="questions")
    response: Mapped["InterviewResponse | None"] = relationship(back_populates="question", uselist=False, cascade="all, delete-orphan")


class InterviewResponse(Base):
    __tablename__ = "interview_responses"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    interview_id: Mapped[str] = mapped_column(String(36), ForeignKey("interviews.id", ondelete="CASCADE"), index=True)
    question_id: Mapped[str] = mapped_column(String(36), ForeignKey("questions.id", ondelete="CASCADE"), unique=True)
    answer_text: Mapped[str] = mapped_column(Text, default="")
    answer_mode: Mapped[str] = mapped_column(String(20), default="text")
    duration_seconds: Mapped[int] = mapped_column(Integer, default=0)
    transcript_confidence: Mapped[float] = mapped_column(Float, default=1.0)
    submitted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    question: Mapped["Question"] = relationship(back_populates="response")
    speech: Mapped["SpeechAnalysis | None"] = relationship(back_populates="response", uselist=False, cascade="all, delete-orphan")
    presence: Mapped["PresenceAnalysis | None"] = relationship(back_populates="response", uselist=False, cascade="all, delete-orphan")
    scores: Mapped[list["AnswerScore"]] = relationship(back_populates="response", cascade="all, delete-orphan")


class SpeechAnalysis(Base):
    __tablename__ = "speech_analyses"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    response_id: Mapped[str] = mapped_column(String(36), ForeignKey("interview_responses.id", ondelete="CASCADE"), unique=True)
    words_per_minute: Mapped[float] = mapped_column(Float, default=0)
    filler_count: Mapped[int] = mapped_column(Integer, default=0)
    filler_words: Mapped[str] = mapped_column(Text, default="")
    clarity_feedback: Mapped[str] = mapped_column(Text, default="")
    pace_feedback: Mapped[str] = mapped_column(Text, default="")
    pause_observations: Mapped[str] = mapped_column(Text, default="")
    filler_word_observations: Mapped[str] = mapped_column(Text, default="")
    # Measured in the browser from the microphone (lib/liveRecorder.js): loudness of speech in dBFS and how much the
    # pitch moved (standard deviation in semitones). None when the answer was typed or the browser could not measure.
    volume_db: Mapped[float | None] = mapped_column(Float, nullable=True)
    pitch_variation: Mapped[float | None] = mapped_column(Float, nullable=True)
    voice_feedback: Mapped[str] = mapped_column(Text, default="", server_default="")

    response: Mapped["InterviewResponse"] = relationship(back_populates="speech")


class PresenceAnalysis(Base):
    """Camera coaching for one answer, measured in the candidate's browser (frontend/src/lib/presence.js): shares of
    the answer's time, so 0-1, except head movement (degrees per second) and face touches (a count). No video is
    stored or sent; only these numbers. Expressions describe the face; no emotion is inferred from them."""
    __tablename__ = "presence_analyses"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    response_id: Mapped[str] = mapped_column(String(36), ForeignKey("interview_responses.id", ondelete="CASCADE"), unique=True)
    seconds: Mapped[float] = mapped_column(Float, default=0)
    face_visible: Mapped[float | None] = mapped_column(Float, nullable=True)
    other_person: Mapped[float | None] = mapped_column(Float, nullable=True)
    eye_contact: Mapped[float | None] = mapped_column(Float, nullable=True)
    looking_down: Mapped[float | None] = mapped_column(Float, nullable=True)
    head_movement: Mapped[float | None] = mapped_column(Float, nullable=True)
    upright: Mapped[float | None] = mapped_column(Float, nullable=True)
    gesturing: Mapped[float | None] = mapped_column(Float, nullable=True)
    face_touches: Mapped[int] = mapped_column(Integer, default=0)
    smiling: Mapped[float | None] = mapped_column(Float, nullable=True)
    brow_tension: Mapped[float | None] = mapped_column(Float, nullable=True)
    feedback: Mapped[str] = mapped_column(Text, default="")

    response: Mapped["InterviewResponse"] = relationship(back_populates="presence")


class DeliverySample(Base):
    __tablename__ = "delivery_samples"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    interview_id: Mapped[str] = mapped_column(String(36), ForeignKey("interviews.id", ondelete="CASCADE"))
    brightness: Mapped[float] = mapped_column(Float, default=0)
    motion: Mapped[float] = mapped_column(Float, default=0)
    face_detected: Mapped[bool] = mapped_column(Boolean, default=False)
    face_centered: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    interview: Mapped["Interview"] = relationship(back_populates="delivery_samples")


class AnswerScore(Base):
    __tablename__ = "answer_scores"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    response_id: Mapped[str] = mapped_column(String(36), ForeignKey("interview_responses.id", ondelete="CASCADE"), index=True)
    relevance: Mapped[float] = mapped_column(Float, default=0)
    accuracy: Mapped[float] = mapped_column(Float, default=0)
    completeness: Mapped[float] = mapped_column(Float, default=0)
    communication: Mapped[float] = mapped_column(Float, default=0)
    subject_knowledge: Mapped[float] = mapped_column(Float, default=0, server_default="0")
    clarity: Mapped[float] = mapped_column(Float, default=0, server_default="0")
    # "ai" when an LLM scored the answer against the rubric, otherwise "rules".
    method: Mapped[str] = mapped_column(String(20), default="rules", server_default="rules")
    comments: Mapped[str] = mapped_column(Text, default="")
    rewrite: Mapped[str] = mapped_column(Text, default="")
    low_confidence: Mapped[bool] = mapped_column(Boolean, default=False)

    response: Mapped["InterviewResponse"] = relationship(back_populates="scores")


class Assessment(Base):
    __tablename__ = "assessments"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    interview_id: Mapped[str] = mapped_column(String(36), ForeignKey("interviews.id", ondelete="CASCADE"), unique=True)
    overall_score: Mapped[float] = mapped_column(Float, default=0)
    feedback: Mapped[str] = mapped_column(Text, default="")
    confidence_level: Mapped[float | None] = mapped_column(Float, nullable=True)
    nervousness_level: Mapped[float | None] = mapped_column(Float, nullable=True)
    engagement_level: Mapped[float | None] = mapped_column(Float, nullable=True)
    delivery_confidence: Mapped[float] = mapped_column(Float, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    interview: Mapped["Interview"] = relationship(back_populates="assessment")
    details: Mapped[list["AssessmentDetail"]] = relationship(back_populates="assessment", cascade="all, delete-orphan")
    report: Mapped["Report | None"] = relationship(back_populates="assessment", uselist=False, cascade="all, delete-orphan")


class AssessmentDetail(Base):
    __tablename__ = "assessment_details"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    assessment_id: Mapped[str] = mapped_column(String(36), ForeignKey("assessments.id", ondelete="CASCADE"), index=True)
    criterion: Mapped[str] = mapped_column(String(100))
    score: Mapped[float] = mapped_column(Float, default=0)
    comments: Mapped[str] = mapped_column(Text, default="")

    assessment: Mapped["Assessment"] = relationship(back_populates="details")


class Report(Base):
    __tablename__ = "reports"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    assessment_id: Mapped[str] = mapped_column(String(36), ForeignKey("assessments.id", ondelete="CASCADE"), unique=True)
    report_content: Mapped[str] = mapped_column(Text, default="{}")
    pdf_path: Mapped[str] = mapped_column(Text, default="")
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    assessment: Mapped["Assessment"] = relationship(back_populates="report")


class Notification(Base):
    __tablename__ = "notifications"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True)
    message: Mapped[str] = mapped_column(Text)
    link: Mapped[str] = mapped_column(String(255), default="")
    read: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    user: Mapped["User"] = relationship(back_populates="notifications")


class SupportMessage(Base):
    __tablename__ = "support_messages"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    email: Mapped[str] = mapped_column(String(255))
    subject: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class BankQuestion(Base):
    """Curated interview questions, editable by admins (seeded from app/data/question_bank.py)."""

    __tablename__ = "bank_questions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    roles: Mapped[str] = mapped_column(Text, default='["*"]')  # JSON list of role names, "*" = every role
    category: Mapped[str] = mapped_column(String(50), index=True)
    difficulty: Mapped[str] = mapped_column(String(20), default="Intermediate")
    topic: Mapped[str] = mapped_column(String(150), default="")
    question: Mapped[str] = mapped_column(Text)
    points: Mapped[str] = mapped_column(Text, default="")
    active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class AuditEvent(Base):
    """Administrative actions, kept so every change to roles, questions or accounts can be traced."""

    __tablename__ = "audit_events"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    actor_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    actor_email: Mapped[str] = mapped_column(String(255), default="")
    action: Mapped[str] = mapped_column(String(60), index=True)
    target_type: Mapped[str] = mapped_column(String(40), default="")
    target_id: Mapped[str] = mapped_column(String(36), default="")
    detail: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
