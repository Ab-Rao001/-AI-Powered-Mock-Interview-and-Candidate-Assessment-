"""Train InterviewAI's models and write them to app/ml/artifacts.

Run from the backend folder after downloading the datasets (see ml/README.md):

    python ml/train_models.py            # everything
    python ml/train_models.py answers    # answer scorer + follow-up model only
    python ml/train_models.py cv         # CV classifier only

Datasets:
- SciEntsBank (SemEval-2013 Task 7), CC-BY-4.0: 4,969 training answers to science
  questions, each labelled correct / partially correct / contradictory / irrelevant / non-domain.
- ResumeAtlas (Heakl et al., 2024), MIT: 13,389 CVs labelled with 43 job categories.

Model selection uses cross-validation grouped by question, so the reported numbers
reflect questions the model has never seen, which is the situation in a mock interview.
"""
import csv
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

import joblib  # noqa: E402
import numpy as np  # noqa: E402
from sklearn.ensemble import HistGradientBoostingClassifier  # noqa: E402
from sklearn.feature_extraction.text import TfidfVectorizer  # noqa: E402
from sklearn.linear_model import LogisticRegression  # noqa: E402
from sklearn.metrics import accuracy_score, classification_report, f1_score  # noqa: E402
from sklearn.model_selection import GroupKFold, train_test_split  # noqa: E402
from sklearn.pipeline import make_pipeline  # noqa: E402
from sklearn.preprocessing import FunctionTransformer, StandardScaler  # noqa: E402

from app.ml import embedder  # noqa: E402
from app.ml.features import HANDCRAFTED, handcrafted_only, pair_matrix, prepare_cv_text  # noqa: E402

DATA = BACKEND / "ml" / "data"
ARTIFACTS = BACKEND / "app" / "ml" / "artifacts"
LABELS = ["correct", "contradictory", "partially_correct_incomplete", "irrelevant", "non_domain"]
SEED = 42


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


# ---------------------------------------------------------------- answers
def load_scientsbank(split: str) -> dict:
    """Rows saved as JSON lines from the Hugging Face dataset viewer API (see ml/README.md)."""
    with open(DATA / "scientsbank" / f"{split}.jsonl", encoding="utf-8") as handle:
        rows = [json.loads(line) for line in handle if line.strip()]
    return {
        "question": [r["question"] for r in rows],
        "reference": [r["reference_answer"] for r in rows],
        "answer": [r["student_answer"] for r in rows],
        "label": [LABELS[r["label"]] if isinstance(r["label"], int) else str(r["label"]) for r in rows],
    }


def featurise(rows: dict) -> np.ndarray:
    unique = list(dict.fromkeys(rows["question"] + rows["reference"] + rows["answer"]))
    vectors = embedder.embed_uncached(unique)
    if vectors is None:
        sys.exit("The embedding model could not be loaded (is fastembed installed and the model downloadable?)")
    index = {text: i for i, text in enumerate(unique)}
    pick = lambda texts: vectors[[index[t] for t in texts]]  # noqa: E731
    return pair_matrix(rows["question"], rows["reference"], rows["answer"],
                       pick(rows["question"]), pick(rows["reference"]), pick(rows["answer"]))


def candidates(class_weight):
    """Logistic regression on all features, and gradient boosting on the 10 interpretable features."""
    out = {
        f"logreg_all_C{c}": lambda c=c: make_pipeline(StandardScaler(), LogisticRegression(C=c, max_iter=3000, class_weight=class_weight))
        for c in (0.001, 0.003, 0.01)
    }
    for depth in (3, 4):
        out[f"gboost_handcrafted_d{depth}"] = lambda depth=depth: make_pipeline(
            FunctionTransformer(handcrafted_only),
            HistGradientBoostingClassifier(max_depth=depth, learning_rate=0.05, max_iter=300, class_weight=class_weight, random_state=SEED),
        )
    return out


def grouped_cv(make, X, y, groups, folds=5):
    """Out-of-fold probabilities with folds split by question."""
    oof = None
    for train, test in GroupKFold(n_splits=folds).split(X, y, groups):
        model = make().fit(X[train], y[train])
        probs = model.predict_proba(X[test])
        if oof is None:
            oof = np.zeros((len(y), probs.shape[1]))
        oof[test] = probs
    return oof


def majority_baseline(y_train, y_test) -> dict:
    values, counts = np.unique(y_train, return_counts=True)
    pred = np.full(len(y_test), values[counts.argmax()])
    return {"accuracy": round(accuracy_score(y_test, pred), 4), "macro_f1": round(f1_score(y_test, pred, average="macro"), 4)}


def evaluate(model, X, y, labels) -> dict:
    """Macro-F1 averages over the classes present in this test set (absent classes would count as 0)."""
    pred = model.predict(X)
    labels = [label for label in labels if label in set(y)]
    return {
        "n": int(len(y)),
        "accuracy": round(accuracy_score(y, pred), 4),
        "macro_f1": round(f1_score(y, pred, average="macro", labels=labels), 4),
        "weighted_f1": round(f1_score(y, pred, average="weighted", labels=labels), 4),
        "per_class": {k: {m: round(v, 4) for m, v in d.items() if m != "support"} | {"support": int(d["support"])}
                      for k, d in classification_report(y, pred, labels=labels, output_dict=True, zero_division=0).items() if k in labels},
    }


def train_answers(metrics: dict) -> None:
    log("Loading SciEntsBank")
    train = load_scientsbank("train")
    tests = {name: load_scientsbank(name) for name in ("test-ua", "test-uq", "test-ud")}
    log(f"Embedding {len(train['answer'])} training answers")
    X = featurise(train)
    y = np.array(train["label"])
    groups = np.array(train["question"])
    X_tests = {name: featurise(rows) for name, rows in tests.items()}
    y_tests = {name: np.array(rows["label"]) for name, rows in tests.items()}

    # --- 5-way answer scorer
    selection = {}
    for name, make in candidates("balanced").items():
        oof = grouped_cv(make, X, y, groups)
        classes = np.array(sorted(set(y)))
        selection[name] = round(f1_score(y, classes[oof.argmax(1)], average="macro"), 4)
        log(f"answer scorer {name}: grouped-CV macro-F1 {selection[name]}")
    best = max(selection, key=selection.get)
    scorer = candidates("balanced")[best]().fit(X, y)
    labels = list(scorer.classes_)
    metrics["answer_scorer"] = {
        "task": "5-way answer classification (SciEntsBank labels)",
        "features": list(HANDCRAFTED) + ["reference*answer embedding (384)", "|reference-answer| embedding (384)"],
        "model_selection": {"grouped_cv_macro_f1": selection, "chosen": best},
        "test": {name: evaluate(scorer, X_tests[name], y_tests[name], labels) | {"majority_baseline": majority_baseline(y, y_tests[name])}
                 for name in X_tests},
    }
    joblib.dump({"model": scorer, "labels": labels, "embedding_model": embedder.MODEL_NAME, "trained_at": now()},
                ARTIFACTS / "answer_scorer.joblib", compress=3)
    log(f"answer scorer saved ({best}); unseen-questions macro-F1 {metrics['answer_scorer']['test']['test-uq']['macro_f1']}")

    # --- binary follow-up model: an answer that is not fully correct needs a follow-up
    yb = (y != "correct").astype(int)
    selection, oofs = {}, {}
    for name, make in candidates("balanced").items():
        oofs[name] = grouped_cv(make, X, yb, groups)[:, 1]
        selection[name] = round(f1_score(yb, oofs[name] >= 0.5, average="macro"), 4)
    best = max(selection, key=selection.get)
    thresholds = np.linspace(0.2, 0.8, 25)
    scores = [f1_score(yb, oofs[best] >= t, average="macro") for t in thresholds]
    threshold = float(round(thresholds[int(np.argmax(scores))], 3))
    follow = candidates("balanced")[best]().fit(X, yb)

    def binary_eval(Xt, yt):
        pred = (follow.predict_proba(Xt)[:, 1] >= threshold).astype(int)
        return {
            "n": int(len(yt)),
            "accuracy": round(accuracy_score(yt, pred), 4),
            "macro_f1": round(f1_score(yt, pred, average="macro"), 4),
            "follow_up_precision": round(float(((pred == 1) & (yt == 1)).sum() / max(1, (pred == 1).sum())), 4),
            "follow_up_recall": round(float(((pred == 1) & (yt == 1)).sum() / max(1, (yt == 1).sum())), 4),
        }

    metrics["follow_up"] = {
        "task": "binary: does the answer need a follow-up (label is not 'correct')",
        "model_selection": {"grouped_cv_macro_f1": selection, "chosen": best, "threshold": threshold},
        "test": {name: binary_eval(X_tests[name], (y_tests[name] != "correct").astype(int)) for name in X_tests},
    }
    joblib.dump({"model": follow, "threshold": threshold, "embedding_model": embedder.MODEL_NAME, "trained_at": now()},
                ARTIFACTS / "follow_up.joblib", compress=3)
    log(f"follow-up model saved ({best}, threshold {threshold}); unseen-questions macro-F1 {metrics['follow_up']['test']['test-uq']['macro_f1']}")


# ---------------------------------------------------------------- CVs
def train_cv(metrics: dict) -> None:
    csv.field_size_limit(10**9)
    log("Loading ResumeAtlas")
    with open(DATA / "resume_atlas" / "train.csv", encoding="utf-8") as handle:
        rows = [(r["Category"].strip(), prepare_cv_text(r["Text"])) for r in csv.DictReader(handle)]
    before = len(rows)
    seen, unique = set(), []
    for category, text in rows:  # exact duplicates would leak between train and test
        if text and text not in seen:
            seen.add(text)
            unique.append((category, text))
    labels_all = [c for c, _ in unique]
    texts = [t for _, t in unique]
    log(f"{before} CVs, {len(unique)} after removing duplicates, {len(set(labels_all))} categories")
    X_train, X_test, y_train, y_test = train_test_split(texts, labels_all, test_size=0.2, stratify=labels_all, random_state=SEED)

    def tfidf_model(c):
        return make_pipeline(
            TfidfVectorizer(ngram_range=(1, 2), min_df=2, max_df=0.9, sublinear_tf=True, max_features=50_000, dtype=np.float32),
            LogisticRegression(C=c, max_iter=3000),
        )

    X_fit, X_val, y_fit, y_val = train_test_split(X_train, y_train, test_size=0.15, stratify=y_train, random_state=SEED)
    selection = {}
    for c in (5.0, 20.0, 50.0):
        selection[f"tfidf_logreg_C{c:g}"] = round(f1_score(y_val, tfidf_model(c).fit(X_fit, y_fit).predict(X_val), average="macro"), 4)
        log(f"cv classifier tfidf C={c:g}: validation macro-F1 {selection[f'tfidf_logreg_C{c:g}']}")
    best = max(selection, key=selection.get)
    model = tfidf_model(float(best.rsplit("C", 1)[1])).fit(X_train, y_train)
    labels = list(model.classes_)
    result = evaluate(model, X_test, np.array(y_test), labels)
    probs = model.predict_proba(X_test)
    top3 = np.mean([y in [labels[i] for i in np.argsort(p)[::-1][:3]] for y, p in zip(y_test, probs)])
    metrics["cv_classifier"] = {
        "task": f"CV job-category classification ({len(labels)} categories, ResumeAtlas)",
        "data": {"rows": before, "after_dedup": len(unique), "train": len(X_train), "test": len(X_test)},
        "model_selection": {"validation_macro_f1": selection, "chosen": best},
        "test": result | {"top3_accuracy": round(float(top3), 4), "majority_baseline": majority_baseline(np.array(y_train), np.array(y_test))},
    }
    vectorizer = model.steps[0][1]
    if hasattr(vectorizer, "stop_words_"):
        del vectorizer.stop_words_  # only kept for introspection; large, not needed to predict
    classifier = model.steps[-1][1]
    classifier.coef_ = classifier.coef_.astype(np.float32)  # halves the file size; predictions unchanged to ~1e-6
    joblib.dump({"model": model, "labels": labels, "embedding_model": None, "trained_at": now()},
                ARTIFACTS / "cv_classifier.joblib", compress=3)
    log(f"cv classifier saved ({best}); test accuracy {result['accuracy']}, top-3 {top3:.3f}")


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def main() -> None:
    which = set(sys.argv[1:]) or {"answers", "cv"}
    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    path = ARTIFACTS / "metrics.json"
    metrics = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    if "answers" in which:
        train_answers(metrics)
    if "cv" in which:
        train_cv(metrics)
    metrics["embedding_model"] = embedder.MODEL_NAME
    path.write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    log(f"metrics written to {path}")


if __name__ == "__main__":
    main()
