from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy.orm import Session

from app.database import get_db
from app.deps import get_current_user
from app.models import User
from app.security import hash_password, verify_password

router = APIRouter(prefix="/api/profile", tags=["profile"])


class ProfileIn(BaseModel):
    full_name: str | None = Field(default=None, min_length=2, max_length=150)
    education: str | None = None
    field_of_study: str | None = None
    experience_level: str | None = None
    preferred_category: str | None = None
    target_role_id: str | None = None
    consent_audio: bool | None = None
    consent_video: bool | None = None
    consent_profile_analysis: bool | None = None
    theme: str | None = None
    notify_email: bool | None = None
    practice_reminders: bool | None = None
    professional_summary: str | None = None
    profile_links: str | None = None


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
    for key, value in data.items():
        setattr(user, key, value if value is not None else "")
    db.commit()
    db.refresh(user)
    from app.routers.auth import _public_user

    return _public_user(user)


@router.post("/password")
def change_password(body: PasswordIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if not verify_password(body.current_password, user.password_hash):
        raise HTTPException(400, "Current password is incorrect")
    user.password_hash = hash_password(body.new_password)
    db.commit()
    return {"message": "Password updated"}


@router.get("/export")
def export_data(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    from app.models import Interview, Resume, Syllabus
    from app.routers.auth import _public_user

    resumes = db.query(Resume).filter(Resume.user_id == user.id).all()
    syllabi = db.query(Syllabus).filter(Syllabus.user_id == user.id).all()
    interviews = db.query(Interview).filter(Interview.user_id == user.id).all()
    return {
        "profile": _public_user(user),
        "resumes": [{"id": r.id, "file_name": r.file_name, "uploaded_at": r.uploaded_at.isoformat()} for r in resumes],
        "syllabi": [{"id": s.id, "title": s.title, "uploaded_at": s.uploaded_at.isoformat()} for s in syllabi],
        "interviews": [{"id": i.id, "status": i.status, "type": i.interview_type} for i in interviews],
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
