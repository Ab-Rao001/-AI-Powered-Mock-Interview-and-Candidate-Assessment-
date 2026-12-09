from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.config import STORAGE_DIR
from app.database import get_db
from app.deps import get_current_user
from app.models import Interview, JobRole, Notification, Resume, ResumeAnalysis, User
from app.services import progress
from app.services.cv_analysis import analyze
from app.services.documents import UploadTooLarge, dumps, extension_ok, extract_text, loads, read_upload, save_upload, split_sections, find_skills, validate_upload_content

router = APIRouter(prefix="/api/resumes", tags=["resumes"])


def _resume_out(row: Resume, db: Session) -> dict:
    latest = (
        db.query(ResumeAnalysis)
        .filter(ResumeAnalysis.resume_id == row.id)
        .order_by(ResumeAnalysis.created_at.desc())
        .first()
    )
    analysis = None
    if latest:
        analysis = {
            "id": latest.id,
            "job_role_id": latest.job_role_id,
            "role_name": latest.role.role_name if latest.role else "",
            "match_score": latest.match_score,
            "strengths": loads(latest.strengths, []),
            "improvement_areas": loads(latest.improvement_areas, []),
            "missing_skills": loads(latest.missing_skills, []),
            "suggestions": loads(latest.suggestions, []),
            "profile_findings": loads(latest.profile_findings, []),
            "method": latest.method,
            "role_fit": loads(latest.role_fit, {}),
            "created_at": latest.created_at.isoformat(),
        }
    sections = loads(row.sections_json, {})
    return {
        "id": row.id,
        "file_name": row.file_name,
        "status": row.status,
        "error_message": row.error_message,
        "is_active": row.is_active,
        "uploaded_at": row.uploaded_at.isoformat(),
        "skills": find_skills(row.extracted_text or ""),
        "sections": sections,
        "preview": (row.extracted_text or "")[:1200],
        "analysis": analysis,
    }


@router.get("")
def list_resumes(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.query(Resume).filter(Resume.user_id == user.id).order_by(Resume.uploaded_at.desc()).all()
    return [_resume_out(r, db) for r in rows]


@router.post("")
async def upload_resume(
    file: UploadFile = File(...),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not file.filename or not extension_ok(file.filename, allow_txt=False):
        raise HTTPException(400, "Upload a PDF or DOCX file")
    try:
        data = await read_upload(file)
        validate_upload_content(file.filename, data, allow_txt=False)
        path = save_upload(STORAGE_DIR / "resumes", file.filename, data)
        text = extract_text(path)
    except UploadTooLarge as exc:
        raise HTTPException(413, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:
        raise HTTPException(400, "The file could not be read. Use a text-based PDF or DOCX under 10 MB.") from exc
    if len(text) < 40:
        path.unlink(missing_ok=True)
        raise HTTPException(400, "No readable text was found. Scanned image-only files are not supported.")
    for old in db.query(Resume).filter(Resume.user_id == user.id, Resume.is_active.is_(True)).all():
        old.is_active = False
    row = Resume(
        user_id=user.id,
        file_name=file.filename,
        file_path=str(path),
        extracted_text=text,
        sections_json=dumps(split_sections(text)),
        status="processed",
        is_active=True,
    )
    db.add(row)
    db.add(Notification(user_id=user.id, message=f"{file.filename} finished processing.", link="/resume"))
    db.commit()
    db.refresh(row)
    return _resume_out(row, db)


@router.post("/{resume_id}/analyze")
def analyze_resume(resume_id: str, job_role_id: str = Form(...), user: User = Depends(get_current_user), db: Session = Depends(get_db),
                   progress_id: str | None = Header(None, alias="X-Progress-Id")):
    with progress.track(progress_id, user.id):
        return _analyze_resume(resume_id, job_role_id, user, db)


def _analyze_resume(resume_id: str, job_role_id: str, user: User, db: Session):
    row = db.get(Resume, resume_id)
    if not row or row.user_id != user.id:
        raise HTTPException(404, "Resume not found")
    role = db.get(JobRole, job_role_id)
    if not role:
        raise HTTPException(400, "Select a valid job role")
    if row.status != "processed" or not row.extracted_text:
        raise HTTPException(400, "This resume has no extracted text to analyze")
    result = analyze(
        row,
        role,
        professional_summary=user.professional_summary,
        profile_links=user.profile_links,
        opted_in=user.consent_profile_analysis,
    )
    saved = ResumeAnalysis(
        resume_id=row.id,
        job_role_id=role.id,
        match_score=result["match_score"],
        strengths=dumps(result["strengths"]),
        improvement_areas=dumps(result["improvement_areas"]),
        missing_skills=dumps(result["missing_skills"]),
        suggestions=dumps(result["suggestions"]),
        profile_findings=dumps(result["profile_findings"]),
        method=result["method"],
        role_fit=dumps(result["role_fit"]),
    )
    user.target_role_id = role.id
    db.add(saved)
    db.commit()
    db.refresh(row)
    return _resume_out(row, db)


@router.get("/{resume_id}/file")
def download_resume(resume_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    row = db.get(Resume, resume_id)
    if not row or row.user_id != user.id:
        raise HTTPException(404, "Resume not found")
    path = Path(row.file_path)
    if not path.is_file():
        raise HTTPException(404, "The original file is no longer stored")
    media = "application/pdf" if path.suffix.lower() == ".pdf" else "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    return FileResponse(path, media_type=media, filename=row.file_name)


@router.delete("/{resume_id}")
def delete_resume(resume_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    row = db.get(Resume, resume_id)
    if not row or row.user_id != user.id:
        raise HTTPException(404, "Resume not found")
    # Past interviews keep their questions and reports; they only lose the link to this file.
    db.query(Interview).filter(Interview.resume_id == row.id).update({Interview.resume_id: None}, synchronize_session=False)
    db.delete(row)
    db.commit()
    Path(row.file_path).unlink(missing_ok=True)
    return {"message": "Resume removed"}
