"""Build fine-tuning data for the local Qwen3-4B model, using the app's own prompts and validators.

The training prompts are captured from the real service code (``complete_json`` is replaced by a
recorder), so the fine-tuned model sees exactly what the app sends at run time. Targets come from:

* ``evaluation``/``feedback``: SciEntsBank's human labels (scores, via the app's own label-to-rubric
  mapping) plus teacher-written comments that must agree with the human label;
* ``follow_up``: SciEntsBank labels decide whether a follow-up is needed; the teacher words it;
* ``questions``/``government_questions`` and ``cv_analysis``: teacher drafts that are kept only if
  they pass the same checks the app applies (citations, duplicates, verbatim CV evidence that
  actually supports the claim).

The teacher is a larger Qwen3 model run on a free Colab/Kaggle GPU (notebook 1). Everything a
teacher wrote is marked ``"source": "teacher"`` in the output; nothing here is presented as human-labelled.

Usage, from backend/:
  python ml/finetune/build_datasets.py requests
      -> ml/finetune/data/teacher_requests.jsonl, direct_train.jsonl, eval_*.jsonl, baselines.json
  (Colab: 1_teacher_drafts.ipynb turns teacher_requests.jsonl into teacher_outputs.jsonl)
  python ml/finetune/build_datasets.py assemble --teacher ml/finetune/data/teacher_outputs.jsonl
      -> ml/finetune/data/train.jsonl and stats.json (upload with eval_*.jsonl to 2_finetune_qwen3.ipynb)
"""
from __future__ import annotations

import argparse
import csv
import json
import random
import sys
from collections import Counter
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import mock

BACKEND = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BACKEND))

from app.config import settings  # noqa: E402
from app.data.roles import ROLES  # noqa: E402
from app.ml import models as ml  # noqa: E402
from app.services import assessment, cv_analysis, llm, questions, research  # noqa: E402
from app.services.retrieval import normalise, quote_in_text  # noqa: E402

DATA = BACKEND / "ml" / "data"
OUT = BACKEND / "ml" / "finetune" / "data"
SEED = 42
LABELS = ["correct", "contradictory", "partially_correct_incomplete", "irrelevant", "non_domain"]
VERDICT = {
    "correct": "correct: it covers the expected key points",
    "partially_correct_incomplete": "partially correct but incomplete: it is on the right track but misses part of the key points",
    "contradictory": "incorrect: it contradicts the key points",
    "irrelevant": "off target: it does not answer what was asked",
    "non_domain": "not a real answer to the question (off-topic or not about the subject)",
}
TECHNICAL_TYPES = ["Technical", "Behavioral", "Coding challenge", "System design", "HR / General", "Case study"]
GOVERNMENT_TYPES = ["Government", "Pakistan Affairs", "General Knowledge", "Current Affairs", "Situational judgment", "Role knowledge"]
DIFFICULTIES = ["Beginner", "Intermediate", "Advanced"]
CONTENT = ["relevance", "accuracy", "completeness", "subject_knowledge"]

# How many teacher requests to make per task (a free T4 drafts roughly 2,500 in about an hour).
N_EVALUATION_PER_LABEL = 320
N_FOLLOW_UP = 500
N_FOLLOW_UP_NONE = 200
N_CV = 300
N_EVAL_HELD_OUT = 300
N_FOLLOW_UP_HELD_OUT = 200


class Recorder:
    """Stands in for ``complete_json``: records the prompt, returns a fixed reply."""

    def __init__(self, reply=None):
        self.calls, self.reply = [], reply

    def __call__(self, system, user, task="questions", schema=None):
        self.calls.append({"task": task, "system": system, "user": user, "schema": schema})
        return self.reply


def scientsbank(split: str) -> list[dict]:
    with open(DATA / "scientsbank" / f"{split}.jsonl", encoding="utf-8") as handle:
        rows = [json.loads(line) for line in handle if line.strip()]
    for row in rows:
        row["label"] = LABELS[row["label"]] if isinstance(row["label"], int) else str(row["label"])
    return rows


def _qa(row) -> tuple[NS, NS]:
    question = NS(question_text=row["question"], reference_points=row["reference_answer"])
    response = NS(id="r", answer_text=row["student_answer"], transcript_confidence=1.0)
    return question, response


def gold_scores(row) -> dict:
    """The app's own mapping from a human label to rubric scores (writing criteria measured from the text)."""
    question, _ = _qa(row)
    rules = assessment._rule_scores(question, row["student_answer"].strip())
    onehot = {label: float(label == row["label"]) for label in LABELS}
    return {k: round(v) for k, v in assessment.model_scores(onehot, rules).items()}


def evaluation_prompts(row, category="Syllabus") -> dict:
    """Capture the app's evaluation (LLM scores everything) and feedback (trained model scored) prompts."""
    question, response = _qa(row)
    onehot = {label: float(label == row["label"]) for label in LABELS}
    rec = Recorder()
    with mock.patch.object(assessment, "complete_json", rec), mock.patch.object(assessment, "llm_available", lambda *_: True), \
            mock.patch.object(settings, "answer_scorer", "llm"):
        assessment.score_answer(question, response, category)
    with mock.patch.object(assessment, "complete_json", rec), mock.patch.object(settings, "answer_scorer", "model"), \
            mock.patch.object(ml, "answer_label_probabilities", lambda *_: onehot):
        assessment.score_answer(question, response, category)
    return {c["task"]: c for c in rec.calls}


def follow_up_prompts(row, category="Syllabus") -> dict:
    """Capture both follow-up prompts: wording (trained model decided yes) and decide-and-word (no model)."""
    question, _ = _qa(row)
    rec = Recorder()
    with mock.patch.object(questions, "complete_json", rec):
        with mock.patch.object(ml, "needs_follow_up", lambda *_: True):
            questions.follow_up(question, row["student_answer"], category)
        with mock.patch.object(ml, "needs_follow_up", lambda *_: None):
            questions.follow_up(question, row["student_answer"], category)
    return {"word": rec.calls[0], "decide": rec.calls[1]} if len(rec.calls) == 2 else {"word": rec.calls[0]}


def _message_pair(call: dict) -> list[dict]:
    return [{"role": "system", "content": call["system"]}, {"role": "user", "content": call["user"]}]


def _role(item: dict) -> NS:
    return NS(id="role", role_name=item["role_name"], category=item["category"], description=item["description"],
              requirements=item["requirements"])


def _curated(role) -> list:
    return [NS(source_title=s["title"], source_url=s["url"], source_type="curated", publication_date="",
               relevant_content=s["content"]) for s in research.curated_for(role)]


def _question_request(requests: list, item: dict, interview_type: str, difficulty: str, count: int, sources: list,
                      excerpts: list | None = None, syllabus_title: str = "", question_source: str = "role") -> None:
    """Capture the app's question prompt for one interview setup and queue it for the teacher."""
    role = _role(item)
    interview = NS(id="i", interview_type=interview_type, difficulty=difficulty, duration_minutes=15,
                   question_source=question_source, selected_topics="[]", coding_language="")
    syllabus = NS(title=syllabus_title) if excerpts else None
    rec = Recorder()
    with mock.patch.object(questions, "complete_json", rec):
        questions._from_llm(role, interview, None, syllabus, sources, excerpts or [], count)
    requests.append({
        "id": f"q-{len(requests)}", "kind": "questions", "teacher": {**rec.calls[0], "max_tokens": 1400},
        "meta": {"role": item, "interview_type": interview_type, "difficulty": difficulty, "count": count,
                 "sources": [vars(s) for s in sources], "excerpts": excerpts or [], "syllabus_title": syllabus_title,
                 "question_source": question_source},
    })


def question_requests(rng: random.Random) -> list[dict]:
    """Role-based questions: every role x interview category x difficulty, half with research sources (RAG)."""
    requests: list[dict] = []
    for item in ROLES:
        government = item["category"].lower() == "government"
        types = GOVERNMENT_TYPES if government else [t for t in TECHNICAL_TYPES if t != "Coding challenge" or item.get("coding_role")]
        for interview_type in types:
            for difficulty in DIFFICULTIES:
                sources = _curated(_role(item)) if rng.random() < 0.5 else []
                _question_request(requests, item, interview_type, difficulty, rng.choice([4, 5, 7]), sources)
    return requests


# Which roles and interview categories fit each study subject (ml/fetch_data.py SYLLABUS).
SUBJECT_SETUP = {
    "Database Systems": (["Database Administrator", "Backend Developer", "Software Engineer"], ["Technical"]),
    "Operating Systems": (["Computer Science Graduate (General)", "Software Engineer", "Programmer"], ["Technical"]),
    "Computer Networks": (["Computer Science Graduate (General)", "Software Engineer", "Backend Developer"], ["Technical"]),
    "Data Structures and Algorithms": (["Programmer", "Software Engineer", "Computer Science Graduate (General)"], ["Technical", "Coding challenge"]),
    "Object-Oriented Programming": (["Programmer", "Software Engineer", "Computer Science Graduate (General)"], ["Technical"]),
    "Software Engineering": (["Software Engineer", "Product Manager", "Computer Science Graduate (General)"], ["Technical", "System design"]),
    "Web Development": (["Web Developer", "Frontend Developer", "Backend Developer"], ["Technical"]),
    "Pakistan Affairs": (["Civil Services (CSS/PMS)", "FPSC / PPSC General Recruitment", "Government Officer"], ["Pakistan Affairs", "Government"]),
    "Government and Public Administration": (["Public Administration", "Government Officer", "Civil Services (CSS/PMS)"], ["Government", "Role knowledge"]),
    "Economics": (["Civil Services (CSS/PMS)", "FPSC / PPSC General Recruitment", "Public Administration"], ["General Knowledge", "Government"]),
    "General Knowledge": (["FPSC / PPSC General Recruitment", "Civil Services (CSS/PMS)"], ["General Knowledge"]),
}
N_SYLLABUS_PER_SUBJECT = 18
N_MIXED_PER_SUBJECT = 6


def syllabus_question_requests(rng: random.Random) -> list[dict]:
    """Syllabus-only and mixed (role research + material) questions, with excerpts chosen by the app's own retrieval."""
    path = DATA / "syllabus" / "material.jsonl"
    if not path.exists():
        print("  no syllabus material: run python ml/fetch_data.py syllabus", flush=True)
        return []
    material: dict[str, list[dict]] = {}
    for row in read_jsonl(path):
        material.setdefault(row["subject"], []).append(row)
    roles = {r["role_name"]: r for r in ROLES}
    requests: list[dict] = []
    for subject, rows in material.items():
        role_names, types = SUBJECT_SETUP[subject]
        topics = [r["topic"] for r in rows]
        # The candidate's "uploaded" notes: one document with a heading per topic, as a real syllabus upload would be.
        document = f"{subject}\n\n" + "\n\n".join(f"{r['topic']}\n{r['text']}" for r in rows)
        syllabus = NS(title=f"{subject} notes", extracted_text=document, topics_json=json.dumps(topics))
        for n in range(N_SYLLABUS_PER_SUBJECT + N_MIXED_PER_SUBJECT):
            mixed = n >= N_SYLLABUS_PER_SUBJECT
            item = roles[rng.choice(role_names)]
            count = rng.choice([4, 5, 7])
            limit = 3 if mixed else count
            chosen = rng.sample(topics, min(len(topics), rng.choice([limit, limit + 2])))
            excerpts = questions._syllabus_excerpts(syllabus, chosen, limit)
            if not excerpts:
                continue
            sources = _curated(_role(item)) if mixed else []
            _question_request(requests, item, rng.choice(types), rng.choice(DIFFICULTIES), count, sources,
                              excerpts, syllabus.title, "mixed" if mixed else "syllabus")
    return [{**r, "id": f"qs-{i}"} for i, r in enumerate(requests)]  # ids distinct from role-based ones


def cv_requests(rng: random.Random) -> list[dict]:
    csv.field_size_limit(10 ** 9)
    with open(DATA / "resume_atlas" / "train.csv", encoding="utf-8") as handle:
        resumes = [r for r in csv.DictReader(handle) if 150 <= len(r["Text"].split()) <= 1500]
    by_category: dict[str, list] = {}
    for r in resumes:
        by_category.setdefault(r["Category"], []).append(r)
    technical = [r for r in ROLES if r["category"].lower() != "government"]
    requests = []
    while len(requests) < N_CV:
        item = rng.choice(technical)
        mapped = cv_analysis.ROLE_CATEGORIES.get(item["role_name"], [])
        pool = [c for c in mapped if c in by_category] if rng.random() < 0.7 else list(by_category)
        if not pool:
            continue
        resume_row = rng.choice(by_category[rng.choice(pool)])
        resume = NS(id="cv", extracted_text=resume_row["Text"], sections_json="{}")
        role = _role(item)
        rec = Recorder()
        with mock.patch.object(cv_analysis, "complete_json", rec):
            cv_analysis._ai_analysis(resume, role, cv_analysis._rule_analysis(resume, role))
        requests.append({
            "id": f"cv-{len(requests)}", "kind": "cv", "teacher": {**rec.calls[0], "max_tokens": 1200},
            "meta": {"role": item, "resume_category": resume_row["Category"], "text": resume_row["Text"]},
        })
    return requests


def evaluation_feedback_teacher(row, prompts: dict) -> dict:
    """Teacher writes comments that agree with the human label; the student never sees the label."""
    system = (
        "You write short, supportive feedback on one answer from a mock interview or study practice. "
        f"An expert grader has already judged this answer as {VERDICT[row['label']]}. Your feedback must agree with that "
        "judgement and name what is right and what is missing compared with the key points. Judge only the answer text, "
        "never personality, emotion, or employability. Return JSON {\"comments\": 2-3 sentences, "
        "\"rewrite\": a short outline of a stronger answer}."
    )
    return {"task": "evaluation", "system": system, "user": prompts["feedback"]["user"].split("\nModel assessment:")[0],
            "schema": assessment.FEEDBACK_SCHEMA, "max_tokens": 400}


def stratified(rows: list[dict], per_label: int, rng: random.Random) -> list[dict]:
    picked = []
    for label in LABELS:
        group = [r for r in rows if r["label"] == label]
        picked += rng.sample(group, min(per_label, len(group)))
    rng.shuffle(picked)
    return picked


def write_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")


def read_jsonl(path: Path) -> list[dict]:
    with open(path, encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def build_requests() -> None:
    rng = random.Random(SEED)
    train = scientsbank("train")
    rng.shuffle(train)
    evaluation_rows = stratified(train, N_EVALUATION_PER_LABEL, rng)
    used = {id(r) for r in evaluation_rows}
    rest = [r for r in train if id(r) not in used]
    requests, direct = [], []

    print("Evaluation prompts", len(evaluation_rows), flush=True)
    for row in evaluation_rows:
        prompts = evaluation_prompts(row)
        requests.append({"id": f"e-{len(requests)}", "kind": "evaluation", "teacher": evaluation_feedback_teacher(row, prompts),
                         "meta": {"label": row["label"], "gold": gold_scores(row),
                                  "train": {task: _message_pair(call) for task, call in prompts.items()}}})

    incomplete = [r for r in rest if r["label"] in {"partially_correct_incomplete", "contradictory"}][:N_FOLLOW_UP]
    complete = [r for r in rest if r["label"] == "correct"][:N_FOLLOW_UP_NONE]
    print("Follow-up prompts", len(incomplete), "+", len(complete), flush=True)
    for row in incomplete:
        prompts = follow_up_prompts(row)
        requests.append({"id": f"f-{len(requests)}", "kind": "follow_up", "teacher": {**prompts["word"], "max_tokens": 120},
                         "meta": {"label": row["label"], "train": {k: _message_pair(c) for k, c in prompts.items()}}})
    for row in complete:
        prompts = follow_up_prompts(row)
        if "decide" in prompts:
            direct.append({"task": "follow_up", "source": "scientsbank-label",
                           "messages": _message_pair(prompts["decide"]) + [{"role": "assistant", "content": json.dumps({"follow_up": None})}]})

    print("Question prompts", flush=True)
    requests += question_requests(rng)
    print("Syllabus question prompts", flush=True)
    requests += syllabus_question_requests(rng)
    print("CV prompts", flush=True)
    requests += cv_requests(rng)

    # Held-out sets: unseen questions (test-uq), never used for training.
    held = scientsbank("test-uq")
    eval_rows = stratified(held, N_EVAL_HELD_OUT // len(LABELS), rng)
    evaluation_eval, follow_eval = [], []
    with_ml = ml.answer_label_probabilities("q", "r", "a") is not None
    for row in eval_rows:
        prompts = evaluation_prompts(row)
        question, _ = _qa(row)
        probs = ml.answer_label_probabilities(row["question"], row["reference_answer"], row["student_answer"]) if with_ml else None
        classifier = ({k: round(v) for k, v in assessment.model_scores(probs, assessment._rule_scores(question, row["student_answer"])).items()}
                      if probs else None)
        evaluation_eval.append({"messages": _message_pair(prompts["evaluation"]), "label": row["label"],
                                "gold": gold_scores(row), "classifier": classifier})
    for row in rng.sample(held, N_FOLLOW_UP_HELD_OUT):
        prompts = follow_up_prompts(row)
        if "decide" not in prompts:
            continue
        decision = ml.needs_follow_up(row["question"], row["reference_answer"], row["student_answer"])
        follow_eval.append({"messages": _message_pair(prompts["decide"]), "label": row["label"],
                            "needs_follow_up": row["label"] != "correct", "classifier": decision})

    write_jsonl(OUT / "teacher_requests.jsonl", requests)
    write_jsonl(OUT / "direct_train.jsonl", direct)
    write_jsonl(OUT / "eval_evaluation.jsonl", evaluation_eval)
    write_jsonl(OUT / "eval_follow_up.jsonl", follow_eval)
    baselines = {"evaluation": score_predictions([(r["gold"], r["classifier"], r["label"]) for r in evaluation_eval if r["classifier"]]),
                 "follow_up": decision_accuracy([(r["needs_follow_up"], r["classifier"]) for r in follow_eval if r["classifier"] is not None])}
    (OUT / "baselines.json").write_text(json.dumps({"trained_classifier_on_held_out": baselines}, indent=2), encoding="utf-8")
    print(json.dumps({"teacher_requests": Counter(r["kind"] for r in requests), "direct": len(direct),
                      "eval_evaluation": len(evaluation_eval), "eval_follow_up": len(follow_eval), "baselines": baselines}, indent=2))


# ----------------------------------------------------------------- metrics (also used by the notebook)
def verdict(scores: dict) -> str:
    accuracy = float(scores.get("accuracy", 0))
    return "correct" if accuracy >= 78 else "partial" if accuracy >= 40 else "wrong"


def gold_verdict(label: str) -> str:
    return {"correct": "correct", "partially_correct_incomplete": "partial"}.get(label, "wrong")


def score_predictions(items: list[tuple[dict, dict | None, str]]) -> dict:
    """items: (gold scores, predicted scores or None if unparsable, human label)."""
    parsed = [(g, p, label) for g, p, label in items if p and all(isinstance(p.get(k), (int, float)) for k in CONTENT)]
    if not parsed:
        return {"n": len(items), "parsed": 0}
    mae = sum(abs(float(p[k]) - g[k]) for g, p, _ in parsed for k in CONTENT) / (len(parsed) * len(CONTENT))
    correct = sum(verdict(p) == gold_verdict(label) for _, p, label in parsed)
    per_class = {}
    for cls in ("correct", "partial", "wrong"):
        tp = sum(verdict(p) == cls and gold_verdict(label) == cls for _, p, label in parsed)
        fp = sum(verdict(p) == cls and gold_verdict(label) != cls for _, p, label in parsed)
        fn = sum(verdict(p) != cls and gold_verdict(label) == cls for _, p, label in parsed)
        per_class[cls] = 2 * tp / (2 * tp + fp + fn) if tp else 0.0
    return {"n": len(items), "parsed": len(parsed), "content_mae": round(mae, 1),
            "verdict_accuracy": round(correct / len(parsed), 3), "verdict_macro_f1": round(sum(per_class.values()) / 3, 3)}


def decision_accuracy(items: list[tuple[bool, bool | None]]) -> dict:
    parsed = [(g, p) for g, p in items if p is not None]
    if not parsed:
        return {"n": len(items), "parsed": 0}
    tp = sum(g and p for g, p in parsed)
    fp = sum(p and not g for g, p in parsed)
    fn = sum(g and not p for g, p in parsed)
    return {"n": len(items), "parsed": len(parsed), "accuracy": round(sum(g == p for g, p in parsed) / len(parsed), 3),
            "f1_needs_follow_up": round(2 * tp / (2 * tp + fp + fn), 3) if tp else 0.0}


# ----------------------------------------------------------------- assemble
def _assistant(messages: list[dict], target: dict) -> list[dict]:
    return messages + [{"role": "assistant", "content": json.dumps(target, ensure_ascii=False)}]


def _clean_text(value, low=20, high=800) -> str | None:
    text = " ".join(str(value or "").split())
    return text if low <= len(text) <= high else None


def assemble_one(request: dict, payload: dict) -> tuple[list[dict], str]:
    """Return (training examples, reason if rejected)."""
    kind, meta = request["kind"], request["meta"]
    if kind == "evaluation":
        comments, rewrite = _clean_text(payload.get("comments")), _clean_text(payload.get("rewrite"), 10)
        if not comments or not rewrite:
            return [], "feedback too short or too long"
        return [
            {"task": "evaluation", "source": "scientsbank-label+teacher",
             "messages": _assistant(meta["train"]["evaluation"], {**meta["gold"], "comments": comments, "rewrite": rewrite})},
            {"task": "feedback", "source": "teacher", "messages": _assistant(meta["train"]["feedback"], {"comments": comments, "rewrite": rewrite})},
        ], ""
    if kind == "follow_up":
        text = _clean_text(payload.get("follow_up"), 12, 300)
        if not text or "?" not in text:
            return [], "not a single question"
        return [{"task": "follow_up", "source": "scientsbank-label+teacher", "messages": _assistant(m, {"follow_up": text})}
                for m in meta["train"].values()], ""
    if kind == "questions":
        role, count = _role(meta["role"]), meta["count"]
        excerpts = meta.get("excerpts") or []
        interview = NS(id="i", interview_type=meta["interview_type"], difficulty=meta["difficulty"], duration_minutes=15,
                       question_source=meta.get("question_source", "role"), selected_topics="[]", coding_language="")
        sources = [NS(**s) for s in meta["sources"]]
        syllabus = NS(title=meta.get("syllabus_title", "")) if excerpts else None
        with mock.patch.object(questions, "complete_json", Recorder(payload)):
            cleaned = questions._from_llm(role, interview, None, syllabus, sources, excerpts, count) or []
        accepted = {normalise(q["question"]) for q in cleaned}
        labels = {f"S{i + 1}" for i in range(len(sources))} | {f"M{i + 1}" for i in range(len(excerpts))}
        kept = []
        for item in payload.get("questions") or []:
            if isinstance(item, dict) and normalise(" ".join(str(item.get("question") or "").split())) in accepted:
                kept.append({**item, "cites": [c for c in item.get("cites") or [] if c in labels]})
        if len(kept) < count:
            return [], f"only {len(kept)} of {count} questions passed the app's checks"
        task = request["teacher"]["task"]
        return [{"task": task, "source": "teacher", "messages": _assistant(_message_pair(request["teacher"]), {"questions": kept[:count]})}], ""
    if kind == "cv":
        text, required = meta["text"], cv_analysis.requirements_of(_role(meta["role"]))
        lookup = {r.lower(): r for r in required}
        findings = [f for f in payload.get("findings") or [] if isinstance(f, dict) and str(f.get("text") or "").strip()
                    and quote_in_text(str(f.get("evidence") or ""), text) and cv_analysis.supports(str(f["text"]), str(f["evidence"]))]
        matched = []
        for m in payload.get("matched_requirements") or []:
            if not isinstance(m, dict):
                continue
            requirement = lookup.get(str(m.get("requirement") or "").strip().lower())
            evidence = str(m.get("evidence") or "")
            if requirement and quote_in_text(evidence, text) and cv_analysis.supports(f"experience with {requirement}", evidence, requirement):
                matched.append({"requirement": requirement, "evidence": evidence})
        if not findings:
            return [], "no finding had supporting CV evidence"
        target = {"findings": findings[:8], "matched_requirements": matched,
                  "improvement_areas": [str(x) for x in payload.get("improvement_areas") or [] if isinstance(x, str)][:6],
                  "suggestions": [str(x) for x in payload.get("suggestions") or [] if isinstance(x, str)][:6]}
        return [{"task": "cv_analysis", "source": "teacher", "messages": _assistant(_message_pair(request["teacher"]), target)}], ""
    return [], f"unknown kind {kind}"


def assemble(teacher_path: Path) -> None:
    requests = {r["id"]: r for r in read_jsonl(OUT / "teacher_requests.jsonl")}
    outputs = read_jsonl(teacher_path)
    examples, rejected = list(read_jsonl(OUT / "direct_train.jsonl")), Counter()
    seen = set()
    for out in outputs:
        request = requests.get(out.get("id"))
        if not request or out["id"] in seen:
            continue
        seen.add(out["id"])
        try:
            payload = llm._parse_json(out.get("output") or "")
        except ValueError:
            rejected[f"{request['kind']}: not JSON"] += 1
            continue
        if not isinstance(payload, dict):
            rejected[f"{request['kind']}: not an object"] += 1
            continue
        made, reason = assemble_one(request, payload)
        if reason:
            rejected[f"{request['kind']}: {reason}"] += 1
        examples += made
    random.Random(SEED).shuffle(examples)
    write_jsonl(OUT / "train.jsonl", examples)
    stats = {"requests": len(requests), "teacher_outputs": len(seen), "missing_outputs": len(requests) - len(seen),
             "examples_by_task": Counter(e["task"] for e in examples), "examples_by_source": Counter(e["source"] for e in examples),
             "rejected": rejected}
    (OUT / "stats.json").write_text(json.dumps(stats, indent=2), encoding="utf-8")
    print(json.dumps(stats, indent=2))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("requests")
    a = sub.add_parser("assemble")
    a.add_argument("--teacher", type=Path, default=OUT / "teacher_outputs.jsonl")
    args = parser.parse_args()
    if not settings.ml_enabled:
        sys.exit("ML_ENABLED must be true: the CV evidence check and the baselines use the embedding model.")
    build_requests() if args.command == "requests" else assemble(args.teacher)


if __name__ == "__main__":
    main()
