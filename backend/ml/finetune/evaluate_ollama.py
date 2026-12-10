"""Measure an Ollama model on the held-out sets exactly as the app calls it (same prompts, JSON schema, sampling).

Usage, from backend/ (after build_datasets.py requests; Ollama running):
  python ml/finetune/evaluate_ollama.py --model qwen3:4b --limit 40
  python ml/finetune/evaluate_ollama.py --model interviewai-qwen3-4b --news --limit 12
      # current affairs (after build_datasets.py news-requests): question writing from held-out reports, checked by the
      # app's own rules, and answer scoring on eval_news.jsonl when a teacher run has made it
On a CPU each answer takes ~20-40 s, so --limit keeps the run short; the same rows are used for every
model, so results are comparable. Results are appended to ml/finetune/data/ollama_results.json.
"""
import argparse
import json
import random
import re
import sys
import time
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from app.config import settings  # noqa: E402
from app.services import assessment, llm, questions  # noqa: E402
from build_datasets import (OUT, DIFFICULTIES, NEWS_TYPES, ROLES, NS, _curated, _news_source, _role,  # noqa: E402
                            decision_accuracy, read_jsonl, score_predictions)

WHEN = re.compile(r"\b(january|february|march|april|may|june|july|august|september|october|november|december|"
                  r"\d{1,2} (?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)|this (?:week|month)|recently|on \d)", re.I)


def news_questions(model: str, limit: int) -> dict:
    """Question writing from reports the model never trained on, checked by the app's own rules (questions._from_llm)."""
    held = [i for i in read_jsonl(OUT / "news_items.jsonl") if i["split"] == "held_out"]
    government = [r for r in ROLES if r["category"].lower() == "government"]
    rng = random.Random(7)  # the same setups for every model
    results, started = [], time.time()
    for n in range(limit):
        item, kind, count = rng.choice(government), rng.choice(NEWS_TYPES), rng.choice([3, 4, 5])
        reports = [_news_source(i) for i in rng.sample(held, min(4, len(held)))]
        wanted = max(1, min(questions.news_quota(NS(interview_type=kind, question_source="role"), _role(item), count), count, len(reports)))
        interview = NS(id="i", interview_type=kind, difficulty=rng.choice(DIFFICULTIES), duration_minutes=15,
                       question_source="role", selected_topics="[]", coding_language="")
        with mock.patch.object(settings, "ollama_main_model", model):
            made = questions._from_llm(_role(item), interview, None, None, reports + _curated(_role(item)), [], count, wanted) or []
        from_news = [q for q in made if q.get("news")]
        results.append({"wanted": wanted, "asked": count, "valid": len(made), "news": len(from_news),
                        "says_when": sum(bool(WHEN.search(q["question"])) for q in from_news)})
        print(f"news setup {n + 1}/{limit}: {results[-1]}", flush=True)
    total = max(1, sum(r["news"] for r in results))
    return {"setups": len(results),
            "replied_with_valid_questions": round(sum(r["valid"] > 0 for r in results) / max(1, len(results)), 3),
            "exactly_the_news_questions_asked_for": round(sum(r["news"] == r["wanted"] for r in results) / max(1, len(results)), 3),
            "at_least_one_news_question": round(sum(r["news"] > 0 for r in results) / max(1, len(results)), 3),
            "news_questions_that_say_when": round(sum(r["says_when"] for r in results) / total, 3),
            "seconds_per_setup": round((time.time() - started) / max(1, len(results)), 1)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--model", required=True)
    parser.add_argument("--limit", type=int, default=40)
    parser.add_argument("--news", action="store_true", help="measure current-affairs question writing and scoring instead")
    args = parser.parse_args()
    if not llm._ollama_ready(args.model):
        sys.exit(f"Ollama is not running or {args.model} is not installed.")
    if args.news:
        result = {"model": args.model, "news_questions": news_questions(args.model, args.limit)}
        if (OUT / "eval_news.jsonl").exists():
            rows = read_jsonl(OUT / "eval_news.jsonl")[: args.limit * 2]
            ask_rows = [(r["gold"], llm._ollama(args.model, r["messages"][0]["content"], r["messages"][1]["content"],
                                               assessment.EVALUATION_SCHEMA, llm.TASK_TOKENS["evaluation"]), r["label"]) for r in rows]
            result["news_evaluation"] = score_predictions(ask_rows)
        path = OUT / "ollama_news_results.json"
        history = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
        path.write_text(json.dumps(history + [result], indent=2), encoding="utf-8")
        print(json.dumps(result, indent=2))
        return

    def ask(row, schema, task):
        system, user = row["messages"][0]["content"], row["messages"][1]["content"]
        try:
            return llm._ollama(args.model, system, user, schema, llm.TASK_TOKENS[task])
        except Exception as exc:  # counted as unparsed
            print("  failed:", type(exc).__name__)
            return None

    # Same rows for every model: an even spread across labels.
    evaluation = read_jsonl(OUT / "eval_evaluation.jsonl")
    evaluation = evaluation[:: max(1, len(evaluation) // args.limit)][: args.limit]
    follow = read_jsonl(OUT / "eval_follow_up.jsonl")[: args.limit]
    started = time.time()
    scored = []
    for i, row in enumerate(evaluation, 1):
        scored.append((row["gold"], ask(row, assessment.EVALUATION_SCHEMA, "evaluation"), row["label"]))
        print(f"evaluation {i}/{len(evaluation)}", flush=True)
    decisions = []
    for i, row in enumerate(follow, 1):
        reply = ask(row, questions.FOLLOW_UP_SCHEMA, "follow_up")
        text = str((reply or {}).get("follow_up") or "").strip() if isinstance(reply, dict) else None
        decisions.append((row["needs_follow_up"], None if text is None else len(text) > 8))
        print(f"follow-up {i}/{len(follow)}", flush=True)
    result = {
        "model": args.model, "rows": {"evaluation": len(evaluation), "follow_up": len(follow)},
        "evaluation": score_predictions(scored),
        "trained_classifier_same_rows": score_predictions([(r["gold"], r["classifier"], r["label"]) for r in evaluation if r["classifier"]]),
        "follow_up": decision_accuracy(decisions),
        "trained_follow_up_model_same_rows": decision_accuracy([(r["needs_follow_up"], r["classifier"]) for r in follow]),
        "seconds_per_call": round((time.time() - started) / max(1, len(evaluation) + len(follow)), 1),
    }
    path = OUT / "ollama_results.json"
    history = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
    path.write_text(json.dumps(history + [result], indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
