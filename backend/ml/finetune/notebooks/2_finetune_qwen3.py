# %% [markdown]
# # InterviewAI fine-tuning, step 3 of 4: QLoRA fine-tune of Qwen3-4B
#
# Fine-tunes `Qwen3-4B` (the model the app runs locally through Ollama) on `train.jsonl`, built on
# your PC by `build_datasets.py assemble`. One adapter covers all Qwen tasks: answer evaluation,
# feedback wording, follow-up questions, interview questions (technical and government) and CV analysis.
#
# The notebook measures the **base** and the **fine-tuned** model on held-out data the training never
# saw (SciEntsBank unseen questions) and compares both with the app's trained classifier. Use the
# fine-tuned model for answer scoring only if it beats the classifier there.
#
# **Upload** (from `backend/ml/finetune/data/`): `train.jsonl`, `eval_evaluation.jsonl`,
# `eval_follow_up.jsonl`, `baselines.json`.
#
# **Runtime:** GPU (Colab T4, or Kaggle T4). About 1 to 2 hours including the GGUF export. Checkpoints
# are saved (to Google Drive on Colab); if the session disconnects, run all cells again to resume.
#
# **Result:** `interviewai-qwen3-4b.Q4_K_M.gguf` (about 2.5 GB) and `results.json`. Step 4 installs
# the GGUF into Ollama on your PC.

# %%
BASE = "unsloth/Qwen3-4B"        # same weights as Ollama's qwen3:4b
OUT_NAME = "interviewai-qwen3-4b"
MAX_LEN = 4096
EPOCHS = 1
LORA_RANK = 16
LEARNING_RATE = 1e-4
EVAL_LIMIT = None                # e.g. 80 for a quick run
GGUF_QUANT = "q4_k_m"            # the same quantisation Ollama uses for qwen3:4b

# %%
import glob
import json
import os
import re
import shutil
import subprocess
import sys

IN_COLAB = "google.colab" in sys.modules
if IN_COLAB:
    from google.colab import drive
    drive.mount("/content/drive")
    WORK = "/content/drive/MyDrive/interviewai_finetune"
elif os.path.isdir("/kaggle/working"):
    WORK = "/kaggle/working"
else:
    WORK = os.path.abspath("interviewai_finetune")
os.makedirs(WORK, exist_ok=True)
os.chdir(WORK)

NEEDED = ["train.jsonl", "eval_evaluation.jsonl", "eval_follow_up.jsonl", "baselines.json"]
for name in NEEDED:
    if not os.path.exists(name):
        found = glob.glob(f"/kaggle/input/**/{name}", recursive=True)
        if found:
            shutil.copy(found[0], name)
missing = [n for n in NEEDED if not os.path.exists(n)]
if missing and IN_COLAB:
    from google.colab import files
    print("Upload:", ", ".join(missing))
    for name, data in files.upload().items():
        open(name, "wb").write(data)
assert all(os.path.exists(n) for n in NEEDED), f"missing files in {WORK}"


def read_jsonl(path):
    return [json.loads(line) for line in open(path, encoding="utf-8") if line.strip()]


subprocess.run([sys.executable, "-m", "pip", "install", "-q", "unsloth"], check=True)

# %% [markdown]
# ## Metrics (the same definitions as `build_datasets.py`)

# %%
CONTENT = ["relevance", "accuracy", "completeness", "subject_knowledge"]


def parse_json(text):
    text = re.sub(r"<think>.*?</think>", "", text or "", flags=re.S).strip()
    if text.startswith("```"):
        text = text.strip("`").removeprefix("json").strip()
    try:
        return json.loads(text)
    except ValueError:
        start, end = text.find("{"), text.rfind("}")
        if start == -1 or end <= start:
            return None
        try:
            return json.loads(text[start:end + 1])
        except ValueError:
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
    per_class = {}
    for cls in ("correct", "partial", "wrong"):
        tp = sum(verdict(p) == cls and gold_verdict(l) == cls for _, p, l in parsed)
        fp = sum(verdict(p) == cls and gold_verdict(l) != cls for _, p, l in parsed)
        fn = sum(verdict(p) != cls and gold_verdict(l) == cls for _, p, l in parsed)
        per_class[cls] = 2 * tp / (2 * tp + fp + fn) if tp else 0.0
    return {"n": len(items), "parsed": len(parsed), "content_mae": round(mae, 1),
            "verdict_accuracy": round(sum(verdict(p) == gold_verdict(l) for _, p, l in parsed) / len(parsed), 3),
            "verdict_macro_f1": round(sum(per_class.values()) / 3, 3)}


def decision_accuracy(items):
    parsed = [(g, p) for g, p in items if p is not None]
    if not parsed:
        return {"n": len(items), "parsed": 0}
    tp = sum(g and p for g, p in parsed)
    fp = sum(p and not g for g, p in parsed)
    fn = sum(g and not p for g, p in parsed)
    return {"n": len(items), "parsed": len(parsed), "accuracy": round(sum(g == p for g, p in parsed) / len(parsed), 3),
            "f1_needs_follow_up": round(2 * tp / (2 * tp + fp + fn), 3) if tp else 0.0}


eval_rows = read_jsonl("eval_evaluation.jsonl")[:EVAL_LIMIT]
follow_rows = read_jsonl("eval_follow_up.jsonl")[:EVAL_LIMIT]
baselines = json.load(open("baselines.json"))["trained_classifier_on_held_out"]
results = json.load(open("results.json")) if os.path.exists("results.json") else {"trained_classifier": baselines}

# %% [markdown]
# ## Load Qwen3-4B (4-bit) and measure the base model

# %%
import torch
from unsloth import FastLanguageModel

model, tok = FastLanguageModel.from_pretrained(BASE, max_seq_length=MAX_LEN, load_in_4bit=True)


def generate(model, rows, max_new_tokens, batch_size=8):
    FastLanguageModel.for_inference(model)
    tok.padding_side = "left"
    outputs = []
    for start in range(0, len(rows), batch_size):
        batch = rows[start:start + batch_size]
        texts = [tok.apply_chat_template(r["messages"], tokenize=False, add_generation_prompt=True, enable_thinking=False) for r in batch]
        enc = tok(texts, return_tensors="pt", padding=True, add_special_tokens=False).to("cuda")
        with torch.no_grad():
            out = model.generate(**enc, max_new_tokens=max_new_tokens, do_sample=False, repetition_penalty=1.05,
                                 pad_token_id=tok.pad_token_id)
        outputs += [tok.decode(o[enc["input_ids"].shape[1]:], skip_special_tokens=True) for o in out]
    return outputs


def measure(model):
    evaluation = [parse_json(t) for t in generate(model, eval_rows, 450)]
    follow = [parse_json(t) for t in generate(model, follow_rows, 120)]
    decisions = [None if not isinstance(f, dict) else bool(str(f.get("follow_up") or "").strip()) and len(str(f.get("follow_up"))) > 8
                 for f in follow]
    return {
        "evaluation": score_predictions([(r["gold"], p, r["label"]) for r, p in zip(eval_rows, evaluation)]),
        "follow_up": decision_accuracy([(r["needs_follow_up"], d) for r, d in zip(follow_rows, decisions)]),
    }


if "base" not in results:
    results["base"] = measure(model)
    json.dump(results, open("results.json", "w"), indent=2)
print(json.dumps(results, indent=2))

# %% [markdown]
# ## Train the LoRA adapter

# %%
from datasets import Dataset
from trl import SFTConfig, SFTTrainer
from unsloth.chat_templates import train_on_responses_only

model = FastLanguageModel.get_peft_model(
    model, r=LORA_RANK, lora_alpha=LORA_RANK, lora_dropout=0, bias="none", random_state=42,
    target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"],
    use_gradient_checkpointing="unsloth",
)
train_rows = read_jsonl("train.jsonl")
texts = [tok.apply_chat_template(r["messages"], tokenize=False, enable_thinking=False) for r in train_rows]
texts = [t for t in texts if len(tok(t, add_special_tokens=False)["input_ids"]) <= MAX_LEN]
print(f"{len(texts)} of {len(train_rows)} examples fit in {MAX_LEN} tokens")
split = Dataset.from_dict({"text": texts}).train_test_split(test_size=0.03, seed=42)

tok.padding_side = "right"
trainer = SFTTrainer(
    model=model, tokenizer=tok, train_dataset=split["train"], eval_dataset=split["test"],
    args=SFTConfig(
        dataset_text_field="text", per_device_train_batch_size=2, gradient_accumulation_steps=8,
        num_train_epochs=EPOCHS, learning_rate=LEARNING_RATE, warmup_ratio=0.05, lr_scheduler_type="cosine",
        weight_decay=0.01, optim="adamw_8bit", logging_steps=10, seed=42, report_to="none",
        output_dir="checkpoints", save_strategy="steps", save_steps=50, save_total_limit=2,
    ),
)
# Learn only the assistant replies, not the prompts.
trainer = train_on_responses_only(trainer, instruction_part="<|im_start|>user\n", response_part="<|im_start|>assistant\n")
resume = bool(glob.glob("checkpoints/checkpoint-*"))
stats = trainer.train(resume_from_checkpoint=resume)
results["training"] = {"examples": len(split["train"]), "epochs": EPOCHS, "train_loss": round(stats.training_loss, 4),
                       "held_out_loss": round(trainer.evaluate()["eval_loss"], 4)}
model.save_pretrained("lora_adapter")
tok.save_pretrained("lora_adapter")
json.dump(results, open("results.json", "w"), indent=2)

# %% [markdown]
# ## Measure the fine-tuned model

# %%
results["fine_tuned"] = measure(model)
classifier, tuned = results["trained_classifier"]["evaluation"], results["fine_tuned"]["evaluation"]
results["recommendation"] = (
    "Use ANSWER_SCORER=llm: the fine-tuned model beat the trained classifier on held-out answers."
    if tuned.get("parsed") and tuned["verdict_macro_f1"] > classifier["verdict_macro_f1"] and tuned["content_mae"] < classifier["content_mae"]
    else "Keep ANSWER_SCORER=model (trained classifier scores, fine-tuned model writes the feedback): it did not beat the classifier."
)
json.dump(results, open("results.json", "w"), indent=2)
print(json.dumps(results, indent=2))

# %% [markdown]
# ## Export GGUF for Ollama
# Merges the adapter into the base weights and quantises to Q4_K_M (this compiles llama.cpp: ~10-20 minutes).

# %%
model.save_pretrained_gguf(OUT_NAME, tok, quantization_method=GGUF_QUANT)
gguf = sorted(glob.glob(f"{OUT_NAME}*/**/*.gguf", recursive=True) + glob.glob(f"{OUT_NAME}*.gguf"), key=os.path.getsize)[-1]
target = f"{OUT_NAME}.{GGUF_QUANT.upper()}.gguf"
if os.path.abspath(gguf) != os.path.abspath(target):
    shutil.move(gguf, target)
print(target, f"{os.path.getsize(target) / 1e9:.2f} GB")
if IN_COLAB:
    from google.colab import files
    files.download("results.json")
    print(f"Download {target} from Google Drive > MyDrive > interviewai_finetune (large files download more reliably there).")
else:
    print(f"Download {target} and results.json from the Output panel.")
