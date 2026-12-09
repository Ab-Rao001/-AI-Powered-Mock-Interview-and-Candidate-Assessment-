# %% [markdown]
# # InterviewAI fine-tuning, step 2 of 4: teacher drafts
#
# A larger Qwen3 model (the *teacher*) drafts answers for the prompts in `teacher_requests.jsonl`,
# which you built on your PC with `python ml/finetune/build_datasets.py requests`. Back on the PC,
# `build_datasets.py assemble` keeps only drafts that pass the app's own checks, and adds the human
# labels from SciEntsBank where they exist.
#
# **Runtime:** GPU. Colab: *Runtime > Change runtime type > T4 GPU*. Kaggle: *Accelerator > GPU T4 x2*,
# and add `teacher_requests.jsonl` as a dataset.
#
# **Time:** about 1 to 2 hours on one T4 for ~2,300 requests. Progress is saved after every batch (to
# Google Drive on Colab), so if the session disconnects, run all cells again and it continues.
#
# **Result:** `teacher_outputs.jsonl`. Download it to `backend/ml/finetune/data/`.

# %%
TEACHER = "Qwen/Qwen3-14B-AWQ"           # "Qwen/Qwen3-8B-AWQ" is about twice as fast, slightly weaker
TEACHER_HF = "unsloth/Qwen3-14B-unsloth-bnb-4bit"  # used only if ENGINE = "hf"
ENGINE = "vllm"                          # "vllm" (fast, batched); "hf" if vLLM fails to install
REQUESTS = "teacher_requests.jsonl"
OUTPUTS = "teacher_outputs.jsonl"
BATCH = 64                               # requests per saved batch (vLLM); HF uses HF_BATCH
HF_BATCH = 8

# %%
import glob
import json
import os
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

if not os.path.exists(REQUESTS):
    found = glob.glob(f"/kaggle/input/**/{REQUESTS}", recursive=True)
    if found:
        shutil.copy(found[0], REQUESTS)
    elif IN_COLAB:
        from google.colab import files
        print(f"Upload {REQUESTS} (from backend/ml/finetune/data/)")
        for name, data in files.upload().items():
            open(REQUESTS, "wb").write(data)
assert os.path.exists(REQUESTS), f"{REQUESTS} not found in {WORK}"

requests = [json.loads(line) for line in open(REQUESTS, encoding="utf-8") if line.strip()]
done = set()
if os.path.exists(OUTPUTS):
    done = {json.loads(line)["id"] for line in open(OUTPUTS, encoding="utf-8") if line.strip()}
todo = [r for r in requests if r["id"] not in done]
todo.sort(key=lambda r: r["teacher"].get("max_tokens", 800))  # similar lengths batch well
print(f"{len(requests)} requests, {len(done)} already drafted, {len(todo)} to go")


def pip(*packages):
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", *packages], check=True)


def messages(request):
    t = request["teacher"]
    return [{"role": "system", "content": t["system"]}, {"role": "user", "content": t["user"]}]


def save(batch, texts):
    with open(OUTPUTS, "a", encoding="utf-8") as handle:
        for request, text in zip(batch, texts):
            handle.write(json.dumps({"id": request["id"], "kind": request["kind"], "output": text}, ensure_ascii=False) + "\n")


# %% [markdown]
# ## Draft with vLLM (default)
# JSON output is constrained to each task's schema when this vLLM version supports it.

# %%
if ENGINE == "vllm" and todo:
    pip("vllm")
    import torch
    from vllm import LLM, SamplingParams

    try:
        from vllm.sampling_params import StructuredOutputsParams as _Structured
        STRUCTURED = "structured_outputs"
    except ImportError:
        try:
            from vllm.sampling_params import GuidedDecodingParams as _Structured
            STRUCTURED = "guided_decoding"
        except ImportError:
            _Structured, STRUCTURED = None, None

    def sampling(request):
        t = request["teacher"]
        kwargs = dict(temperature=0.7, top_p=0.8, top_k=20, repetition_penalty=1.05, max_tokens=t.get("max_tokens", 800))
        if _Structured and t.get("schema"):
            kwargs[STRUCTURED] = _Structured(json=t["schema"])
        return SamplingParams(**kwargs)

    engine = LLM(model=TEACHER, dtype="half", max_model_len=6144, gpu_memory_utilization=0.92,
                 tensor_parallel_size=max(1, torch.cuda.device_count()))
    for start in range(0, len(todo), BATCH):
        batch = todo[start:start + BATCH]
        results = engine.chat([messages(r) for r in batch], sampling_params=[sampling(r) for r in batch],
                              chat_template_kwargs={"enable_thinking": False}, use_tqdm=False)
        save(batch, [res.outputs[0].text for res in results])
        print(f"{min(start + BATCH, len(todo))}/{len(todo)}", flush=True)

# %% [markdown]
# ## Draft with Transformers (fallback, slower)

# %%
if ENGINE == "hf" and todo:
    pip("transformers", "accelerate", "bitsandbytes")
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer

    tok = AutoTokenizer.from_pretrained(TEACHER_HF)
    tok.padding_side = "left"
    model = AutoModelForCausalLM.from_pretrained(TEACHER_HF, device_map="auto", torch_dtype=torch.float16)
    model.eval()
    for start in range(0, len(todo), HF_BATCH):
        batch = todo[start:start + HF_BATCH]
        texts = [tok.apply_chat_template(messages(r), tokenize=False, add_generation_prompt=True, enable_thinking=False) for r in batch]
        enc = tok(texts, return_tensors="pt", padding=True, add_special_tokens=False).to(model.device)
        with torch.no_grad():
            out = model.generate(**enc, max_new_tokens=max(r["teacher"].get("max_tokens", 800) for r in batch), do_sample=True,
                                 temperature=0.7, top_p=0.8, top_k=20, repetition_penalty=1.05, pad_token_id=tok.pad_token_id)
        save(batch, [tok.decode(o[enc["input_ids"].shape[1]:], skip_special_tokens=True) for o in out])
        print(f"{min(start + HF_BATCH, len(todo))}/{len(todo)}", flush=True)

# %% [markdown]
# ## Check and download

# %%
rows = [json.loads(line) for line in open(OUTPUTS, encoding="utf-8") if line.strip()]
ids = {r["id"] for r in rows}
print(f"{len(ids)} of {len(requests)} requests drafted; {len(requests) - len(ids)} missing")
for kind in sorted({r["kind"] for r in rows}):
    example = next(r for r in rows if r["kind"] == kind)
    print(f"\n--- {kind} ---\n{example['output'][:600]}")
if IN_COLAB:
    from google.colab import files
    files.download(OUTPUTS)
else:
    print(f"Download {os.path.join(WORK, OUTPUTS)} from the Output panel.")
