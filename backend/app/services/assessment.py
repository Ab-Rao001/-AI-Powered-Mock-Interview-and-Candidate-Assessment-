"""Answer scoring against a fixed six-criterion rubric.

With an LLM configured, each answer is scored against the rubric below and the result is
validated (all six scores present, finite, 0-100). Otherwise, or if validation fails, a
transparent rule-based estimate is used. Every score records which method produced it,
and the report states this, so rule-based estimates are never presented as AI judgements.

Scores describe the submitted answer text only. They are practice guidance, not a measure
of personality, honesty, or employability.
"""
import math
import re

from app.models import AnswerScore, Assessment, AssessmentDetail, Interview
from app.services.llm import complete_json
from app.services.retrieval import tokens

# criterion -> (score field, what is assessed)
RUBRIC = {
    "Relevance": ("relevance", "Directly addresses the question that was asked."),
    "Accuracy": ("accuracy", "Statements are correct and consistent with the expected key points."),
    "Completeness": ("completeness", "Covers the key points and supports them with an example or detail."),
    "Subject knowledge": ("subject_knowledge", "Uses correct terminology and shows understanding beyond the surface."),
    "Clarity": ("clarity", "Ideas are logically ordered and easy to follow."),
    "Communication": ("communication", "Concise, professional wording with few filler words."),
}
BANDS = ((85, "Excellent"), (70, "Good"), (50, "Developing"), (0, "Needs work"))
TIPS = {
    "Relevance": "Answer the exact question in your first sentence before adding context.",
    "Accuracy": "Check facts and definitions against your notes; avoid figures you are unsure of.",
    "Completeness": "Cover each key point and add one concrete example with a result.",
    "Subject knowledge": "Use the correct technical or constitutional terms and explain why, not only what.",
    "Clarity": "Structure answers as point, explanation, example, then a one-line conclusion.",
    "Communication": "Use shorter sentences and pause instead of filler words.",
}
FILLERS = re.compile(r"\b(um+|uh+|erm|like|basically|actually|you know)\b")


def band(score: float) -> str:
    return next(label for floor, label in BANDS if score >= floor)


def rubric_text() -> str:
    levels = "; ".join(f"{label} >= {floor}" for floor, label in BANDS)
    return "\n".join(f"- {name}: {desc}" for name, (_, desc) in RUBRIC.items()) + f"\nScore bands: {levels}."


def _rule_scores(question, answer: str) -> dict[str, float]:
    q_tokens = set(tokens(f"{question.question_text} {question.reference_points or ''}"))
    a_tokens = set(tokens(answer))
    points = set(tokens(question.reference_points or ""))
    words = answer.split()
    sentences = [s for s in re.split(r"[.!?]+", answer) if s.strip()]
    avg_sentence = len(words) / max(1, len(sentences))
    fillers = len(FILLERS.findall(answer.lower()))

    relevance = 40 + 55 * len(q_tokens & a_tokens) / max(1, min(8, len(q_tokens)))
    accuracy = 35 + 60 * len(points & a_tokens) / len(points) if points else 40 + min(40, len(a_tokens))
    completeness = 35 if len(words) < 20 else 58 if len(words) < 50 else 78 if len(words) < 120 else 88
    if re.search(r"\b(for example|for instance|e\.g\.|such as)\b", answer.lower()):
        completeness += 5
    knowledge = 35 + 45 * len(points & a_tokens) / len(points) if points else 45
    knowledge += min(12, len({t for t in a_tokens if len(t) >= 8}))  # domain vocabulary proxy
    clarity = 82 if 8 <= avg_sentence <= 25 else 65 if avg_sentence < 35 else 50
    clarity += 6 if re.search(r"\b(first|second|because|therefore|finally|as a result)\b", answer.lower()) else 0
    communication = 80 - fillers * 6 + (8 if len(words) > 30 else 0)
    raw = {"relevance": relevance, "accuracy": accuracy, "completeness": completeness,
           "subject_knowledge": knowledge, "clarity": clarity, "communication": communication}
    return {key: float(max(20, min(95, round(value)))) for key, value in raw.items()}


def _rule_comment(scores: dict[str, float], has_points: bool) -> str:
    comment = "The answer addresses the question." if scores["relevance"] >= 60 else "The answer stays general and only partly addresses the question."
    if scores["completeness"] < 60:
        comment += " Add a specific example and a result."
    if scores["accuracy"] < 60 and has_points:
        comment += " Cover the key points more directly."
    return comment


def score_answer(question, response, category: str) -> AnswerScore:
    """Score one answer. ``question``/``response`` only need plain attributes, so this is thread-safe."""
    answer = response.answer_text.strip()
    scores = _rule_scores(question, answer)
    low_conf = response.transcript_confidence < 0.6
    if low_conf:
        scores["relevance"] = max(scores["relevance"] - 5, 20)
    comment = _rule_comment(scores, bool(question.reference_points))
    rewrite = "Open with a one-sentence answer, then one example, then the result."
    method = "rules"
    llm = complete_json(
        "You assess one answer from a mock interview for practice feedback. Score it from 0 to 100 on each criterion of "
        f"this rubric:\n{rubric_text()}\n"
        "Judge only the answer text against the question and key points. Do not infer personality, emotion, honesty, or "
        "employability. Be specific and supportive. "
        "Return JSON {\"relevance\", \"accuracy\", \"completeness\", \"subject_knowledge\", \"clarity\", \"communication\" "
        "(numbers), \"comments\" (2-3 sentences of feedback), \"rewrite\" (a short model outline of a stronger answer)}.",
        f"Category: {category}\nQuestion: {question.question_text}\nKey points: {question.reference_points or '(not provided)'}\n"
        f"Answer: {answer[:2500]}",
    )
    if isinstance(llm, dict):
        try:
            model_scores = {field: float(llm[field]) for field, _ in RUBRIC.values()}
            if all(math.isfinite(v) and 0 <= v <= 100 for v in model_scores.values()):
                scores = model_scores
                comment = str(llm.get("comments") or comment)[:800]
                rewrite = str(llm.get("rewrite") or rewrite)[:800]
                method = "ai"
        except (KeyError, OverflowError, TypeError, ValueError):
            pass
    return AnswerScore(
        response_id=response.id,
        **{field: round(scores[field], 1) for field, _ in RUBRIC.values()},
        method=method,
        comments=comment,
        rewrite=rewrite,
        low_confidence=low_conf,
    )


def answer_average(score: AnswerScore) -> float:
    fields = [field for field, _ in RUBRIC.values()]
    if not score.subject_knowledge and not score.clarity:
        # Scored before the six-criterion rubric: those two columns were back-filled with 0.
        fields = [f for f in fields if f not in {"subject_knowledge", "clarity"}]
    return sum(getattr(score, field) or 0 for field in fields) / len(fields)


def method_summary(scores: list[AnswerScore]) -> dict:
    ai = sum(1 for s in scores if s.method == "ai")
    rules = len(scores) - ai
    if ai and not rules:
        label = "All answers were scored by the AI model against the rubric."
    elif rules and not ai:
        label = "Scores are rule-based estimates (keyword coverage, length, and structure) because the AI model was not available. Treat them as rough guidance."
    else:
        label = f"{ai} answer(s) were scored by the AI model and {rules} by rule-based estimates because the AI model was unavailable for them."
    return {"ai": ai, "rules": rules, "label": label}


def build_assessment(interview: Interview, scores: list[AnswerScore]) -> tuple[Assessment, list[AssessmentDetail]]:
    if not scores:
        raise ValueError("Missing interview responses")
    averages = {name: sum(getattr(s, field) for s in scores) / len(scores) for name, (field, _) in RUBRIC.items()}
    overall = round(sum(averages.values()) / len(averages), 1)
    strengths = [name for name, value in averages.items() if value >= 70]
    weak = sorted((name for name, value in averages.items() if value < 70), key=averages.get)
    feedback = []
    if strengths:
        feedback.append("Stronger areas: " + ", ".join(strengths) + ".")
    if weak:
        feedback.append("Focus next on " + ", ".join(w.lower() for w in weak[:3]) + ".")
    else:
        feedback.append("Answers were consistently solid. Keep adding measurable results.")
    if interview.interview_type in {"Government", "Pakistan Affairs", "General Knowledge", "Current Affairs", "Situational judgment"}:
        feedback.append("For government interviews, name the institution, the rule or article, and a Pakistan-specific example.")
    else:
        feedback.append("A clear structure is situation, action, and result.")
    assessment = Assessment(interview_id=interview.id, overall_score=overall, feedback=" ".join(feedback))
    details = [
        AssessmentDetail(criterion=name, score=round(averages[name], 1), comments=f"{band(averages[name])}. {desc}")
        for name, (_, desc) in RUBRIC.items()
    ]
    return assessment, details
