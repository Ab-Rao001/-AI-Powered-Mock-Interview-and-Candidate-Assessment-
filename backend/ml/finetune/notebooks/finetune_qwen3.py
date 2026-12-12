# %% [markdown]
# # InterviewAI: fine-tune Qwen3-4B (one click)
#
# **Runtime > Change runtime type > T4 GPU**, then **Runtime > Run all**. Nothing to upload.
#
# This notebook clones the project from GitHub and runs the whole pipeline:
#
# 1. downloads the public datasets (SciEntsBank, ResumeAtlas, Wikipedia syllabus topics);
# 2. builds training prompts with the app's own code (`build_datasets.py requests`);
# 3. a larger teacher model, Qwen3-14B, drafts answers (`teacher.py`, about 1-2 h);
# 4. the app's own validators keep only correct drafts (`build_datasets.py assemble`);
# 5. QLoRA-trains Qwen3-4B, measures it against the base model and the app's trained classifier,
#    and exports `interviewai-qwen3-4b.Q4_K_M.gguf` (`train_qwen.py`, about 1-2 h).
#
# Everything is saved to Google Drive (`MyDrive/interviewai_finetune`). If Colab disconnects, run all
# cells again: finished stages are skipped and unfinished ones resume.
#
# **When the app's prompts change** (new tasks, roles or panel interviews), the training data in this Drive folder is
# out of date: the notebook notices (a fingerprint of the code that writes the prompts), moves the previous run's
# `data/` and `out/` to `interviewai_finetune/previous/<date>/` (nothing is deleted; remove that folder yourself
# to free Drive space) and runs the whole pipeline again.
#
# **Current-affairs update** (`UPDATE = True`, about 2 hours): only for a fine-tune made before the current-affairs
# data existed. The new current-affairs data is drafted and trained, continuing from that model with a replay of its
# old data. The model learns the skill (questions from the dated reports it is given, answers judged against the
# reported facts), not the news itself: the app reads fresh news at run time.
#
# **On Kaggle** (when Colab gives no GPU): *Settings > Accelerator > GPU T4 x2* and *Internet on* (both need a
# phone-verified account). Running cells in the editor makes a **quick test** (about an hour); **Save Version > Save &
# Run All** then makes the full run in the background, without the browser (about 4-5 hours of the 12-hour limit).
# Kaggle starts each run empty, so this is always the whole pipeline; download the model from the version's
# **Output** tab. One of the two T4s is used, as on Colab.
#
# At the end, download the `.gguf` file and on your PC run
# `python ml/finetune/install_ollama_model.py <path-to-gguf>` (see `backend/ml/finetune/README.md`).

# %%
REPO = "https://github.com/Ab-Rao001/-AI-Powered-Mock-Interview-and-Candidate-Assessment-.git"
BRANCH = "main"
TEACHER = "Qwen/Qwen3-14B-AWQ"     # "Qwen/Qwen3-8B-AWQ" is about twice as fast, slightly weaker
QUICK_TEST = None                  # True: 40 teacher drafts and a short evaluation, to check the setup first;
                                   # None: a quick test only in Kaggle's editor, the full run everywhere else
UPDATE = False                     # True: only add current-affairs training to an older fine-tune in this Drive folder

# %%
import glob
import hashlib
import os
import shutil
import subprocess
import sys
import time

IN_COLAB = "google.colab" in sys.modules
KAGGLE_RUN = os.environ.get("KAGGLE_KERNEL_RUN_TYPE", "")  # "Interactive" in Kaggle's editor, "Batch" under Save & Run All
if QUICK_TEST is None:
    QUICK_TEST = KAGGLE_RUN == "Interactive"
if IN_COLAB:
    from google.colab import drive
    drive.mount("/content/drive")
    WORK = "/content/drive/MyDrive/interviewai_finetune"
elif os.path.isdir("/kaggle/working"):
    WORK = "/kaggle/working/interviewai_finetune"
else:
    WORK = os.path.abspath("interviewai_finetune")
os.makedirs(WORK, exist_ok=True)
CODE = os.path.join(WORK, "repo")
BACKEND = os.path.join(CODE, "backend")
FT = os.path.join(BACKEND, "ml", "finetune")
ENV = {**os.environ, "ML_ENABLED": "true", "OLLAMA_URL": "", "WHISPER_ENABLED": "false",
       "HTTP_CONTACT": REPO.removesuffix(".git"), "TEACHER": TEACHER, "PYTHONUNBUFFERED": "1"}
if KAGGLE_RUN:
    # Kaggle's T4 x2: use one T4, exactly as on Colab (the teacher and Unsloth were checked on a single T4).
    ENV["CUDA_VISIBLE_DEVICES"] = "0"


def run(*cmd, cwd=BACKEND):
    """Run a command, streaming its output; stop the notebook if it fails."""
    print("$", " ".join(cmd), flush=True)
    process = subprocess.Popen(cmd, cwd=cwd, env=ENV, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    for line in process.stdout:
        print(line, end="")
    if process.wait() != 0:
        raise RuntimeError(f"Command failed ({process.returncode}): {' '.join(cmd)}")


def venv(name, *packages, requirements=None):
    """A separate environment per stage, so the app's, vLLM's and Unsloth's pinned packages never clash."""
    path = f"/content/{name}" if IN_COLAB else os.path.join("/tmp", name)
    python = os.path.join(path, "bin", "python")
    if not os.path.exists(python):
        # virtualenv bundles pip (Colab's python -m venv can lack ensurepip)
        run(sys.executable, "-m", "pip", "install", "-q", "virtualenv", cwd="/")
        run(sys.executable, "-m", "virtualenv", "-q", path, cwd="/")
        if requirements:
            run(python, "-m", "pip", "install", "-q", "-r", requirements, cwd="/")
        if packages:
            run(python, "-m", "pip", "install", "-q", *packages, cwd="/")
    return python


if os.path.isdir(os.path.join(CODE, ".git")):
    run("git", "pull", "--ff-only", cwd=CODE)
else:
    run("git", "clone", "--depth", "1", "--branch", BRANCH, REPO, CODE, cwd=WORK)
print("GPU:", subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader"],
                             capture_output=True, text=True).stdout.strip() or "none (select a GPU runtime)")
for place in sorted({WORK, "/tmp"}):
    print(f"Free disk at {place}: {shutil.disk_usage(place).free / 1e9:.0f} GB")
print("Run:", "QUICK TEST (40 drafts, short evaluation)" if QUICK_TEST else "full")
DATA_DIR = os.path.join(FT, "data")
STAMP_FILE = os.path.join(DATA_DIR, "prompt_sources.sha256")


def prompt_sources_stamp() -> str:
    """Fingerprint of the code that writes the training prompts (the dataset builder and the app's services and data)."""
    digest = hashlib.sha256()
    files = [os.path.join(FT, "build_datasets.py")] + sorted(glob.glob(os.path.join(BACKEND, "app", "services", "*.py"))) \
        + sorted(glob.glob(os.path.join(BACKEND, "app", "data", "*.py")))
    for path in files:
        digest.update(os.path.relpath(path, BACKEND).encode())
        with open(path, "rb") as handle:
            digest.update(handle.read())
    return digest.hexdigest()


STAMP = prompt_sources_stamp()
built_with = open(STAMP_FILE).read().strip() if os.path.exists(STAMP_FILE) else None
if not UPDATE and os.path.exists(os.path.join(DATA_DIR, "teacher_requests.jsonl")) and built_with != STAMP:
    # Old prompts and teacher drafts would be reused by id for different requests: start again, keeping the old run.
    archive = os.path.join(WORK, "previous", time.strftime("%Y%m%d-%H%M%S"))
    os.makedirs(archive, exist_ok=True)
    for name in ("data", "out"):
        if os.path.isdir(os.path.join(FT, name)):
            shutil.move(os.path.join(FT, name), os.path.join(archive, name))
    print("The app's prompts changed since the last run: the previous data and model were moved to", archive)
PREVIOUS = os.path.join(FT, "out", "lora_adapter", "adapter_model.safetensors")
MODE = "update" if UPDATE and os.path.exists(PREVIOUS) and os.path.exists(os.path.join(FT, "data", "train.jsonl")) else "full"
print("Mode:", MODE, "(continuing from the previous fine-tune)" if MODE == "update" else "(the whole pipeline)")

# %% [markdown]
# ## Current-affairs update (only when MODE is "update")
#
# Builds dated Pakistan reports (Wikipedia's "YEAR in Pakistan" with each event's cited report, plus today's news
# feeds), question-writing setups and four-answer sets; the teacher drafts them; the app's checks keep the good ones;
# then training continues from the previous adapter. The updated model is written to `out/update/`.

# %%
if MODE == "update":
    APP = venv("appenv", requirements=os.path.join(BACKEND, "requirements.txt"))
    if not os.path.exists(os.path.join(FT, "data", "news_requests.jsonl")):
        run(APP, "ml/finetune/build_datasets.py", "news-requests")
    TEACH = venv("vllmenv", "vllm", "transformers", "accelerate", "bitsandbytes")
    run(TEACH, "ml/finetune/teacher.py", "--requests", "ml/finetune/data/news_requests.jsonl",
        "--outputs", "ml/finetune/data/news_teacher_outputs.jsonl", *(["--limit", "40"] if QUICK_TEST else []))
    run(APP, "ml/finetune/build_datasets.py", "assemble", "--requests", "ml/finetune/data/news_requests.jsonl",
        "--teacher", "ml/finetune/data/news_teacher_outputs.jsonl", "--update")
    TRAIN = venv("unslothenv", "unsloth")
    run(TRAIN, "ml/finetune/train_qwen.py", "--train", "ml/finetune/data/train_update.jsonl",
        "--init-adapter", "ml/finetune/out/lora_adapter", "--out", "ml/finetune/out/update", "--lr", "5e-5",
        *(["--eval-limit", "40"] if QUICK_TEST else []))

# %% [markdown]
# ## 1-2. Datasets and training prompts (CPU, ~10 minutes)

# %%
APP = venv("appenv", requirements=os.path.join(BACKEND, "requirements.txt"))
data = os.path.join(FT, "data")
if MODE == "update":
    print("Skipped: this run updates the previous fine-tune.")
elif not os.path.exists(os.path.join(data, "teacher_requests.jsonl")):
    run(APP, "ml/fetch_data.py")
    run(APP, "ml/finetune/build_datasets.py", "requests")
    with open(STAMP_FILE, "w") as handle:
        handle.write(STAMP)
else:
    print("Training prompts already built.")

# %% [markdown]
# ## 3. Teacher drafts (GPU, ~1-2 hours; resumes after a disconnect)

# %%
if MODE == "full":
    TEACH = venv("vllmenv", "vllm", "transformers", "accelerate", "bitsandbytes")
    run(TEACH, "ml/finetune/teacher.py", *(["--limit", "40"] if QUICK_TEST else []))

# %% [markdown]
# ## 4. Keep only drafts that pass the app's checks

# %%
if MODE == "full":
    run(APP, "ml/finetune/build_datasets.py", "assemble")

# %% [markdown]
# ## 5. Train, evaluate, export (GPU, ~1-2 hours; resumes from checkpoints)

# %%
if MODE == "full":
    TRAIN = venv("unslothenv", "unsloth")
    run(TRAIN, "ml/finetune/train_qwen.py", *(["--eval-limit", "40"] if QUICK_TEST else []))

# %% [markdown]
# ## Results and download

# %%
import json

out = os.path.join(FT, "out", "update") if MODE == "update" else os.path.join(FT, "out")
print(json.dumps(json.load(open(os.path.join(out, "results.json"))), indent=2))
gguf = os.path.join(out, "interviewai-qwen3-4b.Q4_K_M.gguf")
print(f"\nModel: {gguf} ({os.path.getsize(gguf) / 1e9:.2f} GB)")
if IN_COLAB:
    print("Download it from Google Drive: MyDrive > interviewai_finetune > repo > backend > ml > finetune > "
          + ("out > update" if MODE == "update" else "out"))
elif KAGGLE_RUN:
    print("Download it from this version's Output tab: interviewai_finetune/repo/backend/ml/finetune/"
          + ("out/update/" if MODE == "update" else "out/") + os.path.basename(gguf))
if QUICK_TEST:
    print("This was a QUICK TEST: the model above is not for use. Make the full run next.")
