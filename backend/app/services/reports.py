"""Interview completion: score answers, build the assessment, and assemble the saved report."""
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from types import SimpleNamespace

from sqlalchemy.orm import Session

from app.models import AnswerScore, Interview, Notification, Report
from app.services.assessment import RUBRIC, TIPS, answer_average, band, build_assessment, method_summary, score_answer
from app.services.reports_pdf import write_report_pdf

DISCLAIMER = (
    "This assessment is practice guidance based only on the answers you submitted. "
    "It is not a hiring decision or a measure of personality, honesty, or employability."
)
MAX_PARALLEL_SCORING = 4


def _score_all(interview: Interview) -> list[AnswerScore]:
    """Score answers in parallel. Workers get plain snapshots, never ORM objects bound to the session."""
    jobs = [
        (
            SimpleNamespace(question_text=q.question_text, reference_points=q.reference_points),
            SimpleNamespace(id=q.response.id, answer_text=q.response.answer_text, transcript_confidence=q.response.transcript_confidence),
        )
        for q in interview.questions
        if q.response and q.response.answer_text.strip()
    ]
    with ThreadPoolExecutor(max_workers=min(MAX_PARALLEL_SCORING, max(1, len(jobs)))) as pool:
        return list(pool.map(lambda job: score_answer(job[0], job[1], interview.interview_type), jobs))


def _recommendations(interview: Interview, details, topic_scores: dict[str, list[float]]) -> list[dict]:
    recs = [{"title": f"Improve {d.criterion.lower()}", "detail": TIPS[d.criterion]}
            for d in sorted(details, key=lambda d: d.score) if d.score < 70][:3]
    weak_topics = sorted(((sum(v) / len(v), t) for t, v in topic_scores.items() if t), key=lambda x: x[0])
    for average, topic in weak_topics[:2]:
        if average < 70:
            recs.append({"title": f"Revise: {topic}", "detail": f"Your answers on this topic averaged {round(average)}%. Review your notes, then practise it again."})
    if interview.interview_type in {"Government", "Pakistan Affairs", "General Knowledge", "Current Affairs", "Situational judgment"}:
        recs.append({"title": "Name a Pakistan-specific example", "detail": "Mention an institution, constitutional article, or a recent development you can cite a source for."})
    elif interview.interview_type in {"Behavioral", "HR / General"}:
        recs.append({"title": "Practise structured answers", "detail": "Situation, action, then result."})
    else:
        recs.append({"title": "Add a measurable result", "detail": "Include a number, trade-off, or constraint."})
    if all(d.score >= 70 for d in details):
        recs.append({"title": "Raise the difficulty", "detail": "Try an advanced session on the same role."})
    return recs


def complete(db: Session, interview: Interview) -> Report:
    """Score, assess, and save the report for an interview with at least one answer. Caller commits."""
    scores = _score_all(interview)
    for existing in db.query(AnswerScore).filter(AnswerScore.response_id.in_([s.response_id for s in scores])).all():
        db.delete(existing)
    db.flush()
    for score in scores:
        db.add(score)
    assessment, details = build_assessment(interview, scores)
    db.add(assessment)
    db.flush()
    for detail in details:
        detail.assessment_id = assessment.id
        db.add(detail)

    by_response = {s.response_id: s for s in scores}
    answers, topic_scores = [], {}
    for question in sorted(interview.questions, key=lambda q: (q.order_index, q.is_followup)):
        score = by_response.get(question.response.id) if question.response else None
        if not score:
            continue
        average = round(answer_average(score), 1)
        topic_scores.setdefault(question.topic, []).append(average)
        answers.append({
            "question": question.question_text,
            "answer": question.response.answer_text,
            "topic": question.topic,
            "difficulty": question.difficulty,
            "source_title": question.source_title,
            "source_url": question.source_url,
            "is_followup": question.is_followup,
            "average": average,
            "scores": {name: getattr(score, field) for name, (field, _) in RUBRIC.items()},
            # Flat fields kept for reports and clients created before the six-criterion rubric.
            "relevance": score.relevance,
            "comments": score.comments,
            "rewrite": score.rewrite,
            "method": score.method,
            "low_confidence": score.low_confidence,
            "speech": {
                "words_per_minute": question.response.speech.words_per_minute,
                "pace_feedback": question.response.speech.pace_feedback,
                "clarity_feedback": question.response.speech.clarity_feedback,
                "filler_word_observations": question.response.speech.filler_word_observations,
            } if question.response.speech else None,
        })
    completed_at = datetime.now(timezone.utc)
    content = {
        "role": interview.role.role_name,
        "role_category": interview.role.category,
        "interview_type": interview.interview_type,
        "difficulty": interview.difficulty,
        "duration_minutes": interview.duration_minutes,
        "question_source": interview.question_source,
        "started_at": interview.started_at.isoformat() if interview.started_at else None,
        "completed_at": completed_at.isoformat(),
        "overall_score": assessment.overall_score,
        "overall_band": band(assessment.overall_score),
        "feedback": assessment.feedback,
        "details": [{"criterion": d.criterion, "score": d.score, "comments": d.comments} for d in details],
        "strengths": [d.criterion for d in details if d.score >= 70],
        "improvements": [{"criterion": d.criterion, "tip": TIPS[d.criterion]} for d in sorted(details, key=lambda d: d.score) if d.score < 70],
        "topics": [{"topic": t, "score": round(sum(v) / len(v), 1)} for t, v in topic_scores.items() if t],
        "answers": answers,
        "answered": len(answers),
        "unanswered": sum(1 for q in interview.questions if not q.response),
        "recommendations": _recommendations(interview, details, topic_scores),
        "scoring_method": method_summary(scores),
        "rubric": [{"criterion": name, "description": desc} for name, (_, desc) in RUBRIC.items()],
        "disclaimer": DISCLAIMER,
    }
    report = Report(assessment_id=assessment.id, report_content=json.dumps(content))
    db.add(report)
    db.flush()
    try:
        report.pdf_path = write_report_pdf(report.id, content)
    except Exception:  # the PDF can be regenerated on download; never lose the report over it
        report.pdf_path = ""
    interview.status = "completed"
    interview.completed_at = completed_at
    db.add(Notification(user_id=interview.user_id, message=f"Report ready: {interview.role.role_name}.", link=f"/reports/{report.id}"))
    return report
