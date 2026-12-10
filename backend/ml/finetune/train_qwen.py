"""QLoRA fine-tune of Qwen3-4B on train.jsonl, with before/after evaluation and GGUF export (GPU).

  python ml/finetune/train_qwen.py                     # everything; each stage is skipped if already done
  python ml/finetune/train_qwen.py --eval-limit 60     # quicker evaluation
  python ml/finetune/train_qwen.py --train ml/finetune/data/train_update.jsonl \
      --init-adapter ml/finetune/out/lora_adapter --out ml/finetune/out/update --lr 5e-5
                                                       # update: continue from the last fine-tune on new data

Needs (from build_datasets.py): train.jsonl, eval_evaluation.jsonl, eval_follow_up.jsonl, baselines.json, and
eval_news.jsonl when current-affairs data was built.
Writes to ml/finetune/out/ (or --out): results.json, lora_adapter/, checkpoints/ and interviewai-qwen3-4b.Q4_K_M.gguf.
Re-running resumes from the last checkpoint and skips finished stages. An update measures the previous fine-tune
("previous") instead of the base model, so the results show what the new data changed.
"""
import argparse
import glob
import json
import os
import re
import shutil
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA, OUT = HERE / "data", HERE / "out"
# Scratch work happens on local disk: Unsloth copies the tokenizer into a cache folder under the current directory
# and builds llama.cpp there, and a network mount such as Google Drive can show a just-written file as empty
# (json.decoder.JSONDecodeError while loading the tokenizer). Results, checkpoints and the model still go to OUT.
WORK = Path(os.environ.get("FT_WORK_DIR") or tempfile.gettempdir()) / "interviewai_train"
CONTENT = ["relevance", "accuracy", "completeness", "subject_knowledge"]


def read_jsonl(path: Path) -> list[dict]:
    with open(path, encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


# ---------------------------------------------------------- metrics (same definitions as build_datasets.py)
def parse_json(text):
    text = re.sub(r"<think>.*?</think>", "", text or "", flags=re.S).strip()
    if text.startswith("```"):
        text = text.strip("`").removeprefix("json").strip()
    for candidate in (text, text[text.find("{"): text.rfind("}") + 1]):
        try:
            return json.loads(candidate)
        except ValueError:
            continue
    return None


def verdict(scores):
    accuracy = float(scores.get("accuracy", 0))
    return "correct" if accuracy >= 78 else "partial" if accuracy >= 40 else "wrong"


def gold_verdict(label):
    return {"correct": "correct", "partially_correct_incomplete": "partial"}.get(label, "wrong")


def score_predictions(items):
    parsed = [(g, p, label) for g, p, label in items
              if isinstance(p, dict) and all(isinstance(p.get(k), (int, float)) for k in CONTENT)]
    if not parsed:
        return {"n": len(items), "parsed": 0}
    mae = sum(abs(float(p[k]) - g[k]) for g, p, _ in parsed for k in CONTENT) / (len(parsed) * len(CONTENT))
    f1 = {}
    for cls in ("correct", "partial", "wrong"):
        tp = sum(verdict(p) == cls and gold_verdict(l) == cls for _, p, l in parsed)
        fp = sum(verdict(p) == cls and gold_verdict(l) != cls for _, p, l in parsed)
        fn = sum(verdict(p) != cls and gold_verdict(l) == cls for _, p, l in parsed)
        f1[cls] = 2 * tp / (2 * tp + fp + fn) if tp else 0.0
    return {"n": len(items), "parsed": len(parsed), "content_mae": round(mae, 1),
            "verdict_accuracy": round(sum(verdict(p) == gold_verdict(l) for _, p, l in parsed) / len(parsed), 3),
            "verdict_macro_f1": round(sum(f1.values()) / 3, 3)}


def decision_accuracy(items):
    parsed = [(g, p) for g, p in items if p is not None]
    if not parsed:
        return {"n": len(items), "parsed": 0}
    tp = sum(g and p for g, p in parsed)
    fp = sum(p and not g for g, p in parsed)
    fn = sum(g and not p for g, p in parsed)
    return {"n": len(items), "parsed": len(parsed), "accuracy": round(sum(g == p for g, p in parsed) / len(parsed), 3),
            "f1_needs_follow_up": round(2 * tp / (2 * tp + fp + fn), 3) if tp else 0.0}


def recommendation(results: dict) -> str:
    classifier = results["trained_classifier"]["evaluation"]
    tuned = results.get("fine_tuned", {}).get("evaluation", {})
    if tuned.get("parsed") and tuned["verdict_macro_f1"] > classifier["verdict_macro_f1"] and tuned["content_mae"] < classifier["content_mae"]:
        return "Set ANSWER_SCORER=llm: the fine-tuned model beat the trained classifier on held-out answers."
    return "Keep ANSWER_SCORER=model: the trained classifier scores, the fine-tuned model writes the feedback."


# ---------------------------------------------------------- GPU stages
def main() -> None:
    global OUT
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--base", default="unsloth/Qwen3-4B", help="same weights as Ollama's qwen3:4b")
    parser.add_argument("--name", default="interviewai-qwen3-4b")
    parser.add_argument("--max-len", type=int, default=4096)
    parser.add_argument("--epochs", type=float, default=1)
    parser.add_argument("--rank", type=int, default=16)
    parser.add_argument("--lr", type=float, default=1e-4)
    parser.add_argument("--eval-limit", type=int, default=0, help="0 = all held-out rows")
    parser.add_argument("--quant", default="q4_k_m")
    parser.add_argument("--train", type=Path, default=DATA / "train.jsonl")
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument("--init-adapter", type=Path, default=None, help="continue from this LoRA adapter (an update run)")
    args = parser.parse_args()
    OUT = args.out.resolve()
    train_path, init_adapter = args.train.resolve(), args.init_adapter.resolve() if args.init_adapter else None
    if init_adapter and not (init_adapter / "adapter_model.safetensors").exists():
        raise SystemExit(f"No adapter in {init_adapter}: run the full fine-tune first.")
    OUT.mkdir(parents=True, exist_ok=True)
    WORK.mkdir(parents=True, exist_ok=True)
    os.chdir(WORK)

    import torch
    from unsloth import FastLanguageModel

    limit = args.eval_limit or None
    eval_rows = read_jsonl(DATA / "eval_evaluation.jsonl")[:limit]
    follow_rows = read_jsonl(DATA / "eval_follow_up.jsonl")[:limit]
    news_rows = read_jsonl(DATA / "eval_news.jsonl")[:limit] if (DATA / "eval_news.jsonl").exists() else []
    results_path = OUT / "results.json"
    results = json.loads(results_path.read_text()) if results_path.exists() else {
        "trained_classifier": json.loads((DATA / "baselines.json").read_text())["trained_classifier_on_held_out"]}

    def save_results():
        results_path.write_text(json.dumps(results, indent=2))

    model, tok = FastLanguageModel.from_pretrained(args.base, max_seq_length=args.max_len, load_in_4bit=True)

    def generate(net, rows, max_new_tokens, batch_size=8):
        FastLanguageModel.for_inference(net)
        tok.padding_side = "left"
        outputs = []
        for start in range(0, len(rows), batch_size):
            batch = rows[start:start + batch_size]
            texts = [tok.apply_chat_template(r["messages"], tokenize=False, add_generation_prompt=True, enable_thinking=False) for r in batch]
            enc = tok(texts, return_tensors="pt", padding=True, add_special_tokens=False).to("cuda")
            with torch.no_grad():
                out = net.generate(**enc, max_new_tokens=max_new_tokens, do_sample=False, repetition_penalty=1.05,
                                   pad_token_id=tok.pad_token_id)
            outputs += [tok.decode(o[enc["input_ids"].shape[1]:], skip_special_tokens=True) for o in out]
        return outputs

    def measure(net):
        evaluation = [parse_json(t) for t in generate(net, eval_rows, 450)]
        follow = [parse_json(t) for t in generate(net, follow_rows, 120)]
        decisions = [None if not isinstance(f, dict) else len(str(f.get("follow_up") or "").strip()) > 8 for f in follow]
        measured = {}
        if news_rows:  # answers to current-affairs questions on reports never trained on
            news = [parse_json(t) for t in generate(net, news_rows, 450)]
            measured["news_evaluation"] = score_predictions([(r["gold"], p, r["label"]) for r, p in zip(news_rows, news)])
        return {**measured, "evaluation": score_predictions([(r["gold"], p, r["label"]) for r, p in zip(eval_rows, evaluation)]),
                "follow_up": decision_accuracy([(r["needs_follow_up"], d) for r, d in zip(follow_rows, decisions)])}

    if "base" not in results and not init_adapter:
        print("Measuring the base model on held-out data", flush=True)
        results["base"] = measure(model)
        save_results()
    print(json.dumps(results, indent=2), flush=True)

    from datasets import Dataset
    from trl import SFTConfig, SFTTrainer
    from unsloth.chat_templates import train_on_responses_only

    model = FastLanguageModel.get_peft_model(
        model, r=args.rank, lora_alpha=args.rank, lora_dropout=0, bias="none", random_state=42,
        target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"],
        use_gradient_checkpointing="unsloth",
    )
    from peft import set_peft_model_state_dict
    from safetensors.torch import load_file
    if (OUT / "lora_adapter" / "adapter_model.safetensors").exists() and "training" in results:
        set_peft_model_state_dict(model, load_file(str(OUT / "lora_adapter" / "adapter_model.safetensors")))
        print("Loaded the trained adapter", flush=True)
    else:
        if init_adapter:
            set_peft_model_state_dict(model, load_file(str(init_adapter / "adapter_model.safetensors")))
            print(f"Continuing from {init_adapter}", flush=True)
            if "previous" not in results:
                print("Measuring the previous fine-tune on held-out data", flush=True)
                results["previous"] = measure(model)
                save_results()
            FastLanguageModel.for_training(model)
        rows = read_jsonl(train_path)
        texts = [tok.apply_chat_template(r["messages"], tokenize=False, enable_thinking=False) for r in rows]
        texts = [t for t in texts if len(tok(t, add_special_tokens=False)["input_ids"]) <= args.max_len]
        print(f"{len(texts)} of {len(rows)} examples fit in {args.max_len} tokens", flush=True)
        split = Dataset.from_dict({"text": texts}).train_test_split(test_size=0.03, seed=42)
        tok.padding_side = "right"
        trainer = SFTTrainer(
            model=model, tokenizer=tok, train_dataset=split["train"], eval_dataset=split["test"],
            args=SFTConfig(dataset_text_field="text", per_device_train_batch_size=2, gradient_accumulation_steps=8,
                           num_train_epochs=args.epochs, learning_rate=args.lr, warmup_ratio=0.05, lr_scheduler_type="cosine",
                           weight_decay=0.01, optim="adamw_8bit", logging_steps=10, seed=42, report_to="none",
                           output_dir=str(OUT / "checkpoints"), save_strategy="steps", save_steps=50, save_total_limit=2),
        )
        # Learn only the assistant replies, not the prompts.
        trainer = train_on_responses_only(trainer, instruction_part="<|im_start|>user\n", response_part="<|im_start|>assistant\n")
        stats = trainer.train(resume_from_checkpoint=bool(glob.glob(str(OUT / "checkpoints" / "checkpoint-*"))))
        results["training"] = {"data": train_path.name, "continued_from": str(init_adapter or ""),
                               "examples": len(split["train"]), "epochs": args.epochs, "train_loss": round(stats.training_loss, 4),
                               "held_out_loss": round(trainer.evaluate()["eval_loss"], 4)}
        model.save_pretrained(str(OUT / "lora_adapter"))
        tok.save_pretrained(str(OUT / "lora_adapter"))
        save_results()

    if "fine_tuned" not in results:
        print("Measuring the fine-tuned model on held-out data", flush=True)
        results["fine_tuned"] = measure(model)
    results["recommendation"] = recommendation(results)
    save_results()
    print(json.dumps(results, indent=2), flush=True)

    target = OUT / f"{args.name}.{args.quant.upper()}.gguf"
    if not target.exists():
        print("Exporting GGUF (compiles llama.cpp the first time: 10-20 minutes)", flush=True)
        model.save_pretrained_gguf(args.name, tok, quantization_method=args.quant)
        found = glob.glob(f"{args.name}*/**/*.gguf", recursive=True) + glob.glob(f"{args.name}*.gguf")
        quantised = [f for f in found if args.quant.lower() in os.path.basename(f).lower()]
        # Unsloth may also leave an unquantised F16 file; never ship that one by mistake.
        shutil.move((quantised or sorted(found, key=os.path.getsize))[0], target)
    print(f"Done: {target} ({target.stat().st_size / 1e9:.2f} GB)", flush=True)


if __name__ == "__main__":
    main()
