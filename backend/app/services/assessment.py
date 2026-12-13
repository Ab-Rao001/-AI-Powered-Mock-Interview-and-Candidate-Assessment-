"""Answer scoring against a fixed six-criterion rubric.

Scoring order, recorded per answer in ``AnswerScore.method``:

1. ``model``: the trained answer model (app/ml) compares the answer with the question's
   key points and predicts how correct and complete it is. It scores relevance, accuracy,
   completeness and subject knowledge; clarity and communication are measured from the
   writing itself (sentence length, structure, filler words). If an LLM is configured it
   only writes the feedback text, the scores stay the model's.
2. ``ai``: an LLM scores all six criteria (validated): when ANSWER_SCORER=llm (the fine-tuned model), or when no
   trained model is available. A language model can be generous with an answer that says nothing, even crediting
   points it never made, so when the answer is very short or the trained model judges it off-topic, the content
   criteria may not exceed the trained model's (or the rules') scores and its feedback text is used instead.
3. ``rules``: neither is available, a transparent rule-based estimate.

The report states which method was used, so estimates are never presented as AI judgements.

Scores describe the submitted answer text only. They are practice guidance, not a measure
of personality, honesty, or employability.
"""
import math
import re

from app.ml import models as ml
from app.models import AnswerScore, Assessment, AssessmentDetail, Interview
from app.config import settings
from app.services.llm import complete_json, llm_available
from app.services.retrieval import tokens

FEEDBACK_SCHEMA = {"type": "object", "properties": {"comments": {"type": "string"}, "rewrite": {"type": "string"}},
                   "required": ["comments", "rewrite"]}
EVALUATION_SCHEMA = {
    "type": "object",
    "properties": {**{f: {"type": "number", "minimum": 0, "maximum": 100} for f in
                      ("relevance", "accuracy", "completeness", "subject_knowledge", "clarity", "communication")},
                   "comments": {"type": "string"}, "rewrite": {"type": "string"}},
    "required": ["relevance", "accuracy", "completeness", "subject_knowledge", "clarity", "communication", "comments", "rewrite"],
}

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


def _clip(value: float) -> float:
    return float(max(5, min(98, round(value))))


def model_scores(probs: dict[str, float], rules: dict[str, float]) -> dict[str, float]:
    """Turn the answer model's label probabilities into rubric scores.

    Content criteria come mainly from the model; writing criteria stay measured from the text.
    """
    p = lambda label: probs.get(label, 0.0)  # noqa: E731
    on_topic = 1 - p("irrelevant") - p("non_domain")
    expected = sum(p(label) * value for label, value in ml.LABEL_VALUE.items())
    covered = p("correct") + 0.45 * p("partially_correct_incomplete")
    return {
        "relevance": _clip(0.75 * (20 + 75 * on_topic) + 0.25 * rules["relevance"]),
        "accuracy": _clip(expected),
        "completeness": _clip(0.7 * (20 + 75 * covered) + 0.3 * rules["completeness"]),
        "subject_knowledge": _clip(0.7 * expected + 0.3 * rules["subject_knowledge"]),
        "clarity": rules["clarity"],
        "communication": rules["communication"],
    }


def _model_comment(probs: dict[str, float], missing: list[str]) -> str:
    top = max(probs, key=probs.get)
    comment = {
        "correct": "The answer covers the expected key points.",
        "partially_correct_incomplete": "The answer is on the right track but incomplete.",
        "contradictory": "Part of the answer conflicts with the expected key points; check the facts.",
        "irrelevant": "The answer does not address what the question asks.",
        "non_domain": "The answer does not engage with the subject of the question.",
    }.get(top, "")
    if missing and top != "correct":
        comment += " Not yet covered: " + "; ".join(missing[:3]) + "."
    return comment.strip()


CONTENT_FIELDS = ("relevance", "accuracy", "completeness", "subject_knowledge")
SHORT_ANSWER_WORDS = 8   # fewer words cannot cover a key point and explain it
OFF_TOPIC = 0.5          # trained model's probability that the answer is irrelevant or outside the subject


OFF_TOPIC_COMMENT = ("The answer does not address what the question asks. Reread the question, answer it directly in "
                     "the first sentence, then support it with one example.")


def _cap_off_topic(scores: dict, rules: dict) -> dict:
    """Content scores no higher than for an answer the trained model is certain is irrelevant (the mapping its
    labels use everywhere else), whatever the scorer gave it. Writing criteria stay as scored."""
    ceiling = model_scores({"irrelevant": 1.0}, rules)
    return {**scores, **{field: min(scores[field], ceiling[field]) for field in CONTENT_FIELDS}}


def _guard_llm(question, answer: str, reference: str, rules: dict, scores: dict) -> tuple[dict, str | None]:
    """Cap an LLM's content scores for answers that do not engage with the question. Returns the scores and, when the
    cap applied, a comment from the trained model or rules to use instead of the LLM's (which may describe content
    the answer does not contain)."""
    probs = ml.answer_label_probabilities(question.question_text, reference, answer) if reference else None
    off_topic = bool(probs) and probs.get("irrelevant", 0) + probs.get("non_domain", 0) >= OFF_TOPIC
    short = len(answer.split()) < SHORT_ANSWER_WORDS
    if not off_topic and not short:
        return scores, None
    ceiling = model_scores(probs, rules) if probs else rules
    fields = [field for field, _ in RUBRIC.values()] if short else CONTENT_FIELDS  # a few words: writing too
    capped = {**scores, **{field: min(scores[field], ceiling[field]) for field in fields}}
    comment = _model_comment(probs, ml.missing_points(reference, answer)) if probs else _rule_comment(capped, bool(reference))
    return capped, comment


def reported_facts(question) -> str:
    """The prompt line with the facts of the report a current-affairs question was written from ("" otherwise).

    Without it the model would judge recent events against its own older knowledge and mark correct answers wrong."""
    excerpt = (getattr(question, "source_excerpt", "") or "").strip()
    if not excerpt:
        return ""
    return f"Facts reported by the source ({getattr(question, 'source_title', '') or 'news report'}): {excerpt[:700]}\n"


def score_answer(question, response, category: str, level: str = "") -> AnswerScore:
    """Score one answer. ``question``/``response`` only need plain attributes, so this is thread-safe. ``level`` is the
    candidate-level line (``levels.feedback_brief``), given only to the feedback writer that follows the trained model:
    an LLM that sets the scores itself is never told the level, because it then scores the same answer differently
    (seen: 87 as a student, 73 as a senior). The score scale is the same for every level."""
    level = f"{level}\n" if level else ""
    answer = response.answer_text.strip()
    reference = question.reference_points or ""
    rules = _rule_scores(question, answer)
    scores = rules
    comment = _rule_comment(scores, bool(reference))
    rewrite = "Open with a one-sentence answer, then one example, then the result."
    method = "rules"
    # Checked once for every scorer: an LLM and the trained model can both rate a fluent answer to another question
    # as relevant (seen: a load-balancer answer to a code-quality question scored 68 for relevance).
    drifted = len(answer.split()) >= SHORT_ANSWER_WORDS and ml.answer_off_topic(
        question.question_text, answer, getattr(question, "category", "") or category)
    if drifted:
        scores = _cap_off_topic(scores, rules)
        comment = OFF_TOPIC_COMMENT
    use_model = settings.answer_scorer != "llm" or not llm_available("evaluation")
    probs = ml.answer_label_probabilities(question.question_text, reference, answer) if reference and use_model else None
    if probs:
        scores = model_scores(probs, rules)
        comment = _model_comment(probs, ml.missing_points(reference, answer))
        method = "model"
        if drifted:
            scores, comment = _cap_off_topic(scores, rules), OFF_TOPIC_COMMENT
    low_conf = response.transcript_confidence < 0.6
    if low_conf:
        scores["relevance"] = max(scores["relevance"] - 5, 5)
    if method == "model":
        llm = complete_json(
            "You write short, supportive feedback on one mock-interview answer. The scores were already set by a trained "
            "model; do not change or restate them. Judge only the answer text, never personality, emotion, or employability. "
            "Return JSON {\"comments\": 2-3 sentences of feedback, \"rewrite\": a short model outline of a stronger answer}.",
            f"Category: {category}\nQuestion: {question.question_text}\nKey points: {reference}\n{reported_facts(question)}"
            f"{level}Answer: {answer[:2500]}\nModel assessment: {comment}", task="feedback", schema=FEEDBACK_SCHEMA,
        )
        if isinstance(llm, dict):
            if not drifted:  # the off-topic verdict is not the feedback writer's to soften
                comment = str(llm.get("comments") or comment)[:800]
            rewrite = str(llm.get("rewrite") or rewrite)[:800]
        return _score_row(response, scores, method, comment, rewrite, low_conf)
    llm = complete_json(
        "You assess one answer from a mock interview for practice feedback. Score it from 0 to 100 on each criterion of "
        f"this rubric:\n{rubric_text()}\n"
        "Judge only the answer text against the question and key points (and the reported facts, when given: they are "
        "current, so do not mark an answer wrong for agreeing with them). Do not infer personality, emotion, honesty, or "
        "employability. Be specific and supportive. "
        "Return JSON {\"relevance\", \"accuracy\", \"completeness\", \"subject_knowledge\", \"clarity\", \"communication\" "
        "(numbers), \"comments\" (2-3 sentences of feedback), \"rewrite\" (a short model outline of a stronger answer)}.",
        f"Category: {category}\nQuestion: {question.question_text}\nKey points: {question.reference_points or '(not provided)'}\n"
        f"{reported_facts(question)}Answer: {answer[:2500]}", task="evaluation", schema=EVALUATION_SCHEMA,
    )
    if isinstance(llm, dict):
        try:
            llm_scores = {field: float(llm[field]) for field, _ in RUBRIC.values()}
            if all(math.isfinite(v) and 0 <= v <= 100 for v in llm_scores.values()):
                scores, guarded = _guard_llm(question, answer, reference, rules, llm_scores)
                if drifted:
                    scores, guarded = _cap_off_topic(scores, rules), OFF_TOPIC_COMMENT
                comment = guarded or str(llm.get("comments") or comment)[:800]
                rewrite = str(llm.get("rewrite") or rewrite)[:800]
                method = "ai"
        except (KeyError, OverflowError, TypeError, ValueError):
            pass
    return _score_row(response, scores, method, comment, rewrite, low_conf)


def quick_score(question, answer: str, category: str) -> float:
    """A fast average score for decisions during the interview (adaptive difficulty): the rules and the trained answer
    model with the off-topic check, never an LLM call. The report still uses ``score_answer``."""
    answer = answer.strip()
    reference = question.reference_points or ""
    rules = _rule_scores(question, answer)
    scores = rules
    probs = ml.answer_label_probabilities(question.question_text, reference, answer) if reference else None
    if probs:
        scores = model_scores(probs, rules)
    if len(answer.split()) >= SHORT_ANSWER_WORDS and ml.answer_off_topic(
            question.question_text, answer, getattr(question, "category", "") or category):
        scores = _cap_off_topic(scores, rules)
    fields = [field for field, _ in RUBRIC.values()]
    return sum(scores[field] for field in fields) / len(fields)


def _score_row(response, scores, method, comment, rewrite, low_conf) -> AnswerScore:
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


METHOD_TEXT = {
    "model": "the trained answer model (content criteria; clarity and communication are measured from the writing)",
    "ai": "the AI language model",
    "rules": "rule-based estimates (keyword coverage, length, and structure)",
}


def method_summary(scores: list[AnswerScore]) -> dict:
    counts = {key: sum(1 for s in scores if (s.method or "rules") == key) for key in METHOD_TEXT}
    used = [key for key, n in counts.items() if n]
    if len(used) == 1:
        label = f"All answers were scored by {METHOD_TEXT[used[0]]}."
        if used[0] == "rules":
            label += " No trained model or AI model was available, so treat the scores as rough guidance."
        if used[0] == "model":
            label += " The model was trained on human-graded short answers and is guidance, not a final judgement."
    elif used:
        label = "; ".join(f"{counts[key]} answer(s) by {METHOD_TEXT[key]}" for key in used) + "."
    else:
        label = "No answers were scored."
    primary = max(counts, key=counts.get) if used else "rules"
    return {**counts, "primary": primary, "label": label}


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
