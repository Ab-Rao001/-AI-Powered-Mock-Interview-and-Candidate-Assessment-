"""Build fine-tuning data for the local Qwen3-4B model, using the app's own prompts and validators.

The training prompts are captured from the real service code (``complete_json`` is replaced by a
recorder), so the fine-tuned model sees exactly what the app sends at run time. Targets come from:

* ``evaluation``/``feedback``: SciEntsBank's human labels (scores, via the app's own label-to-rubric
  mapping) plus teacher-written comments that must agree with the human label;
* ``follow_up``: SciEntsBank labels decide whether a follow-up is needed; the teacher words it;
* ``questions``/``government_questions`` and ``cv_analysis``: teacher drafts that are kept only if
  they pass the same checks the app applies (citations, duplicates, verbatim CV evidence that
  actually supports the claim).
* panel interviews (services/panel.py): each member's block of questions, written in that member's voice after the
  questions already asked (kept only if they pass the app's checks and repeat nothing already asked), and the
  member's cross-questions on real SciEntsBank answers (incomplete or wrong answers must be pressed; a correct one
  may be let go with null).

The teacher is a larger Qwen3 model run on a free Colab/Kaggle GPU (notebook 1). Everything a
teacher wrote is marked ``"source": "teacher"`` in the output; nothing here is presented as human-labelled.

Usage, from backend/:
  python ml/finetune/build_datasets.py requests
      -> ml/finetune/data/teacher_requests.jsonl, direct_train.jsonl, eval_*.jsonl, baselines.json
  (Colab: 1_teacher_drafts.ipynb turns teacher_requests.jsonl into teacher_outputs.jsonl)
  python ml/finetune/build_datasets.py assemble --teacher ml/finetune/data/teacher_outputs.jsonl
      -> ml/finetune/data/train.jsonl and stats.json (upload with eval_*.jsonl to 2_finetune_qwen3.ipynb)

Current affairs (included in ``requests``; on its own for an update of an existing fine-tune):
  python ml/finetune/build_datasets.py news-requests
      -> news_items.jsonl (dated Pakistan events: Wikipedia's "YEAR in Pakistan", CC BY-SA 4.0, each with the
         headline, publisher and link of the report it cites, plus today's items from the app's news feeds)
         and news_requests.jsonl (question-writing setups with 3-5 reports; four-answer sets per report)
  python ml/finetune/build_datasets.py assemble --requests ml/finetune/data/news_requests.jsonl \
      --teacher ml/finetune/data/news_teacher_outputs.jsonl --update
      -> train_update.jsonl (new examples plus a replay sample of train.jsonl) and eval_news.jsonl

The model is taught the skill, not the news: questions come from whatever reports the prompt gives it, and answers
are judged against the reported facts. The facts themselves come from the live feeds at run time (app/services/news.py).
"""
from __future__ import annotations

import argparse
import csv
import html
import json
import random
import re
import sys
import zlib
from collections import Counter
from datetime import date
from pathlib import Path
from urllib.parse import urlparse
from types import SimpleNamespace as NS
from unittest import mock

BACKEND = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BACKEND))

from app.config import settings  # noqa: E402
from app.data.question_bank import BANK  # noqa: E402
from app.data.roles import ROLES  # noqa: E402
from app.ml import models as ml  # noqa: E402
from app.services import assessment, cv_analysis, llm, news, panel, questions, research  # noqa: E402
from app.services.retrieval import normalise, quote_in_text, tokens  # noqa: E402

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
N_PANEL_ROUNDS = 12        # each round: every role x every member of its panel writes one block of questions
N_CROSS = 450              # cross-questions on incomplete or wrong answers
N_CROSS_CORRECT = 150      # and on correct ones (the member may move on: null)


class Recorder:
    """Stands in for ``complete_json``: records the prompt, returns a fixed reply."""

    def __init__(self, reply=None):
        self.calls, self.reply = [], reply

    def __call__(self, system, user, task="questions", schema=None, personal=None):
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
    return _evaluation_prompts_for(question, response, {label: float(label == row["label"]) for label in LABELS}, category)


def _evaluation_prompts_for(question, response, onehot: dict, category: str) -> dict:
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


def _interview(meta_or_args: dict) -> NS:
    return NS(id="i", interview_type=meta_or_args["interview_type"], difficulty=meta_or_args["difficulty"], duration_minutes=15,
              question_source=meta_or_args.get("question_source", "role"), selected_topics="[]", coding_language="",
              interview_format="panel" if meta_or_args.get("panelist") else "single")


def _question_request(requests: list, item: dict, interview_type: str, difficulty: str, count: int, sources: list,
                      excerpts: list | None = None, syllabus_title: str = "", question_source: str = "role", news: int = 0,
                      panelist: str | None = None, asked: list[str] | None = None) -> None:
    """Capture the app's question prompt for one interview setup and queue it for the teacher.
    ``panelist``: a panel member's key (their block of a panel interview); ``asked``: questions already in the interview."""
    role = _role(item)
    meta = {"role": item, "interview_type": interview_type, "difficulty": difficulty, "count": count,
            "sources": [vars(s) for s in sources], "excerpts": excerpts or [], "syllabus_title": syllabus_title,
            "question_source": question_source, "news": news, "panelist": panelist, "asked": asked or []}
    syllabus = NS(title=syllabus_title) if excerpts else None
    rec = Recorder()
    with mock.patch.object(questions, "complete_json", rec):
        questions._from_llm(role, _interview(meta), None, syllabus, sources, excerpts or [], count, news,
                            panelist=panel.member(role, panelist), asked=asked or [])
    requests.append({"id": f"q-{len(requests)}", "kind": "questions", "teacher": {**rec.calls[0], "max_tokens": 1400}, "meta": meta})


def _bank_for(item: dict) -> list[str]:
    return [b["question"] for b in BANK if "*" in b["roles"] or item["role_name"] in b["roles"]]


def _asked(item: dict, rng: random.Random, most: int) -> list[str]:
    """Questions an interview has already asked (as the app passes them when it writes the rest)."""
    bank = _bank_for(item)
    return rng.sample(bank, min(len(bank), rng.randint(0, most)))


def question_requests(rng: random.Random) -> list[dict]:
    """Role-based questions: every role x interview category x difficulty, half with research sources (RAG)."""
    requests: list[dict] = []
    for item in ROLES:
        government = item["category"].lower() == "government"
        types = GOVERNMENT_TYPES if government else [t for t in TECHNICAL_TYPES if t != "Coding challenge" or item.get("coding_role")]
        for interview_type in types:
            for difficulty in DIFFICULTIES:
                sources = _curated(_role(item)) if rng.random() < 0.5 else []
                # Half are the rest of an interview that started with two bank questions (questions_status "writing").
                asked = _asked(item, rng, 2) if rng.random() < 0.5 else []
                _question_request(requests, item, interview_type, difficulty, rng.choice([3, 4, 5, 7]), sources, asked=asked)
    return requests


def panel_question_requests(rng: random.Random, news_items: list[dict]) -> list[dict]:
    """Panel interviews: every role x every member of its panel, each writing one block in their own voice after the
    questions already asked. The current-affairs member writes from today's reports when there are some."""
    reports = [i for i in news_items if i["split"] == "train"]
    requests: list[dict] = []
    for _ in range(N_PANEL_ROUNDS):
        for item in ROLES:
            role = _role(item)
            government = item["category"].lower() == "government"
            for member in panel.members(role):
                count = rng.choice([2, 3, 4, 5, 6])
                asked = [panel.opening(role)["question"]] + _asked(item, rng, 6)
                sources, news_count = [], 0
                if member.news and reports and rng.random() < 0.7:
                    chosen = [_news_source(i) for i in rng.sample(reports, min(rng.choice([2, 3, 4]), len(reports)))]
                    sources = chosen + _curated(role)
                    news_count = max(1, min(count // 2, len(chosen)))
                elif rng.random() < 0.5:
                    sources = _curated(role)
                _question_request(requests, item, "Government" if government else "Mixed", rng.choice(DIFFICULTIES), count,
                                  sources, news=news_count, panelist=member.key, asked=asked)
    return [{**r, "id": f"pq-{i}"} for i, r in enumerate(requests)]


CROSS_ROLES = ["Lecturer (Public Service Commission)", "FPSC / PPSC General Recruitment", "Computer Science Graduate (General)"]


def cross_question_prompt(row: dict, item: dict, member_key: str) -> dict:
    """Capture the app's panel cross-question prompt for a real (SciEntsBank) answer to a subject question."""
    role = _role(item)
    question = NS(question_text=row["question"], reference_points=row["reference_answer"], category="Role knowledge",
                  panelist=member_key, source_excerpt="")
    rec = Recorder()
    with mock.patch.object(questions, "complete_json", rec), mock.patch.object(questions, "local_busy", lambda *_: False):
        questions.cross_question(question, row["student_answer"], [], NS(interview_type="Government"), role, 0)
    return rec.calls[0]


def cross_question_requests(rows: list[dict], rng: random.Random) -> list[dict]:
    """The subject specialist (or technical lead) pressing on real student answers: incomplete and wrong ones, and some
    correct ones, where moving on (null) is allowed."""
    roles = {r["role_name"]: r for r in ROLES}
    weak = [r for r in rows if r["label"] in {"partially_correct_incomplete", "contradictory"}]
    good = [r for r in rows if r["label"] == "correct"]
    chosen = rng.sample(weak, min(N_CROSS, len(weak))) + rng.sample(good, min(N_CROSS_CORRECT, len(good)))
    requests = []
    for row in chosen:
        item = roles[rng.choice(CROSS_ROLES)]
        member = "expert" if item["category"] == "government" else "lead"
        call = cross_question_prompt(row, item, member)
        requests.append({"id": f"x-{len(requests)}", "kind": "cross_question", "teacher": {**call, "max_tokens": 150},
                         "meta": {"label": row["label"], "question": row["question"]}})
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

    print("Panel cross-question prompts", flush=True)
    follow_used = {id(r) for r in incomplete + complete}
    requests += cross_question_requests([r for r in rest if id(r) not in follow_used], rng)
    print("Question prompts", flush=True)
    requests += question_requests(rng)
    print("Syllabus question prompts", flush=True)
    requests += syllabus_question_requests(rng)
    print("CV prompts", flush=True)
    requests += cv_requests(rng)
    print("Current-affairs prompts", flush=True)
    corpus = news_corpus()
    requests += news_requests(corpus, rng)
    print("Panel question prompts", flush=True)
    requests += panel_question_requests(rng, corpus)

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


# ----------------------------------------------------------------- current affairs
NEWS_YEARS = (2020, 2021, 2022, 2023, 2024, 2025, 2026)
NEWS_HELD_OUT_PERCENT = 15          # reports kept out of training (by link), for measuring answers on unseen news
N_NEWS_QUESTION_SETUPS = 240
N_NEWS_ANSWER_SETS = 160            # four answers each
N_NEWS_ANSWER_SETS_HELD_OUT = 40
N_REPLAY = 1200                     # old examples mixed into an update, so the model keeps what it learned
NEWS_TYPES = ["Current Affairs", "Government", "Pakistan Affairs", "General Knowledge", "Role knowledge", "Mixed"]
NEWS_ANSWER_LABELS = {"correct": "correct", "partial": "partially_correct_incomplete", "contradicts": "contradictory",
                      "off_topic": "irrelevant"}
GENERIC_NEWS_WORDS = set(tokens("Pakistan Pakistani government federal provincial country national policy minister said year "
                                 "official officials report reported people new"))
MONTHS = {m: i for i, m in enumerate(["January", "February", "March", "April", "May", "June", "July", "August",
                                      "September", "October", "November", "December"], 1)}
DATE_LEAD = re.compile(r"^(?:(\d{1,2})\s+([A-Z][a-z]+)|([A-Z][a-z]+)\s+(\d{1,2}))\s*(?:–|—|-|&ndash;|\{\{ndash\}\})\s*")
# The evaluation instructions gained one clause for reported facts; old examples are refreshed to match the app.
OLD_EVALUATION_RULE = "Judge only the answer text against the question and key points. Do not infer personality, emotion, honesty, or "
NEW_EVALUATION_RULE = ("Judge only the answer text against the question and key points (and the reported facts, when given: they are "
                       "current, so do not mark an answer wrong for agreeing with them). Do not infer personality, emotion, honesty, or ")


def _wiki_clean(text: str) -> str:
    text = re.sub(r"<ref[^>]*/>", "", text)
    text = re.sub(r"<ref[^>]*>.*?</ref>", "", text, flags=re.S)
    for _ in range(3):
        text = re.sub(r"\{\{[^{}]*\}\}", "", text)
    text = re.sub(r"\[\[(?:[^|\]]*\|)?([^\]]+)\]\]", r"\1", text)
    text = re.sub(r"\[https?://\S+ ([^\]]+)\]", r"\1", text)
    text = re.sub(r"'{2,}|<[^>]+>", "", text)
    return " ".join(html.unescape(text).split())


def _citation(raw: str) -> dict | None:
    """The first cited news report of a Wikipedia event: its headline, publisher and link."""
    for cite in re.findall(r"<ref[^>/]*>(.*?)</ref>", raw, flags=re.S):
        fields = {k.lower(): v.strip() for k, v in re.findall(r"\|\s*([A-Za-z-]+)\s*=\s*([^|}]*)", cite)}
        url, title = fields.get("url", ""), _wiki_clean(fields.get("title", ""))
        publisher = _wiki_clean(fields.get("website") or fields.get("work") or fields.get("newspaper") or fields.get("publisher") or "")
        if url.startswith("http") and len(title) > 10:
            return {"url": url, "title": title, "publisher": publisher or (urlparse(url).hostname or "").removeprefix("www.")}
    return None


def wikipedia_events(year: int) -> list[dict]:
    """Dated events from Wikipedia's "<year> in Pakistan" (CC BY-SA 4.0), each with the report it cites."""
    import httpx

    page = f"{year}_in_Pakistan"
    response = httpx.get("https://en.wikipedia.org/w/api.php", headers={"User-Agent": research.user_agent()}, timeout=30,
                         params={"action": "parse", "page": page, "prop": "wikitext", "format": "json", "formatversion": 2})
    response.raise_for_status()
    text = response.json()["parse"]["wikitext"]
    start = re.search(r"^==\s*Events\s*==\s*$", text, re.M)
    if not start:
        return []
    end = re.search(r"^==[^=].*==\s*$", text[start.end():], re.M)
    body = text[start.end(): start.end() + end.start()] if end else text[start.end():]
    month = day = None
    out = []
    for line in body.splitlines():
        heading = re.match(r"^===\s*([A-Za-z]+)\s*===", line)
        if heading:
            month, day = MONTHS.get(heading.group(1).title()), None
            continue
        bullet = re.match(r"^(\*+)\s*(.*)$", line)
        if not bullet or not month:
            continue
        raw = bullet.group(2)
        lead = DATE_LEAD.match(raw)
        if lead:
            month = MONTHS.get(lead.group(2) or lead.group(3), month)
            day = int(lead.group(1) or lead.group(4))
            raw = raw[lead.end():]
        elif len(bullet.group(1)) == 1:
            day = None  # a top-level event without a date
        citation, sentence = _citation(raw), _wiki_clean(raw)
        if not day or not citation or len(sentence) < 40 or news.SKIP.search(sentence):
            continue
        try:
            when = date(year, month, day)
        except ValueError:
            continue
        out.append({"publisher": citation["publisher"][:60], "title": citation["title"][:240], "url": citation["url"],
                    "published": when.isoformat(), "excerpt": sentence[: news.EXCERPT_CHARS],
                    "origin": f"https://en.wikipedia.org/wiki/{page}", "license": "CC BY-SA 4.0"})
    return out


def news_corpus(refresh: bool = False) -> list[dict]:
    """Every usable dated report, scored and split; cached in news_items.jsonl so requests and assembly agree."""
    path = OUT / "news_items.jsonl"
    if path.exists() and not refresh:
        return read_jsonl(path)
    items = []
    for year in NEWS_YEARS:
        found = wikipedia_events(year)
        print(f"Wikipedia {year} in Pakistan: {len(found)} events", flush=True)
        items += found
    live = news.all_items(force=True)
    print(f"News feeds today: {len(live)} items", flush=True)
    items += [{"publisher": i["publisher"], "title": i["title"], "url": i["url"], "published": i["published"].date().isoformat(),
               "excerpt": i["excerpt"], "origin": "rss", "license": "short excerpt from the publisher's feed"} for i in live]
    unique = list({i["url"]: i for i in items}.values())
    news._score(unique)  # same interview-fit test the app applies at run time
    kept = [i for i in unique if i["fit"] >= news.MIN_FIT]
    for item in kept:
        item["split"] = "held_out" if zlib.crc32(item["url"].encode()) % 100 < NEWS_HELD_OUT_PERCENT else "train"
    print(f"Current-affairs reports: {len(kept)} of {len(unique)} fit an interview area "
          f"({sum(i['split'] == 'held_out' for i in kept)} held out)", flush=True)
    write_jsonl(path, kept)
    return kept


def _news_source(item: dict) -> NS:
    """A report as the question writer sees it at run time (the label format of news.label)."""
    when = date.fromisoformat(item["published"]).strftime("%d %b %Y").lstrip("0")
    return NS(source_type="live", publication_date=item["published"], source_url=item["url"],
              source_title=f"{item['publisher']}, {when}: {item['title']}"[:255], relevant_content=item["excerpt"])


NEWS_TEACHER_SYSTEM = "You write realistic practice data for a mock-interview app used by candidates in Pakistan. Reply with JSON only."


def _news_answer_prompt(question: dict) -> str:
    return (
        f"A candidate in a civil-service mock interview was asked:\n\"{question['question']}\"\n\n"
        f"Facts reported by the source ({question['source_title']}): {question['excerpt']}\n\n"
        "Write four different answers a candidate might give, each 70-160 words of natural spoken English:\n"
        "1. \"correct\": uses the reported facts accurately, explains the background and why it matters for Pakistan, "
        "and gives a sensible recommendation.\n"
        "2. \"partial\": on topic but thin: gets the gist, misses most reported facts and gives no clear recommendation.\n"
        "3. \"contradicts\": confidently misstates the reported facts (wrong figures, wrong institution, or the opposite outcome).\n"
        "4. \"off_topic\": a fluent answer about a different subject that does not address the question.\n"
        "For each, add \"comments\": 2-3 sentences of specific, supportive feedback that match its quality (say plainly when "
        "it is wrong or off topic), and \"rewrite\": a short outline of a stronger answer. Never judge personality.\n"
        "Return {\"answers\": [{\"kind\": \"correct\"|\"partial\"|\"contradicts\"|\"off_topic\", \"answer\": string, "
        "\"comments\": string, \"rewrite\": string}]}."
    )


def news_requests(items: list[dict], rng: random.Random) -> list[dict]:
    """Question-writing setups with 3-5 reports (like a government interview's research), and four-answer sets."""
    train = [i for i in items if i["split"] == "train"]
    held = [i for i in items if i["split"] == "held_out"]
    if not train:
        sys.exit("No current-affairs reports to train on: check the network and HTTP_CONTACT, then run news-requests --refresh.")
    government = [r for r in ROLES if r["category"].lower() == "government"]
    setups: list[dict] = []
    for _ in range(N_NEWS_QUESTION_SETUPS):
        item, kind, count = rng.choice(government), rng.choice(NEWS_TYPES), rng.choice([3, 4, 5])
        reports = [_news_source(i) for i in rng.sample(train, min(rng.choice([3, 4, 5]), len(train)))]
        quota = questions.news_quota(NS(interview_type=kind, question_source="role"), _role(item), count + rng.choice([0, 1, 2]))
        wanted = max(1, min(quota, count, len(reports)))
        _question_request(setups, item, kind, rng.choice(DIFFICULTIES), count, reports + _curated(_role(item)), news=wanted)
    for index, request in enumerate(setups):
        request["id"] = f"nq-{index}"
    answers = []
    chosen = [(i, False) for i in rng.sample(train, min(N_NEWS_ANSWER_SETS, len(train)))]
    chosen += [(i, True) for i in rng.sample(held, min(N_NEWS_ANSWER_SETS_HELD_OUT, len(held)))]
    for item, held_out in chosen:
        source = _news_source(item)
        q = questions._news_question(source, rng.choice(DIFFICULTIES))
        question = {"question": q["question"], "points": q["points"], "source_title": q["source_title"], "excerpt": q["excerpt"]}
        answers.append({"id": f"na-{len(answers)}", "kind": "news_answers",
                        "teacher": {"task": "news_answers", "system": NEWS_TEACHER_SYSTEM, "user": _news_answer_prompt(question),
                                    "schema": None, "max_tokens": 2000},
                        "meta": {"question": question, "held_out": held_out,
                                 "category": rng.choice(["Government", "Current Affairs", "Pakistan Affairs", "General Knowledge"])}})
    return setups + answers


def assemble_news_answers(meta: dict, payload: dict) -> tuple[list[dict], str]:
    """Evaluation and feedback examples from a four-answer set. The label is the kind of answer the teacher was asked
    to write (synthetic, not a human judgement), checked against the report; scores use the app's own mapping."""
    q = meta["question"]
    question = NS(question_text=q["question"], reference_points=q["points"], category="Current Affairs",
                  source_title=q["source_title"], source_excerpt=q["excerpt"])
    facts = set(tokens(q["excerpt"])) - GENERIC_NEWS_WORDS
    made, labels, problem = [], set(), ""
    for answer in payload.get("answers") or []:
        if not isinstance(answer, dict):
            continue
        label = NEWS_ANSWER_LABELS.get(str(answer.get("kind") or ""))
        text, comments = _clean_text(answer.get("answer"), 40, 1500), _clean_text(answer.get("comments"))
        rewrite = _clean_text(answer.get("rewrite"), 10)
        if not label or not text or not comments or not rewrite or label in labels:
            continue
        overlap = len(set(tokens(text)) & facts)
        if label in {"correct", "contradictory"} and overlap < 3:
            problem = f"the {label} answer does not discuss the report"
            continue
        if label == "irrelevant" and overlap > 3:
            problem = "the off-topic answer discusses the report"
            continue
        labels.add(label)
        onehot = {name: float(name == label) for name in LABELS}
        prompts = _evaluation_prompts_for(question, NS(id="r", answer_text=text, transcript_confidence=1.0), onehot, meta["category"])
        rules = assessment._rule_scores(question, text)
        gold = {k: round(v) for k, v in assessment.model_scores(onehot, rules).items()}
        if meta.get("held_out"):
            made.append({"task": "eval_news", "messages": _message_pair(prompts["evaluation"]), "label": label, "gold": gold})
            continue
        made += [
            {"task": "evaluation", "source": "teacher-synthetic-label",
             "messages": _assistant(_message_pair(prompts["evaluation"]), {**gold, "comments": comments, "rewrite": rewrite})},
            {"task": "feedback", "source": "teacher", "messages": _assistant(_message_pair(prompts["feedback"]), {"comments": comments, "rewrite": rewrite})},
        ]
    if len(labels) < 3:
        return [], "fewer than three usable answers" + (f" ({problem})" if problem else "")
    return made, ""


def refresh_prompt(example: dict) -> dict:
    """An old example with its prompt as the app sends it today."""
    for message in example["messages"]:
        if message["role"] == "system" and OLD_EVALUATION_RULE in message["content"]:
            message["content"] = message["content"].replace(OLD_EVALUATION_RULE, NEW_EVALUATION_RULE)
    return example


def replay_sample(examples: list[dict], n: int, rng: random.Random) -> list[dict]:
    """``n`` old examples, each task in its original share."""
    by_task: dict[str, list[dict]] = {}
    for example in examples:
        by_task.setdefault(example["task"], []).append(example)
    picked = []
    for task, group in by_task.items():
        picked += rng.sample(group, min(len(group), round(n * len(group) / len(examples))))
    return [refresh_prompt(e) for e in picked]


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
        interview = _interview(meta)
        sources = [NS(**s) for s in meta["sources"]]
        syllabus = NS(title=meta.get("syllabus_title", "")) if excerpts else None
        with mock.patch.object(questions, "complete_json", Recorder(payload)):
            cleaned = questions._from_llm(role, interview, None, syllabus, sources, excerpts, count, meta.get("news", 0),
                                          panelist=panel.member(role, meta.get("panelist")), asked=meta.get("asked") or []) or []
        asked = meta.get("asked") or []
        cleaned = [q for q in cleaned if not any(questions._jaccard(q["question"], a) > 0.6 for a in asked)]
        wanted_news = meta.get("news", 0)
        if wanted_news and sum(1 for q in cleaned if q.get("news")) != wanted_news:
            return [], f"not exactly {wanted_news} questions from the news reports"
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
    if kind == "cross_question":
        raw = payload.get("follow_up")
        if raw is None:
            if meta["label"] != "correct":
                return [], "moved on from an incomplete or wrong answer"
            return [{"task": "follow_up", "source": "scientsbank-label+teacher",
                     "messages": _assistant(_message_pair(request["teacher"]), {"follow_up": None})}], ""
        text = _clean_text(raw, 12, 300)
        if not text or "?" not in text or questions._jaccard(text, meta["question"]) > 0.7:
            return [], "not a single new question"
        return [{"task": "follow_up", "source": "scientsbank-label+teacher",
                 "messages": _assistant(_message_pair(request["teacher"]), {"follow_up": text})}], ""
    if kind == "news_answers":
        return assemble_news_answers(meta, payload)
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


def assemble(teacher_path: Path, requests_path: Path | None = None, update: bool = False) -> None:
    """Keep the teacher drafts that pass the app's checks. ``update``: only the given (new) requests, plus a replay
    sample of the existing train.jsonl, written to train_update.jsonl for a run that continues the last fine-tune."""
    requests = {r["id"]: r for r in read_jsonl(requests_path or OUT / "teacher_requests.jsonl")}
    outputs = read_jsonl(teacher_path)
    examples, rejected = ([] if update else list(read_jsonl(OUT / "direct_train.jsonl"))), Counter()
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
    eval_news = [e for e in examples if e["task"] == "eval_news"]
    examples = [e for e in examples if e["task"] != "eval_news"]
    new = len(examples)
    rng = random.Random(SEED)
    if update:
        previous = OUT / "train.jsonl"
        if not previous.exists():
            sys.exit("train.jsonl from the last fine-tune is missing: an update replays part of it.")
        examples += replay_sample(read_jsonl(previous), N_REPLAY, rng)
    rng.shuffle(examples)
    write_jsonl(OUT / ("train_update.jsonl" if update else "train.jsonl"), examples)
    if eval_news:
        write_jsonl(OUT / "eval_news.jsonl", eval_news)
    stats = {"requests": len(requests), "teacher_outputs": len(seen), "missing_outputs": len(requests) - len(seen),
             "new_examples": new, "replayed": len(examples) - new, "eval_news": len(eval_news),
             "examples_by_task": Counter(e["task"] for e in examples), "examples_by_source": Counter(e["source"] for e in examples),
             "rejected": rejected}
    (OUT / ("stats_update.json" if update else "stats.json")).write_text(json.dumps(stats, indent=2), encoding="utf-8")
    print(json.dumps(stats, indent=2))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("requests")
    n = sub.add_parser("news-requests")
    n.add_argument("--refresh", action="store_true", help="fetch the news reports again instead of using news_items.jsonl")
    a = sub.add_parser("assemble")
    a.add_argument("--teacher", type=Path, default=OUT / "teacher_outputs.jsonl")
    a.add_argument("--requests", type=Path, default=None, help="default: teacher_requests.jsonl")
    a.add_argument("--update", action="store_true", help="new examples plus a replay of train.jsonl -> train_update.jsonl")
    args = parser.parse_args()
    if not settings.ml_enabled:
        sys.exit("ML_ENABLED must be true: the CV evidence check and the baselines use the embedding model.")
    if args.command == "requests":
        build_requests()
    elif args.command == "news-requests":
        made = news_requests(news_corpus(args.refresh), random.Random(SEED))
        write_jsonl(OUT / "news_requests.jsonl", made)
        print(json.dumps({"news_requests": Counter(r["kind"] for r in made)}, indent=2))
    else:
        assemble(args.teacher, args.requests, args.update)


if __name__ == "__main__":
    main()
