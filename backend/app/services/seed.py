from sqlalchemy.orm import Session

from app.data.roles import ROLES
from app.models import JobRole


def seed_roles(db: Session) -> None:
    existing = {row.role_name for row in db.query(JobRole).all()}
    for item in ROLES:
        if item["role_name"] in existing:
            continue
        db.add(JobRole(**item))
    db.commit()
