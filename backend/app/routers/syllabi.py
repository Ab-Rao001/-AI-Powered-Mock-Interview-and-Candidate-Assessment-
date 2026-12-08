from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy.orm import Session

from app.config import STORAGE_DIR
from app.database import get_db
from app.deps import get_current_user
from app.models import Interview, Syllabus, User
from app.services.documents import UploadTooLarge, dumps, extension_ok, extract_text, loads, read_upload, save_upload, validate_upload_content
from app.services.topics import extract_subjects

router = APIRouter(prefix="/api/syllabi", tags=["syllabi"])


def _out(row: Syllabus) -> dict:
    return {
        "id": row.id,
        "title": row.title,
        "file_name": row.file_name,
        "status": row.status,
        "error_message": row.error_message,
        "topics": loads(row.topics_json, []),
        "subjects": loads(row.subjects_json, []),
        "topic_method": row.topic_method,
        "preview": (row.extracted_text or "")[:800],
        "uploaded_at": row.uploaded_at.isoformat(),
    }


@router.get("")
def list_syllabi(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.query(Syllabus).filter(Syllabus.user_id == user.id).order_by(Syllabus.uploaded_at.desc()).all()
    return [_out(r) for r in rows]


@router.post("")
async def upload_syllabus(
    file: UploadFile = File(...),
    title: str = Form("", max_length=255),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not file.filename or not extension_ok(file.filename, allow_txt=True):
        raise HTTPException(400, "Upload a PDF, DOCX, or TXT file")
    try:
        data = await read_upload(file)
        validate_upload_content(file.filename, data, allow_txt=True)
        path = save_upload(STORAGE_DIR / "syllabi", file.filename, data)
        text = extract_text(path)
    except UploadTooLarge as exc:
        raise HTTPException(413, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:
        raise HTTPException(400, "The file could not be read.") from exc
    if len(text) < 40:
        path.unlink(missing_ok=True)
        raise HTTPException(400, "No extractable content. Upload a text-based document.")
    clean_title = (title or file.filename).strip()[:255]
    subjects, topics, topic_method = extract_subjects(text, clean_title)
    if not topics:
        path.unlink(missing_ok=True)
        raise HTTPException(400, "Topics could not be identified. Add headings to the document.")
    row = Syllabus(
        user_id=user.id,
        title=clean_title,
        file_name=file.filename,
        file_path=str(path),
        extracted_text=text,
        topics_json=dumps(topics),
        subjects_json=dumps(subjects),
        topic_method=topic_method,
        status="processed",
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return _out(row)


@router.delete("/{syllabus_id}")
def delete_syllabus(syllabus_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    row = db.get(Syllabus, syllabus_id)
    if not row or row.user_id != user.id:
        raise HTTPException(404, "Study material not found")
    db.query(Interview).filter(Interview.syllabus_id == row.id).update({Interview.syllabus_id: None}, synchronize_session=False)
    db.delete(row)
    db.commit()
    if row.file_path:
        Path(row.file_path).unlink(missing_ok=True)
    return {"message": "Study material removed"}
