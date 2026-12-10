from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.database import get_db
from app.deps import get_current_user
from app.models import JobRole, ResearchSource, User

router = APIRouter(prefix="/api/roles", tags=["roles"])


def _source(row: ResearchSource) -> dict:
    return {
        "id": row.id,
        "source_title": row.source_title,
        "source_url": row.source_url,
        "relevant_content": row.relevant_content,
        "publication_date": row.publication_date,
        "source_type": row.source_type,
        "retrieved_at": row.retrieved_at.isoformat() if row.retrieved_at else None,
    }


@router.get("")
def list_roles(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    rows = db.query(JobRole).filter(JobRole.active.is_(True)).order_by(JobRole.category, JobRole.role_name).all()
    return [
        {
            "id": r.id,
            "role_name": r.role_name,
            "category": r.category,
            "description": r.description,
            "requirements": r.requirements,
            "coding_role": r.coding_role,
        }
        for r in rows
    ]


@router.post("/{role_id}/research")
def research(role_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    role = db.get(JobRole, role_id)
    if not role:
        raise HTTPException(404, "Role not found")
    from app.services.research import collect_sources, practised_urls, research_status

    avoid = practised_urls(db, user.id)
    db.query(ResearchSource).filter(ResearchSource.job_role_id == role.id, ResearchSource.user_id == user.id).delete()
    rows = collect_sources(role, user.id, avoid)
    if not rows:
        raise HTTPException(503, "Role information could not be retrieved. Try again later.")
    for row in rows:
        db.add(row)
    user.target_role_id = role.id
    db.commit()
    saved = (
        db.query(ResearchSource)
        .filter(ResearchSource.job_role_id == role.id, ResearchSource.user_id == user.id)
        .order_by(ResearchSource.retrieved_at.desc())
        .all()
    )
    return {"role": role.role_name, "sources": [_source(s) for s in saved], "status": research_status(saved, role.category == "government")}


@router.get("/{role_id}/research")
def get_research(role_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    role = db.get(JobRole, role_id)
    if not role:
        raise HTTPException(404, "Role not found")
    saved = (
        db.query(ResearchSource)
        .filter(ResearchSource.job_role_id == role.id, ResearchSource.user_id == user.id)
        .order_by(ResearchSource.retrieved_at.desc())
        .all()
    )
    from app.services.research import research_status

    return {"role": role.role_name, "sources": [_source(s) for s in saved], "status": research_status(saved, role.category == "government") if saved else None}
