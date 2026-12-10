"""Trained models and the predictions the app uses.

Artifacts are produced by ``ml/train_models.py`` and stored in ``app/ml/artifacts``:

- ``answer_scorer.joblib``: 5-class answer classifier (SciEntsBank labels).
- ``follow_up.joblib``: binary "answer needs a follow-up" classifier with a tuned threshold.
- ``cv_classifier.joblib``: CV job-category classifier (ResumeAtlas, 43 categories).
- ``metrics.json``: held-out evaluation results for each model.

The artifacts are created by this project's training script and loaded with joblib.
Never replace them with files from an untrusted source: joblib files can execute code
when loaded.
"""
import json
import logging
import re
import threading
from functools import lru_cache
from pathlib import Path

import numpy as np

from app.config import settings
from app.ml import embedder
from app.ml.features import pair_matrix, prepare_cv_text
from app.services.retrieval import tokens

ARTIFACTS = Path(__file__).resolve().parent / "artifacts"
log = logging.getLogger("interviewai.ml")
_lock = threading.Lock()

# Score each label stands for when turning class probabilities into a 0-100 estimate.
LABEL_VALUE = {"correct": 95, "partially_correct_incomplete": 60, "contradictory": 20, "irrelevant": 15, "non_domain": 5}


def _artifact(name: str):
    return _load_artifact(name) if settings.ml_enabled else None


@lru_cache(maxsize=None)
def _load_artifact(name: str):
    path = ARTIFACTS / f"{name}.joblib"
    if not path.exists():
        return None
    try:
        import joblib

        bundle = joblib.load(path)
    except Exception as exc:
        log.warning("Could not load model %s (%s)", name, type(exc).__name__)
        return None
    if bundle.get("embedding_model") not in (None, embedder.MODEL_NAME):
        log.warning("Model %s was trained with a different embedding model; ignoring it", name)
        return None
    return bundle


def metrics() -> dict:
    path = ARTIFACTS / "metrics.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def status() -> dict:
    return {
        "embedding_model": embedder.MODEL_NAME if embedder.available() else None,
        "answer_scorer": _artifact("answer_scorer") is not None,
        "follow_up": _artifact("follow_up") is not None,
        "cv_classifier": _artifact("cv_classifier") is not None,
    }


def _pair_features(question: str, reference: str, answer: str) -> np.ndarray | None:
    vectors = embedder.embed([question, reference, answer])
    if vectors is None:
        return None
    eq, er, ea = vectors[0:1], vectors[1:2], vectors[2:3]
    return pair_matrix([question], [reference], [answer], eq, er, ea)


def answer_label_probabilities(question: str, reference: str, answer: str) -> dict[str, float] | None:
    """Probability of each SciEntsBank label for this answer, or None if the model is unavailable."""
    bundle = _artifact("answer_scorer")
    if bundle is None or not reference.strip() or not answer.strip():
        return None
    features = _pair_features(question, reference, answer)
    if features is None:
        return None
    with _lock:  # scikit-learn estimators are not documented as thread-safe for predict
        probs = bundle["model"].predict_proba(features)[0]
    return {label: float(p) for label, p in zip(bundle["labels"], probs)}


def needs_follow_up(question: str, reference: str, answer: str) -> bool | None:
    bundle = _artifact("follow_up")
    if bundle is None or not reference.strip() or not answer.strip():
        return None
    features = _pair_features(question, reference, answer)
    if features is None:
        return None
    with _lock:
        p_incomplete = float(bundle["model"].predict_proba(features)[0][1])
    return p_incomplete >= bundle["threshold"]


# "A strong answer would cover practices such as ...": the lead-in models often put before their key points.
_POINTS_LEAD = re.compile(
    r"^\s*(?:an?|the)\s+(?:strong|good|complete|ideal|excellent)\s+(?:answer|response)\s+(?:should|would|will|must|could)\s+"
    r"(?:\w+\s+)?(?:(?:practices|techniques|steps|points|topics|ideas|methods|concepts)\s+)?(?:(?:such\s+as|like|including)\s+)?",
    re.I,
)


def _top_level_commas(text: str) -> list[str]:
    """Split on commas outside brackets, so "(e.g., random, systematic)" stays in one piece."""
    parts, current, depth = [], [], 0
    for ch in text:
        if ch in "([":
            depth += 1
        elif ch in ")]":
            depth = max(0, depth - 1)
        if ch == "," and depth == 0:
            parts.append("".join(current))
            current = []
        else:
            current.append(ch)
    parts.append("".join(current))
    return parts


def key_points(reference: str) -> list[str]:
    """Key points as a list. The question bank stores "a; b; c"; model-written points are often one sentence
    ("A strong answer would cover a, b, and c"), so that lead-in is dropped and the sentence split at its commas."""
    text = (reference or "").strip()
    if not re.search(r"[;\n]", text):
        text = ";".join(";".join(_top_level_commas(_POINTS_LEAD.sub("", s))) for s in re.split(r"(?<=\.)\s+", text))
    parts = [re.sub(r"^(?:and|or)\s+", "", p.strip(" .-•\t"), flags=re.I) for p in re.split(r"[;\n]|\.\s|,\s(?=[A-Z])", text)]
    return [p for p in parts if p]


def split_points(reference: str) -> list[str]:
    return [p for p in key_points(reference) if len(p.split()) >= 2][:12]


def _stems(text: str) -> set[str]:
    return {word[:5] for word in tokens(text)}


def missing_points(reference: str, answer: str, threshold: float = 0.35) -> list[str]:
    """Reference key points the answer does not cover: no sentence is close in meaning
    (threshold calibrated on examples) and fewer than half of the point's key words appear."""
    points = split_points(reference)
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n", answer) if len(s.split()) >= 3] or [answer]
    if not points or not answer.strip():
        return []
    vectors = embedder.embed(points + sentences)
    if vectors is None:
        return []
    sims = vectors[: len(points)] @ vectors[len(points):].T
    answer_stems = _stems(answer)
    return [
        point for point, best in zip(points, sims.max(axis=1))
        if best < threshold and len(_stems(point) & answer_stems) < 0.5 * max(1, len(_stems(point)))
    ]


def classify_cv(text: str, top: int = 3) -> list[dict] | None:
    """Most likely job categories for a CV, with probabilities."""
    bundle = _artifact("cv_classifier")
    if bundle is None or len((text or "").split()) < 30:
        return None
    with _lock:
        probs = bundle["model"].predict_proba([prepare_cv_text(text)])[0]
    order = np.argsort(probs)[::-1][:top]
    return [{"category": bundle["labels"][i], "probability": round(float(probs[i]), 3)} for i in order]


def semantic_matches(requirements: list[str], sentences: list[str], threshold: float = 0.5) -> dict[str, tuple[str, float]]:
    """For each requirement, the most similar CV sentence if it is similar enough (sentence is quoted verbatim)."""
    if not requirements or not sentences:
        return {}
    vectors = embedder.embed(requirements + sentences)
    if vectors is None:
        return {}
    sims = vectors[: len(requirements)] @ vectors[len(requirements):].T
    out = {}
    for i, requirement in enumerate(requirements):
        j = int(sims[i].argmax())
        if sims[i, j] >= threshold:
            out[requirement] = (sentences[j], float(sims[i, j]))
    return out


def similarity(queries: list[str], documents: list[str]) -> np.ndarray | None:
    """Cosine similarity matrix (queries x documents)."""
    if not queries or not documents:
        return None
    vectors = embedder.embed(queries + documents)
    if vectors is None:
        return None
    return vectors[: len(queries)] @ vectors[len(queries):].T


# Off-topic check by meaning. The answer is compared with the asked question and with the local question bank: an
# answer that sits no closer to the asked question than to the typical bank question does not address it, however
# fluent it is (a scalability answer given to a code-quality question, a generic "I am hardworking" reply).
# Thresholds were set on 37 bank questions with answers written by a local model (strong, vague and mistaken answers
# to each question, against answers written for other questions and generic replies), with a gap below the lowest
# genuine answer: none of 111 genuine answers was flagged; about 70% of answers to another question of the same
# role, about 93% of answers from other roles and all generic replies were. Story questions (HR, behavioural,
# situational) get a lower line, because a genuine story sits further from the wording of its question.
STORY_CATEGORIES = {"HR / General", "Behavioral", "Situational judgment"}
OFF_TOPIC_MAX_SIMILARITY = 0.30           # at or above this, an answer is never called off-topic
OFF_TOPIC_MAX_Z = {"story": 1.0, "other": 1.3}
NEAR_DUPLICATE = 0.7                      # bank questions this close to the asked one are left out of the pool


def answer_off_topic(question: str, answer: str, category: str = "", pool: list[str] | None = None) -> bool:
    """True when the answer clearly does not address the question. False when unsure or the model is unavailable."""
    if not question.strip() or not answer.strip():
        return False
    if pool is None:
        from app.data.question_bank import BANK

        pool = [item["question"] for item in BANK]
    vectors = embedder.embed([question, answer] + pool)
    if vectors is None or len(pool) < 10:
        return False
    asked, given, bank = vectors[0], vectors[1], vectors[2:]
    similarity_asked = float(given @ asked)
    if similarity_asked >= OFF_TOPIC_MAX_SIMILARITY:
        return False
    others = (bank @ given)[(bank @ asked) < NEAR_DUPLICATE]
    if len(others) < 10:
        return False
    z = (similarity_asked - float(others.mean())) / (float(others.std()) + 1e-6)
    return z < OFF_TOPIC_MAX_Z["story" if category in STORY_CATEGORIES else "other"]
