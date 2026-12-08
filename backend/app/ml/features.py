"""Features for comparing a candidate answer with a question and its reference answer.

Used by ``ml/train_models.py`` (on SciEntsBank) and by the app at inference time, so both
compute identical features. A feature vector has 10 interpretable features followed by
the element-wise product and absolute difference of the reference and answer embeddings
(the standard sentence-pair representation from InferSent/Sentence-BERT).
"""
import math
import re

import numpy as np

from app.services.retrieval import tokens

NEGATION = re.compile(r"\b(no|not|never|none|cannot|can't|doesn't|don't|isn't|won't|wasn't|aren't)\b")
HANDCRAFTED = (
    "cos_reference_answer", "cos_question_answer", "cos_question_reference",
    "reference_recall", "reference_precision", "question_overlap", "new_term_share",
    "log_answer_words", "length_ratio", "negation_mismatch",
)


def handcrafted(question: str, reference: str, answer: str, eq: np.ndarray, er: np.ndarray, ea: np.ndarray) -> list[float]:
    q, r, a = set(tokens(question)), set(tokens(reference)), set(tokens(answer))
    answer_words = len(answer.split())
    reference_words = max(1, len(reference.split()))
    return [
        float(er @ ea),
        float(eq @ ea),
        float(eq @ er),
        len(r & a) / len(r) if r else 0.0,
        len(r & a) / len(a) if a else 0.0,
        len(q & a) / len(q) if q else 0.0,
        len(a - r - q) / len(a) if a else 0.0,
        math.log1p(answer_words),
        min(4.0, answer_words / reference_words),
        float(bool(NEGATION.search(answer.lower())) != bool(NEGATION.search(reference.lower()))),
    ]


def pair_matrix(questions: list[str], references: list[str], answers: list[str],
                eq: np.ndarray, er: np.ndarray, ea: np.ndarray) -> np.ndarray:
    """One row per (question, reference, answer) triple; embeddings must be L2-normalised."""
    hand = np.array([handcrafted(q, r, a, eq[i], er[i], ea[i]) for i, (q, r, a) in enumerate(zip(questions, references, answers))],
                    dtype=np.float32)
    return np.hstack([hand, er * ea, np.abs(er - ea)])


def prepare_cv_text(text: str) -> str:
    """Match ResumeAtlas preprocessing: lowercase, punctuation removed, single spaces."""
    return " ".join(re.sub(r"[^\w\s]", "", (text or "").lower()).split())


def handcrafted_only(X: np.ndarray) -> np.ndarray:
    """Column selector used inside saved pipelines (must stay importable under this name)."""
    return X[:, : len(HANDCRAFTED)]
