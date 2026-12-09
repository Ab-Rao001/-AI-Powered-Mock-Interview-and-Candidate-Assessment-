"""The curated question bank: stored in the database so admins can edit it, seeded from app/data/question_bank.py."""
import json
import threading
import time

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.data.question_bank import BANK
from app.database import SessionLocal
from app.models import BankQuestion

CACHE_SECONDS = 60
_lock = threading.Lock()
_cache: dict = {"at": 0.0, "items": None}


def as_item(row: BankQuestion) -> dict:
    return {"id": row.id, "roles": json.loads(row.roles or '["*"]'), "category": row.category, "difficulty": row.difficulty,
            "topic": row.topic, "question": row.question, "points": row.points, "active": row.active}


def seed(db: Session) -> None:
    """Fill an empty bank once; afterwards admins own it (deactivated questions stay deactivated)."""
    if db.query(BankQuestion.id).first():
        return
    for item in BANK:
        db.add(BankQuestion(roles=json.dumps(item["roles"]), category=item["category"], difficulty=item["difficulty"],
                            topic=item.get("topic", ""), question=item["question"], points=item.get("points", "")))
    db.commit()


def invalidate() -> None:
    with _lock:
        _cache["at"] = 0.0


def items() -> list[dict]:
    """Active bank questions (cached for a minute). Falls back to the built-in bank if the table is empty or missing."""
    with _lock:
        if _cache["items"] is not None and time.monotonic() - _cache["at"] < CACHE_SECONDS:
            return _cache["items"]
    db = SessionLocal()
    try:
        rows = db.query(BankQuestion).all()
        loaded = [as_item(r) for r in rows if r.active] if rows else list(BANK)
    except SQLAlchemyError:  # database not migrated yet
        loaded = list(BANK)
    finally:
        db.close()
    with _lock:
        _cache.update(at=time.monotonic(), items=loaded)
    return loaded
