"""A personal practice plan built from the candidate's own scored answers.

- Retry queue: answers that scored below WEAK, ordered by how weak they were and how long ago (spaced repetition).
  A question leaves the queue once a retry of it scores MASTERED or more.
- Recommended next session: the role practised most recently, the weakest interview type, and a difficulty that
  moves up or down with recent results.
- Weekly goal and streak from practice dates.
Only the candidate's own data is used; nothing here judges personality or employability.
"""
from datetime import date, datetime, timedelta, timezone

from sqlalchemy.orm import Session, joinedload

from app.models import Interview, Question, User
from app.services.assessment import RUBRIC, answer_average

WEAK = 60.0
MASTERED = 70.0
WEEKLY_GOAL = 3
LEVELS = ["Beginner", "Intermediate", "Advanced"]


def _when(row: Interview) -> datetime:
    value = row.completed_at or row.started_at or row.scheduled_at or datetime.min.replace(tzinfo=timezone.utc)
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _attempts(db: Session, user: User) -> dict[str, list[dict]]:
    """Every scored attempt per original question (a retry counts toward the question it repeats)."""
    rows = (db.query(Interview).options(joinedload(Interview.questions).joinedload(Question.response), joinedload(Interview.role))
            .filter(Interview.user_id == user.id, Interview.status == "completed").all())
    attempts: dict[str, list[dict]] = {}
    for interview in rows:
        for question in interview.questions:
            if question.is_followup or not question.response or not question.response.scores:
                continue
            score = question.response.scores[-1]
            root = question.parent_question_id or question.id
            attempts.setdefault(root, []).append({
                "question_id": question.id, "question": question.question_text, "topic": question.topic,
                "category": question.category, "difficulty": question.difficulty, "score": round(answer_average(score), 1),
                "when": _when(interview), "role": interview.role.role_name if interview.role else "", "interview_id": interview.id,
                "comments": score.comments,
            })
    for items in attempts.values():
        items.sort(key=lambda a: a["when"])
    return attempts


def retry_queue(db: Session, user: User, limit: int = 10) -> list[dict]:
    now = datetime.now(timezone.utc)
    queue = []
    for root, items in _attempts(db, user).items():
        latest, first = items[-1], items[0]
        if latest["score"] >= MASTERED or (len(items) == 1 and latest["score"] >= WEAK):
            continue
        days = max(0, (now - latest["when"]).days)
        # Weaker and older answers come first; a fresh failed retry waits a day before coming back.
        priority = (WEAK - min(latest["score"], WEAK)) + min(days, 14) * 2 - (15 if len(items) > 1 and days < 1 else 0)
        queue.append({
            "question_id": root, "question": first["question"], "topic": first["topic"], "category": first["category"],
            "role": first["role"], "first_score": first["score"], "latest_score": latest["score"], "attempts": len(items),
            "last_practised": latest["when"].isoformat(), "days_ago": days, "priority": round(priority, 1),
            "tip": latest["comments"][:240],
        })
    queue.sort(key=lambda q: -q["priority"])
    return queue[:limit]


def improvements(db: Session, user: User, limit: int = 5) -> list[dict]:
    """Questions whose retry scored higher than the first attempt."""
    out = []
    for items in _attempts(db, user).values():
        if len(items) > 1 and items[-1]["score"] > items[0]["score"]:
            out.append({"question": items[0]["question"], "from": items[0]["score"], "to": items[-1]["score"], "attempts": len(items)})
    out.sort(key=lambda x: -(x["to"] - x["from"]))
    return out[:limit]


def _streak(days: set[date], today: date) -> int:
    streak, cursor = 0, today if today in days else today - timedelta(days=1)
    while cursor in days:
        streak += 1
        cursor -= timedelta(days=1)
    return streak


def plan(db: Session, user: User) -> dict:
    rows = (db.query(Interview).options(joinedload(Interview.assessment), joinedload(Interview.role))
            .filter(Interview.user_id == user.id).all())
    completed = sorted([r for r in rows if r.status == "completed" and r.assessment], key=_when)
    today = datetime.now(timezone.utc).date()
    days = {_when(r).date() for r in completed}
    week_start = today - timedelta(days=today.weekday())
    this_week = sum(1 for r in completed if _when(r).date() >= week_start)

    criteria: dict[str, list[float]] = {name: [] for name in RUBRIC}
    for row in completed[-5:]:
        for detail in row.assessment.details:
            if detail.criterion in criteria:
                criteria[detail.criterion].append(detail.score)
    weakest = sorted(({"criterion": k, "score": round(sum(v) / len(v), 1)} for k, v in criteria.items() if v), key=lambda c: c["score"])

    by_type: dict[str, list[float]] = {}
    for row in completed[-10:]:
        by_type.setdefault(row.interview_type, []).append(row.assessment.overall_score)
    weakest_type = min(by_type, key=lambda t: sum(by_type[t]) / len(by_type[t])) if by_type else None

    recommendation = None
    if completed:
        last = completed[-1]
        recent = [r.assessment.overall_score for r in completed[-3:]]
        level = LEVELS.index(last.difficulty) if last.difficulty in LEVELS else 1
        average = sum(recent) / len(recent)
        if len(recent) >= 2 and average >= 75:
            level, reason = min(level + 1, 2), f"your last {len(recent)} sessions averaged {average:.0f}%, so try a harder level"
        elif average < 45:
            level, reason = max(level - 1, 0), f"your recent sessions averaged {average:.0f}%, so build confidence one level down"
        else:
            reason = f"your recent sessions averaged {average:.0f}%; keep this level until you are consistently above 75%"
        kind = weakest_type or last.interview_type
        recommendation = {
            "job_role_id": last.job_role_id, "role_name": last.role.role_name if last.role and last.role.active else None,
            "interview_type": kind, "difficulty": LEVELS[level], "duration_minutes": 15,
            "reason": (f"{kind} is your lowest-scoring interview type recently; {reason}." if len(by_type) > 1
                       else reason[0].upper() + reason[1:] + "."),
        }
        if recommendation["role_name"] is None:
            recommendation = None  # the role was retired

    queue = retry_queue(db, user)
    return {
        "weekly_goal": WEEKLY_GOAL, "this_week": this_week, "streak_days": _streak(days, today),
        "weakest_criteria": weakest[:3], "retry_queue": queue, "retry_count": len(queue),
        "improvements": improvements(db, user), "recommendation": recommendation,
        "thresholds": {"weak": WEAK, "mastered": MASTERED},
    }
