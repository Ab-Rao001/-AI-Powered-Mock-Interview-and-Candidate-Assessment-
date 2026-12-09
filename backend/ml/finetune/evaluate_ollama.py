"""Measure an Ollama model on the held-out sets exactly as the app calls it (same prompts, JSON schema, sampling).

Usage, from backend/ (after build_datasets.py requests; Ollama running):
  python ml/finetune/evaluate_ollama.py --model qwen3:4b --limit 40
On a CPU each answer takes ~20-40 s, so --limit keeps the run short; the same rows are used for every
model, so results are comparable. Results are appended to ml/finetune/data/ollama_results.json.
"""
import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from app.services import assessment, llm, questions  # noqa: E402
from build_datasets import OUT, decision_accuracy, read_jsonl, score_predictions  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--model", required=True)
    parser.add_argument("--limit", type=int, default=40)
    args = parser.parse_args()
    if not llm._ollama_ready(args.model):
        sys.exit(f"Ollama is not running or {args.model} is not installed.")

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
