import math
import re

from app.models import AnswerScore, Assessment, AssessmentDetail, Interview, InterviewResponse, Question
from app.services.llm import complete_json


CRITERIA = ("Relevance", "Accuracy", "Completeness", "Communication")


def _tokens(text: str) -> set[str]:
    stop = {"the", "and", "for", "with", "that", "this", "from", "your", "you", "are", "was", "were", "have", "what", "how", "when"}
    return {w for w in re.findall(r"[a-zA-Z]{3,}", text.lower()) if w not in stop}


def score_answer(question: Question, response: InterviewResponse, category: str) -> AnswerScore:
    answer = response.answer_text.strip()
    q_tokens = _tokens(question.question_text + " " + (question.reference_points or ""))
    a_tokens = _tokens(answer)
    overlap = len(q_tokens & a_tokens) / max(1, min(8, len(q_tokens)))
    relevance = max(20, min(95, round(40 + overlap * 55)))
    points = _tokens(question.reference_points or "")
    if points:
        accuracy = max(25, min(95, round(35 + (len(points & a_tokens) / len(points)) * 60)))
    else:
        accuracy = max(30, min(85, 40 + min(40, len(a_tokens))))
    words = len(answer.split())
    if words < 20:
        completeness = 35
    elif words < 50:
        completeness = 58
    elif words < 120:
        completeness = 78
    else:
        completeness = 88
    fillers = len(re.findall(r"\b(um|uh|like|basically|actually)\b", answer.lower()))
    communication = max(30, min(92, 80 - fillers * 6 + (8 if words > 30 else 0)))
    low_conf = response.transcript_confidence < 0.6
    if low_conf:
        relevance = max(relevance - 5, 20)
    comment = "The answer addresses the question." if relevance >= 60 else "The answer stays general and only partly addresses the question."
    if completeness < 60:
        comment += " Add a specific example and a result."
    if accuracy < 60 and question.reference_points:
        comment += " Cover the key points more directly."
    rewrite = "Open with a one-sentence answer, then one example, then the result."
    llm = complete_json(
        "Score a practice interview answer from 0 to 100 on relevance, accuracy, completeness, and communication. "
        "Return JSON {relevance, accuracy, completeness, communication, comments, rewrite}. "
        "Be supportive. This is not a hiring decision.",
        f"Category: {category}\nQuestion: {question.question_text}\nKey points: {question.reference_points}\nAnswer: {answer[:2500]}",
    )
    if llm:
        try:
            model_scores = {
                "relevance": float(llm.get("relevance", relevance)),
                "accuracy": float(llm.get("accuracy", accuracy)),
                "completeness": float(llm.get("completeness", completeness)),
                "communication": float(llm.get("communication", communication)),
            }
            if any(not math.isfinite(value) or not 0 <= value <= 100 for value in model_scores.values()):
                raise ValueError("LLM scores must be finite values from 0 to 100")
            relevance = model_scores["relevance"]
            accuracy = model_scores["accuracy"]
            completeness = model_scores["completeness"]
            communication = model_scores["communication"]
            comment = str(llm.get("comments") or comment)[:800]
            rewrite = str(llm.get("rewrite") or rewrite)[:800]
        except (AttributeError, OverflowError, TypeError, ValueError):
            pass
    return AnswerScore(
        response_id=response.id,
        relevance=round(relevance, 1),
        accuracy=round(accuracy, 1),
        completeness=round(completeness, 1),
        communication=round(communication, 1),
        comments=comment,
        rewrite=rewrite,
        low_confidence=low_conf,
    )


def delivery_levels(samples: list) -> dict:
    if not samples:
        return {"confidence": None, "nervousness": None, "engagement": None, "output_confidence": 0, "note": "Camera samples were not submitted, so visual indicators are unavailable."}
    n = len(samples)
    face_ratio = sum(1 for s in samples if s.face_detected) / n
    center_ratio = sum(1 for s in samples if s.face_centered) / n
    avg_motion = sum(s.motion for s in samples) / n
    avg_bright = sum(s.brightness for s in samples) / n
    lighting_poor = avg_bright < 40
    engagement = round(min(95, 40 + face_ratio * 50), 1)
    confidence = round(min(95, 35 + center_ratio * 45 + (10 if 8 < avg_motion < 35 else 0)), 1)
    nervousness = round(min(95, 25 + max(0, avg_motion - 28) * 1.4 + (15 if face_ratio < 0.4 else 0)), 1)
    output_confidence = 0.75
    note = "These levels describe observable cues from the camera preview. They are practice aids, not a reading of emotion, personality, or character."
    if lighting_poor or face_ratio < 0.5:
        output_confidence = 0.4
        note += " Lighting or face visibility was limited, so confidence in these indicators is lower."
    return {
        "confidence": confidence,
        "nervousness": nervousness,
        "engagement": engagement,
        "output_confidence": output_confidence,
        "note": note,
    }


def build_assessment(interview: Interview, scores: list[AnswerScore], samples: list) -> tuple[Assessment, list[AssessmentDetail], dict]:
    if not scores:
        raise ValueError("Missing interview responses")
    rel = sum(s.relevance for s in scores) / len(scores)
    acc = sum(s.accuracy for s in scores) / len(scores)
    comp = sum(s.completeness for s in scores) / len(scores)
    comm = sum(s.communication for s in scores) / len(scores)
    overall = round((rel + acc + comp + comm) / 4, 1)
    delivery = delivery_levels(samples)
    details_spec = [
        ("Relevance", rel, "How directly the answers addressed the questions."),
        ("Accuracy", acc, "How well the answers covered the expected points."),
        ("Completeness", comp, "Whether answers included enough explanation or an example."),
        ("Communication", comm, "Clarity of wording, length, and filler words in the text."),
    ]
    strengths = [name for name, val, _ in details_spec if val >= 70]
    weak = [name for name, val, _ in details_spec if val < 70]
    feedback_bits = []
    if strengths:
        feedback_bits.append("Stronger areas: " + ", ".join(strengths) + ".")
    if weak:
        feedback_bits.append("Spend the next session on " + ", ".join(weak).lower() + ".")
    else:
        feedback_bits.append("Answers were consistently solid. Keep adding measurable results.")
    if interview.interview_type == "Government":
        feedback_bits.append("For government interviews, name the institution, the rule, and a Pakistan-specific example.")
    else:
        feedback_bits.append("A clear structure is situation, action, and result.")
    if delivery["confidence"] is not None and delivery["nervousness"] and delivery["nervousness"] >= 60:
        feedback_bits.append("Visual cues suggested more movement or less consistent framing. Pause, keep your face in frame, and look toward the camera.")
    assessment = Assessment(
        interview_id=interview.id,
        overall_score=overall,
        feedback=" ".join(feedback_bits),
        confidence_level=delivery["confidence"],
        nervousness_level=delivery["nervousness"],
        engagement_level=delivery["engagement"],
        delivery_confidence=delivery["output_confidence"],
    )
    details = [
        AssessmentDetail(criterion=name, score=round(val, 1), comments=comment)
        for name, val, comment in details_spec
    ]
    return assessment, details, delivery
