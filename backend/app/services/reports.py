"""Interview completion: score answers, build the assessment, and assemble the saved report."""
import json
import logging
import re
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import datetime, timezone
from threading import Lock
from types import SimpleNamespace

from sqlalchemy.orm import Session

from app.database import SessionLocal
from app.models import AnswerScore, Interview, InterviewResponse, Notification, Question, Report
from app.services import adaptive, levels, panel, presence
from app.services.assessment import RUBRIC, TIPS, answer_average, band, build_assessment, method_summary, score_answer
from app.services.llm import complete_json, last_model, llm_available
from app.services.reports_pdf import write_report_pdf

logger = logging.getLogger(__name__)

DISCLAIMER = (
    "This assessment is practice guidance based only on the answers you submitted. "
    "It is not a hiring decision or a measure of personality, honesty, or employability."
)
MAX_PARALLEL_SCORING = 4
SUMMARY_SCHEMA = {"type": "object", "properties": {"summary": {"type": "string", "minLength": 80, "maxLength": 700}}, "required": ["summary"]}

# Answers are scored in the background as soon as they are submitted, while the candidate works on
# the next question: local LLM feedback takes ~20 s per answer on a CPU. Results are kept in memory,
# keyed by the exact answer text, so an edited answer is re-scored; a restart just means scoring at
# completion as before. One worker: Ollama processes one request at a time on a CPU anyway.
_prescore_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="prescore")
_prescored: dict[tuple[str, int], Future] = {}
_prescored_lock = Lock()
MAX_PRESCORED = 500


def _snapshot(question) -> tuple[SimpleNamespace, SimpleNamespace]:
    return (
        SimpleNamespace(question_text=question.question_text, reference_points=question.reference_points,
                        category=question.category, source_title=question.source_title,
                        source_excerpt=question.source_excerpt),
        SimpleNamespace(id=question.response.id, answer_text=question.response.answer_text,
                        transcript_confidence=question.response.transcript_confidence),
    )


def _level(interview) -> str:
    return levels.feedback_brief(interview.experience_level, interview.role)


def prescore(question, interview_type: str) -> None:
    """Start scoring one submitted answer in the background (no database access in the worker)."""
    level = _level(question.interview)
    q, r = _snapshot(question)
    key = (r.id, hash(r.answer_text))
    with _prescored_lock:
        if key in _prescored:
            return
        if len(_prescored) >= MAX_PRESCORED:
            _prescored.pop(next(iter(_prescored)))
        _prescored[key] = _prescore_pool.submit(score_answer, q, r, interview_type, level)


def background_score(question, timeout: float = 0) -> float | None:
    """The average rubric score of an answer scored in the background, waiting up to ``timeout`` seconds for it;
    None when it was never queued (a restart), is still running, or failed. Leaves the result for the report."""
    response = question.response
    if response is None or not response.answer_text.strip():
        return None
    with _prescored_lock:
        future = _prescored.get((response.id, hash(response.answer_text)))
    if future is None:
        return None
    try:
        return answer_average(future.result(timeout=timeout))
    except Exception:  # still running (TimeoutError) or failed: decide without it
        return None


def _score_all(interview: Interview) -> list[AnswerScore]:
    """Use background scores where ready (or running); score the rest in parallel. Workers get plain snapshots."""
    # The candidate's own questions for the interviewer are coached, not scored (services/levels.py).
    jobs = [_snapshot(q) for q in interview.questions
            if q.response and q.response.answer_text.strip() and not levels.is_ask_turn(q)]
    pending, level = [], _level(interview)
    with _prescored_lock:
        futures = [_prescored.pop((r.id, hash(r.answer_text)), None) for _, r in jobs]
    with ThreadPoolExecutor(max_workers=min(MAX_PARALLEL_SCORING, max(1, len(jobs)))) as pool:
        for (q, r), future in zip(jobs, futures):
            pending.append(future or pool.submit(score_answer, q, r, interview.interview_type, level))
        scores = []
        for (q, r), future in zip(jobs, pending):
            try:
                scores.append(future.result())
            except Exception:  # a failed background job: score again here
                scores.append(score_answer(q, r, interview.interview_type, level))
    return scores


def _summary(content: dict) -> dict | None:
    """A short narrative summary of the report (Gemma 3 locally). Only facts from the report are given to it."""
    facts = {
        "role": content["role"], "interview_type": content["interview_type"], "overall_score": content["overall_score"],
        "band": content["overall_band"], "criteria": {d["criterion"]: d["score"] for d in content["details"]},
        "topics": {t["topic"]: t["score"] for t in content["topics"]},
        "answer_feedback": [a["comments"][:300] for a in content["answers"][:8]],
    }
    check = content.get("level_check")
    if check:
        facts["candidate_level"] = check["level"]
        facts["a_strong_answer_at_this_level_shows"] = check["expect"]
        facts["level_signs"] = {c["sign"]: f'{c["answers"]} of {c["of"]} answers' for c in check["checks"]}
    payload = complete_json(
        "You write the summary paragraph of a mock-interview practice report. Use only the facts given. "
        "In 3-4 sentences: the overall result, the strongest and weakest criteria or topics, and the single most useful next step "
        "(when a candidate level is given, the step that matters most at that level). "
        "Address the candidate as 'you'. Do not judge personality, confidence, honesty, or employability. Return JSON {\"summary\": string}.",
        json.dumps(facts), task="summary", schema=SUMMARY_SCHEMA,
    )
    text = clean_summary(str((payload or {}).get("summary") or ""))
    return {"text": text, "model": last_model("summary")} if len(text) > 40 else None


def clean_summary(text: str, max_sentences: int = 4) -> str:
    """Whole, distinct sentences only. Gemma sometimes "closes" its JSON string with a curly quote,
    so the string runs on and repeats itself until the length cap: cut there and drop repeats."""
    text = re.split(r"[”\"]\s*\}", text)[0]
    sentences, seen = [], set()
    for sentence in re.split(r"(?<=[.!?])\s+", text.strip()):
        if not sentence.endswith((".", "!", "?")):
            continue  # cut off mid-sentence
        key = re.sub(r"\W+", " ", sentence).strip().lower()
        if key and key not in seen:
            seen.add(key)
            sentences.append(sentence.strip())
    return " ".join(sentences[:max_sentences])


def _recommendations(interview: Interview, details, topic_scores: dict[str, list[float]], check: dict | None = None) -> list[dict]:
    level_recs = [{"title": f"At {check['level']} level: {c['sign'][0].lower()}{c['sign'][1:]}", "detail": c["tip"]}
                  for c in (check or {}).get("checks", []) if c["tip"]][:2]
    recs = level_recs + [{"title": f"Improve {d.criterion.lower()}", "detail": TIPS[d.criterion]}
            for d in sorted(details, key=lambda d: d.score) if d.score < 70][:3]
    weak_topics = sorted(((sum(v) / len(v), t) for t, v in topic_scores.items() if t), key=lambda x: x[0])
    for average, topic in weak_topics[:2]:
        if average < 70:
            recs.append({"title": f"Revise: {topic}", "detail": f"Your answers on this topic averaged {round(average)}%. Review your notes, then practise it again."})
    if interview.interview_type in {"Government", "Pakistan Affairs", "General Knowledge", "Current Affairs", "Situational judgment"}:
        recs.append({"title": "Name a Pakistan-specific example", "detail": "Mention an institution, constitutional article, or a recent development you can cite a source for."})
    elif interview.interview_type in {"Behavioral", "HR / General"}:
        recs.append({"title": "Practise structured answers", "detail": "Situation, action, then result."})
    elif not level_recs:
        recs.append({"title": "Add a measurable result", "detail": "Include a number, trade-off, or constraint."})
    if all(d.score >= 70 for d in details):
        recs.append({"title": "Raise the difficulty", "detail": "Try an advanced session on the same role."})
    return recs


def _previous_attempt(db: Session, question: Question) -> dict | None:
    """For a retried question: the most recent earlier scored attempt of the same original question."""
    if question.is_followup or not question.parent_question_id:
        return None
    root = question.parent_question_id
    earlier = (db.query(Question, Interview).join(Interview, Question.interview_id == Interview.id)
               .join(InterviewResponse, InterviewResponse.question_id == Question.id)
               .filter(Interview.user_id == question.interview.user_id, Interview.id != question.interview_id,
                       Interview.status == "completed", (Question.id == root) | (Question.parent_question_id == root))
               .all())
    attempts = [(q, i) for q, i in earlier if q.response and q.response.scores]
    if not attempts:
        return None
    q, i = max(attempts, key=lambda pair: pair[1].completed_at or datetime.min.replace(tzinfo=timezone.utc))
    return {"average": round(answer_average(q.response.scores[-1]), 1), "answer": q.response.answer_text[:1500],
            "completed_at": i.completed_at.isoformat() if i.completed_at else None, "attempts": len(attempts)}


def _candidate_questions(interview: Interview) -> dict | None:
    """What the candidate asked when invited to ask questions, with coaching notes; None if not reached."""
    turn = next((q for q in interview.questions if levels.is_ask_turn(q) and q.response), None)
    if not turn:
        return None
    return {"question": turn.question_text, "answer": turn.response.answer_text, **levels.coach_questions(turn.response.answer_text)}


def complete(db: Session, interview: Interview) -> Report:
    """Score, assess, and save the report for an interview with at least one answer. Caller commits."""
    from app.services import progress

    progress.step("Scoring your answers")
    scores = _score_all(interview)
    progress.step("Assessing the six criteria and your topics")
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
    for question in sorted(interview.questions, key=lambda q: (q.order_index, panel.depth(q, interview.questions))):
        score = by_response.get(question.response.id) if question.response else None
        if not score:
            continue
        average = round(answer_average(score), 1)
        topic_scores.setdefault(question.topic, []).append(average)
        answers.append({
            "question_id": question.id,
            "question": question.question_text,
            "answer": question.response.answer_text,
            "topic": question.topic,
            "difficulty": question.difficulty,
            "source_title": question.source_title,
            "source_url": question.source_url,
            "is_followup": question.is_followup,
            "panelist_title": panel.title_of(question.panelist),
            "average": average,
            "previous": _previous_attempt(db, question),
            "scores": {name: getattr(score, field) for name, (field, _) in RUBRIC.items()},
            # Flat fields kept for reports and clients created before the six-criterion rubric.
            "relevance": score.relevance,
            "comments": score.comments,
            "rewrite": score.rewrite,
            "level_tip": None if question.topic == levels.OPENING_TOPIC else  # an introduction is not judged on these signs
                levels.answer_tip(interview.experience_level, interview.role, question.response.answer_text),
            "method": score.method,
            "low_confidence": score.low_confidence,
            "speech": {
                "words_per_minute": question.response.speech.words_per_minute,
                "pace_feedback": question.response.speech.pace_feedback,
                "clarity_feedback": question.response.speech.clarity_feedback,
                "filler_word_observations": question.response.speech.filler_word_observations,
                "pause_observations": question.response.speech.pause_observations,
                "voice_feedback": question.response.speech.voice_feedback,
            } if question.response.speech else None,
            "presence": presence.notes({f: getattr(question.response.presence, f) for f in presence.FIELDS})
                        if question.response.presence else None,
        })
    completed_at = datetime.now(timezone.utc)
    check = levels.level_check(interview.experience_level, interview.role,
                               [q.response.answer_text for q in interview.questions
                                if q.response and q.response.id in by_response and not levels.is_ask_turn(q)])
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
        "recommendations": _recommendations(interview, details, topic_scores, check),
        "scoring_method": method_summary(scores),
        "rubric": [{"criterion": name, "description": desc} for name, (_, desc) in RUBRIC.items()],
        "disclaimer": DISCLAIMER,
        # Camera coaching ("Delivery & presence"): kept apart from the score above, which reads only the answers.
        "presence": presence.summary([q.response.presence for q in interview.questions if q.response]),
        "experience_level": interview.experience_level or None,
        "level_check": check,
        "candidate_questions": _candidate_questions(interview),
        "adaptive": adaptive.describe(adaptive.summary(interview)) or None,
    }
    # The model-written summary is added in the background (add_summary_later): ~15-60 s on a CPU.
    content["summary"] = {"status": "pending"} if llm_available("summary") else None
    report = Report(assessment_id=assessment.id, report_content=json.dumps(content))
    db.add(report)
    db.flush()
    progress.step("Writing the PDF report")
    try:
        report.pdf_path = write_report_pdf(report.id, content)
    except Exception:  # the PDF can be regenerated on download; never lose the report over it
        report.pdf_path = ""
    interview.status = "completed"
    interview.completed_at = completed_at
    db.add(Notification(user_id=interview.user_id, message=f"Report ready: {interview.role.role_name}.", link=f"/reports/{report.id}"))
    return report


def add_summary_later(report_id: str) -> None:
    """Queue the narrative summary for a saved report (call after the report is committed)."""
    _prescore_pool.submit(_add_summary, report_id)


def _add_summary(report_id: str) -> None:
    db = SessionLocal()
    try:
        report = db.get(Report, report_id)
        if not report:
            return
        content = json.loads(report.report_content)
        summary = _summary(content)
        db.refresh(report)  # the report may have changed while the model was writing
        content = json.loads(report.report_content)
        content["summary"] = summary  # None if the model failed: the report simply has no summary
        report.report_content = json.dumps(content)
        if summary:
            try:
                report.pdf_path = write_report_pdf(report.id, content)
            except Exception:
                report.pdf_path = ""  # regenerated on download
        db.commit()
    except Exception:
        logger.exception("Report summary failed for %s", report_id)
        db.rollback()
        _drop_pending_summary(db, report_id)
    finally:
        db.close()


SUMMARY_STALE_MINUTES = 15  # a summary still "pending" after this was lost (server stopped, model failed)


def summary_pending(content: dict) -> bool:
    return isinstance(content.get("summary"), dict) and content["summary"].get("status") == "pending"


def _drop_pending_summary(db: Session, report_id: str) -> None:
    """After a failed attempt: the report has no summary rather than one that is "being prepared" for ever."""
    try:
        report = db.get(Report, report_id)
        if not report:
            return
        content = json.loads(report.report_content or "{}")
        if summary_pending(content):
            content["summary"] = None
            report.report_content = json.dumps(content)
            db.commit()
    except Exception:
        logger.exception("Could not clear the pending summary of %s", report_id)
        db.rollback()


def resume_pending_summaries() -> None:
    """At startup: summaries that were queued when the server stopped are written again, or dropped when no
    language model is running."""
    db = SessionLocal()
    queue = []
    try:
        for report in db.query(Report).filter(Report.report_content.contains('"pending"')).all():
            content = json.loads(report.report_content or "{}")
            if not summary_pending(content):
                continue
            if llm_available("summary"):
                queue.append(report.id)
            else:
                content["summary"] = None
                report.report_content = json.dumps(content)
        db.commit()
    finally:
        db.close()
    for report_id in queue:
        add_summary_later(report_id)
