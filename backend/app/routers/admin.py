"""Administration: platform statistics, accounts, job roles, the question bank, support messages and the audit log.

Every route requires an administrator (``users.is_admin``, granted with scripts/make_admin.py). Every change is
recorded in ``audit_events`` with the acting admin. Admins never see password hashes, CV contents or answers.
"""
import json
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.database import get_db
from app.deps import get_admin_user
from app.models import (AnswerScore, Assessment, AuditEvent, BankQuestion, Interview, JobRole, Report, Resume,
                        SupportMessage, Syllabus, User)
from app.services import question_bank

router = APIRouter(prefix="/api/admin", tags=["admin"])

CATEGORIES = {"technical", "government"}
QUESTION_CATEGORIES = {"Technical", "Behavioral", "Coding challenge", "System design", "HR / General", "Role knowledge",
                       "Case study", "Government", "Pakistan Affairs", "General Knowledge", "Current Affairs", "Situational judgment"}
DIFFICULTIES = {"Beginner", "Intermediate", "Advanced"}


def audit(db: Session, admin: User, action: str, target_type: str = "", target_id: str = "", **detail) -> None:
    db.add(AuditEvent(actor_id=admin.id, actor_email=admin.email, action=action, target_type=target_type,
                      target_id=target_id, detail=json.dumps(detail, default=str)[:4000]))


# An interview's activity date: when it started, or when it was scheduled for.
ACTIVITY = func.coalesce(Interview.started_at, Interview.scheduled_at, Interview.completed_at)


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


# ---------------------------------------------------------------- overview
@router.get("/overview")
def overview(_: User = Depends(get_admin_user), db: Session = Depends(get_db)):
    now = datetime.now(timezone.utc)
    since = now - timedelta(days=13)
    by_status = dict(db.query(Interview.status, func.count(Interview.id)).group_by(Interview.status).all())
    by_method = dict(db.query(AnswerScore.method, func.count(AnswerScore.id)).group_by(AnswerScore.method).all())
    by_type = dict(db.query(Interview.interview_type, func.count(Interview.id)).group_by(Interview.interview_type).all())
    daily: dict[str, dict] = {(since + timedelta(days=i)).date().isoformat(): {"interviews": 0, "signups": 0} for i in range(14)}
    for (created,) in db.query(ACTIVITY).filter(ACTIVITY >= since).all():
        if created and created.date().isoformat() in daily:
            daily[created.date().isoformat()]["interviews"] += 1
    for (created,) in db.query(User.created_at).filter(User.created_at >= since).all():
        if created and created.date().isoformat() in daily:
            daily[created.date().isoformat()]["signups"] += 1
    popular = (db.query(JobRole.role_name, func.count(Interview.id)).join(Interview, Interview.job_role_id == JobRole.id)
               .group_by(JobRole.role_name).order_by(func.count(Interview.id).desc()).limit(5).all())
    average = db.query(func.avg(Assessment.overall_score)).scalar()
    return {
        "users": {"total": db.query(User).count(), "verified": db.query(User).filter(User.email_verified.is_(True)).count(),
                  "admins": db.query(User).filter(User.is_admin.is_(True)).count(),
                  "disabled": db.query(User).filter(User.disabled.is_(True)).count()},
        "interviews": {"total": sum(by_status.values()), "by_status": by_status, "by_type": by_type},
        "reports": db.query(Report).count(),
        "average_score": round(float(average), 1) if average is not None else None,
        "answers_scored_by": by_method,
        "documents": {"cvs": db.query(Resume).count(), "study_materials": db.query(Syllabus).count()},
        "support_messages": db.query(SupportMessage).count(),
        "popular_roles": [{"role": name, "interviews": count} for name, count in popular],
        "daily": [{"date": day, **counts} for day, counts in daily.items()],
    }


# ---------------------------------------------------------------- users
@router.get("/users")
def list_users(q: str = Query("", max_length=100), page: int = Query(1, ge=1), _: User = Depends(get_admin_user),
               db: Session = Depends(get_db)):
    query = db.query(User)
    if q.strip():
        like = f"%{q.strip().lower()}%"
        query = query.filter(or_(func.lower(User.email).like(like), func.lower(User.full_name).like(like)))
    total = query.count()
    rows = query.order_by(User.created_at.desc()).offset((page - 1) * 25).limit(25).all()
    counts = dict(db.query(Interview.user_id, func.count(Interview.id)).filter(Interview.user_id.in_([u.id for u in rows]))
                  .group_by(Interview.user_id).all()) if rows else {}
    last = dict(db.query(Interview.user_id, func.max(ACTIVITY)).filter(Interview.user_id.in_([u.id for u in rows]))
                .group_by(Interview.user_id).all()) if rows else {}
    return {"total": total, "page": page, "pages": max(1, -(-total // 25)), "users": [{
        "id": u.id, "full_name": u.full_name, "email": u.email, "email_verified": u.email_verified, "is_admin": u.is_admin,
        "disabled": u.disabled, "created_at": _iso(u.created_at), "interviews": counts.get(u.id, 0),
        "last_interview_at": _iso(last.get(u.id)), "locked": bool(u.locked_until and u.locked_until > datetime.now(timezone.utc)),
    } for u in rows]}


class UserPatch(BaseModel):
    disabled: bool | None = None
    is_admin: bool | None = None


@router.patch("/users/{user_id}")
def update_user(user_id: str, body: UserPatch, admin: User = Depends(get_admin_user), db: Session = Depends(get_db)):
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(404, "User not found")
    if user.id == admin.id:
        raise HTTPException(400, "You cannot change your own account here")  # prevents locking every admin out
    changes = {}
    if body.disabled is not None and body.disabled != user.disabled:
        user.disabled = body.disabled
        if body.disabled:
            user.token_version = (user.token_version or 0) + 1  # sign them out everywhere
        changes["disabled"] = body.disabled
    if body.is_admin is not None and body.is_admin != user.is_admin:
        user.is_admin = body.is_admin
        changes["is_admin"] = body.is_admin
    if changes:
        audit(db, admin, "user.update", "user", user.id, email=user.email, **changes)
    db.commit()
    return {"id": user.id, "disabled": user.disabled, "is_admin": user.is_admin}


# ---------------------------------------------------------------- roles
class RoleIn(BaseModel):
    role_name: str = Field(min_length=2, max_length=150)
    category: str
    description: str = Field(default="", max_length=2000)
    requirements: str = Field(default="", max_length=2000)
    coding_role: bool = False
    active: bool = True

    @field_validator("role_name", "description", "requirements")
    @classmethod
    def strip(cls, value: str) -> str:
        return value.strip()

    @field_validator("category")
    @classmethod
    def known_category(cls, value: str) -> str:
        if value.lower() not in CATEGORIES:
            raise ValueError("Category must be technical or government")
        return value.lower()


def _role(r: JobRole, interviews: int = 0) -> dict:
    return {"id": r.id, "role_name": r.role_name, "category": r.category, "description": r.description,
            "requirements": r.requirements, "coding_role": r.coding_role, "active": r.active, "interviews": interviews}


@router.get("/roles")
def admin_roles(_: User = Depends(get_admin_user), db: Session = Depends(get_db)):
    counts = dict(db.query(Interview.job_role_id, func.count(Interview.id)).group_by(Interview.job_role_id).all())
    return [_role(r, counts.get(r.id, 0)) for r in db.query(JobRole).order_by(JobRole.category, JobRole.role_name).all()]


@router.post("/roles")
def create_role(body: RoleIn, admin: User = Depends(get_admin_user), db: Session = Depends(get_db)):
    if db.query(JobRole).filter(func.lower(JobRole.role_name) == body.role_name.lower()).first():
        raise HTTPException(409, "A role with this name already exists")
    role = JobRole(**body.model_dump())
    db.add(role)
    db.flush()
    audit(db, admin, "role.create", "role", role.id, role_name=role.role_name)
    db.commit()
    return _role(role)


@router.patch("/roles/{role_id}")
def update_role(role_id: str, body: RoleIn, admin: User = Depends(get_admin_user), db: Session = Depends(get_db)):
    role = db.get(JobRole, role_id)
    if not role:
        raise HTTPException(404, "Role not found")
    clash = db.query(JobRole).filter(func.lower(JobRole.role_name) == body.role_name.lower(), JobRole.id != role.id).first()
    if clash:
        raise HTTPException(409, "A role with this name already exists")
    before = _role(role)
    for key, value in body.model_dump().items():
        setattr(role, key, value)
    changed = {k: v for k, v in body.model_dump().items() if before.get(k) != v}
    if changed:
        audit(db, admin, "role.update", "role", role.id, role_name=role.role_name, changes=list(changed))
    db.commit()
    return _role(role)


# ---------------------------------------------------------------- question bank
class QuestionIn(BaseModel):
    question: str = Field(min_length=15, max_length=1000)
    category: str
    difficulty: str = "Intermediate"
    topic: str = Field(default="", max_length=150)
    points: str = Field(default="", max_length=1500)
    roles: list[str] = Field(default_factory=lambda: ["*"], max_length=30)
    active: bool = True

    @field_validator("question", "topic", "points")
    @classmethod
    def strip(cls, value: str) -> str:
        return " ".join(value.split())

    @field_validator("category")
    @classmethod
    def known_category(cls, value: str) -> str:
        if value not in QUESTION_CATEGORIES:
            raise ValueError("Unknown interview category")
        return value

    @field_validator("difficulty")
    @classmethod
    def known_difficulty(cls, value: str) -> str:
        if value not in DIFFICULTIES:
            raise ValueError("Difficulty must be Beginner, Intermediate or Advanced")
        return value


def _check_roles(db: Session, roles: list[str]) -> list[str]:
    roles = [r.strip() for r in roles if r.strip()] or ["*"]
    if "*" in roles:
        return ["*"]
    known = {name for (name,) in db.query(JobRole.role_name).all()}
    unknown = [r for r in roles if r not in known]
    if unknown:
        raise HTTPException(400, f"Unknown role: {unknown[0]}")
    return roles


@router.get("/questions")
def list_questions(q: str = Query("", max_length=100), category: str = Query("", max_length=50), _: User = Depends(get_admin_user),
                   db: Session = Depends(get_db)):
    question_bank.seed(db)
    query = db.query(BankQuestion)
    if category:
        query = query.filter(BankQuestion.category == category)
    if q.strip():
        like = f"%{q.strip().lower()}%"
        query = query.filter(or_(func.lower(BankQuestion.question).like(like), func.lower(BankQuestion.topic).like(like)))
    return [question_bank.as_item(r) for r in query.order_by(BankQuestion.category, BankQuestion.created_at).all()]


@router.post("/questions")
def create_question(body: QuestionIn, admin: User = Depends(get_admin_user), db: Session = Depends(get_db)):
    question_bank.seed(db)
    row = BankQuestion(roles=json.dumps(_check_roles(db, body.roles)), category=body.category, difficulty=body.difficulty,
                       topic=body.topic, question=body.question, points=body.points, active=body.active)
    db.add(row)
    db.flush()
    audit(db, admin, "question.create", "question", row.id, question=row.question[:120])
    db.commit()
    question_bank.invalidate()
    return question_bank.as_item(row)


@router.patch("/questions/{question_id}")
def update_question(question_id: str, body: QuestionIn, admin: User = Depends(get_admin_user), db: Session = Depends(get_db)):
    row = db.get(BankQuestion, question_id)
    if not row:
        raise HTTPException(404, "Question not found")
    before = question_bank.as_item(row)
    row.roles = json.dumps(_check_roles(db, body.roles))
    for key in ("category", "difficulty", "topic", "question", "points", "active"):
        setattr(row, key, getattr(body, key))
    changed = [k for k, v in question_bank.as_item(row).items() if before.get(k) != v]
    if changed:
        audit(db, admin, "question.update", "question", row.id, question=row.question[:120], changes=changed)
    db.commit()
    question_bank.invalidate()
    return question_bank.as_item(row)


# ---------------------------------------------------------------- support and audit
@router.get("/support")
def support_messages(page: int = Query(1, ge=1), _: User = Depends(get_admin_user), db: Session = Depends(get_db)):
    rows = db.query(SupportMessage).order_by(SupportMessage.created_at.desc()).offset((page - 1) * 25).limit(25).all()
    return [{"id": m.id, "email": m.email, "subject": m.subject, "body": m.body, "created_at": _iso(m.created_at)} for m in rows]


@router.get("/audit")
def audit_log(page: int = Query(1, ge=1), _: User = Depends(get_admin_user), db: Session = Depends(get_db)):
    total = db.query(AuditEvent).count()
    rows = db.query(AuditEvent).order_by(AuditEvent.created_at.desc()).offset((page - 1) * 50).limit(50).all()
    return {"total": total, "page": page, "events": [{
        "id": e.id, "actor_email": e.actor_email, "action": e.action, "target_type": e.target_type, "target_id": e.target_id,
        "detail": json.loads(e.detail or "{}"), "created_at": _iso(e.created_at)} for e in rows]}
