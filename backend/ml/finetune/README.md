# Fine-tuning the local language model (Qwen3-4B)

The app runs two local language models through [Ollama](https://ollama.com) on the CPU:

| Task (`app/services/llm.py`) | Model | How it is adapted |
| --- | --- | --- |
| CV analysis, interview questions, government questions (with research sources as RAG), follow-up questions, answer evaluation and feedback | **Qwen3-4B** (`OLLAMA_MAIN_MODEL`) | QLoRA fine-tune with this folder |
| Study-material topic grouping, report summaries | **Gemma 3 4B** (`OLLAMA_LIGHT_MODEL`) | Not fine-tuned (see "Gemma" below) |
| Current affairs and role research | Qwen3-4B | RAG over the day's news (RSS feeds) and curated sources; the skill of writing questions from dated reports and judging answers against them is fine-tuned ("Current affairs" below) |
| Speech recognition | Whisper small (faster-whisper) | Separate model, not fine-tuned |

Qwen3-8B was the first choice, but on this project's target hardware (no NVIDIA GPU, 12 GB RAM) the
4B model already takes 20-60 s per call, so 4B is fine-tuned instead. The pipeline below works for
8B unchanged (change `BASE` in notebook 2), if a GPU server is available.

## Pipeline: one click on Colab

1. Open [`notebooks/finetune_qwen3.ipynb`](notebooks/finetune_qwen3.ipynb) in Google Colab
   (File > Open notebook > GitHub, paste the repository URL).
2. Runtime > Change runtime type > **T4 GPU**, then **Runtime > Run all**. Allow Google Drive access.
3. Wait about 3-4 hours. Progress is saved to `MyDrive/interviewai_finetune`; if Colab disconnects,
   run all cells again and it continues. `QUICK_TEST = True` checks the whole setup in ~30 minutes first.
   When the app's prompts have changed since the last run in that folder (the notebook keeps a fingerprint of the
   code that writes them), the old `data/` and `out/` are moved to `interviewai_finetune/previous/<date>/` and the
   whole pipeline runs again; delete that folder yourself to free Drive space.
4. Download `interviewai-qwen3-4b.Q4_K_M.gguf` (about 2.5 GB) from that Drive folder.
5. On your PC, with Ollama running, from `backend/`:
   `..\.venv\Scripts\python.exe ml\finetune\install_ollama_model.py <path-to-gguf>`
6. Set `OLLAMA_MAIN_MODEL=interviewai-qwen3-4b` in `.env` and restart the API. Settings > AI engine
   then shows "(fine-tuned for InterviewAI)". To undo, set it back to `qwen3:4b`.

**On Kaggle**, when Colab answers "Cannot connect to GPU backend" (its free usage limit):

1. Kaggle > Create > New Notebook > File > Import Notebook, and give it the same notebook.
2. Settings: Accelerator **GPU T4 x2**, **Internet on** (both need a phone-verified Kaggle account).
3. Run all cells in the editor: that is a **quick test** (`QUICK_TEST = None` means a test in Kaggle's editor) of about
   an hour, which checks installs, the teacher, training and the GGUF export on Kaggle's machine.
4. **Save Version > Save & Run All (Commit)**: the full run, in the background with the browser closed, about 4-5
   hours of Kaggle's 12-hour limit. Kaggle starts every run empty, so it is always the whole pipeline (with the
   current-affairs data), never an update of a model on Google Drive.
5. Download the `.gguf` from that version's **Output** tab and install it as in steps 5-6 above.

One of the two T4s is used, as on Colab (`CUDA_VISIBLE_DEVICES=0`).

The notebook clones this repository and runs these scripts, each in its own environment so the
app's, vLLM's and Unsloth's pinned packages never clash. They can also be run by hand from `backend/`:

| Step | Script | Where |
| --- | --- | --- |
| Public datasets (SciEntsBank, ResumeAtlas, Wikipedia syllabus topics) | `ml/fetch_data.py` | CPU |
| Training prompts captured from the app's own code; held-out sets; baselines | `ml/finetune/build_datasets.py requests` | CPU |
| Teacher drafts with Qwen3-14B (vLLM, falls back to Transformers; resumable) | `ml/finetune/teacher.py` | GPU |
| Keep only drafts that pass the app's own validators | `ml/finetune/build_datasets.py assemble` | CPU |
| QLoRA training, base vs fine-tuned evaluation, GGUF export (resumable) | `ml/finetune/train_qwen.py` | GPU |
| Install into Ollama with the base model's chat template | `ml/finetune/install_ollama_model.py` | PC |
| Compare models through Ollama exactly as the app calls them | `ml/finetune/evaluate_ollama.py` | PC |

Generated files go to `ml/finetune/data/` and `ml/finetune/out/` (git-ignored). The Wikipedia
download needs `HTTP_CONTACT` (Wikimedia rejects automated requests without a contact). If
`notebooks/*.py` is edited, regenerate the notebook with `python ml/finetune/to_ipynb.py`.

## Where the training targets come from

The prompts are captured from the real service functions (with `complete_json` replaced by a
recorder), so the model is trained on exactly what the app sends. Targets:

| Task | Examples | Target source |
| --- | --- | --- |
| `evaluation` (score all six criteria) | ~1,300 | **Scores from SciEntsBank's human labels**, via the app's own label-to-rubric mapping (`assessment.model_scores`); comments written by the teacher, told the human label so they agree with it |
| `feedback` (wording when the trained classifier scored) | ~1,300 | Teacher comments, as above |
| `follow_up` | ~1,200 | Whether a follow-up is needed: **SciEntsBank label** (correct answers get `null`); the wording: teacher |
| `questions`, `government_questions` | ~500 | Teacher drafts kept only if every question passes the app's checks (length, duplicates, citations to real labels). About 240 role-based setups (every role, category and difficulty; half with research sources as RAG) and 264 syllabus-based ones: study material built from Wikipedia articles on standard CS and Pakistan Affairs / public-administration / economics syllabus topics (99 topics, 11 subjects), with excerpts chosen by the app's own retrieval; syllabus-only questions must cite an `[M#]` excerpt |
| Panel `questions`, `government_questions` | ~1,000 | Panel interviews (`services/panel.py`): every role x every member of its panel (chairman, subject specialist, Pakistan & current affairs member, psychologist; or hiring manager, technical lead, HR partner), 12 rounds, each block written in the member's voice after the questions already asked; the current-affairs member writes from today's reports in most setups. Kept only if every question passes the app's checks and repeats nothing already asked |
| Panel cross-questions (`follow_up`) | ~600 | The subject specialist pressing on real SciEntsBank answers: incomplete or wrong answers must get a new, single question; correct ones may get null (the member moves on) |
| `cv_analysis` | ~300 | Teacher drafts on ResumeAtlas CVs; a finding or matched requirement is kept only if its evidence is a verbatim CV quote that the embedding check says actually supports the claim |

Every example is tagged with its `source` (`scientsbank-label`, `scientsbank-label+teacher`, `teacher`).
Teacher-written text is generated data, not human-written; the report and this card say so.

Limits of the data: ResumeAtlas CVs are lower-cased without punctuation, unlike real uploads;
Wikipedia extracts (about 1,200 characters per topic, CC BY-SA 4.0, source URL kept per record) stand in
for a candidate's notes, which are usually shorter and less formal.

## Evaluation

`build_datasets.py requests` also writes held-out sets from SciEntsBank's *unseen questions* split
(never used for training) and scores the app's existing trained models on them (`baselines.json`):

| Held-out measure | Trained classifier (current default) |
| --- | --- |
| Answer verdict (correct / partial / wrong), macro-F1, 240 answers | 0.443 |
| Content-criteria score error (mean absolute, 0-100) | 18.4 |
| Follow-up needed? accuracy, 200 answers | 0.700 |

Base Qwen3-4B, measured on this laptop through Ollama exactly as the app calls it
(`evaluate_ollama.py --limit 20`; 20 rows is a small sample, so treat it as indicative):

| Same 20 + 20 held-out rows | Base Qwen3-4B | Trained models |
| --- | --- | --- |
| Content-criteria score error (MAE) | 36.5 | 20.9 |
| Answer verdict macro-F1 | 0.303 | 0.270 |
| Follow-up needed? accuracy | 0.60 | 0.75 |
| Time per call (CPU) | 15.8 s | under 0.1 s |

The base model's scores are far less calibrated than the classifier's, which is why `ANSWER_SCORER`
defaults to `model`. The fine-tune trains Qwen on the human-label-derived scores to close that gap.

Notebook 2 measures base Qwen3-4B and the fine-tuned model on the same rows and writes `results.json`
with a recommendation. `ANSWER_SCORER=llm` should be set only if the fine-tuned model beats the
classifier; otherwise the classifier keeps scoring and the fine-tuned model writes the feedback.
On the PC, `python ml/finetune/evaluate_ollama.py --model <name> --limit 40` repeats the check through
Ollama exactly as the app calls it (JSON schema, sampling), for the base and the fine-tuned model.

### Results of the run (2026-12-09, Colab T4)

The teacher drafted all 2,604 requests; 4,537 examples passed the app's checks (all fit in 4,096 tokens)
and 4,400 were used for one epoch of QLoRA (rank 16), the rest held out for loss; the final logged
training loss was about 0.37. Measured by `train_qwen.py` on the held-out sets (240 answers, 200
follow-up decisions; training-format prompts, greedy decoding):

| Held-out measure | Trained classifier | Base Qwen3-4B | Fine-tuned Qwen3-4B |
| --- | --- | --- | --- |
| Answer verdict macro-F1 | 0.455 | 0.571 | **0.605** |
| Content-criteria score error (MAE, lower is better) | 18.6 | 19.8 | **14.7** |
| Follow-up needed? accuracy | **0.79** | 0.57 | 0.57 |

Repeated on the laptop with the exported `Q4_K_M` GGUF through Ollama, exactly as the app calls it
(`evaluate_ollama.py --limit 60`, first 60 + 60 held-out rows, CPU):

| Same 60 + 60 rows | Fine-tuned Qwen3-4B (Ollama) | Trained models |
| --- | --- | --- |
| Content-criteria score error (MAE) | **16.9** | 19.2 |
| Answer verdict macro-F1 | **0.586** | 0.515 |
| Follow-up needed? accuracy | 0.633 | **0.80** |
| Time per call (CPU) | 12.5 s | under 0.1 s |

Decision: the fine-tuned model scores answers better than the classifier in both measurements, so this
installation uses `OLLAMA_MAIN_MODEL=interviewai-qwen3-4b` and `ANSWER_SCORER=llm`. It is no better than
the base model at deciding whether a follow-up is needed, so that decision stays with the trained
follow-up model (the app already uses it whenever a question has key points). An earlier 20-row check on
the laptop favoured the classifier (MAE 14.9 vs 17.6); 20 rows is too few to decide, which is why the
60-row run was made. All of these are school-science answers, not interview answers.

## Current affairs (update of the fine-tune)

Government interviews ask one or two questions (most of a Current Affairs interview) about recent Pakistan news, which
the app reads from publishers' RSS feeds at run time (`app/services/news.py`). The model is taught the **skill**, not the
news: write a question from the dated reports it is given, cite the report and use only its facts, and judge an answer
against the reported facts. News goes stale in days; the skill does not, and the feeds supply fresh facts every time.

**Data** (`build_datasets.py news-requests`, about 2 minutes on a CPU):

| Part | Count | Source of the target |
| --- | --- | --- |
| Dated reports | ~190 that fit an interview area (of ~290) | Wikipedia's "YEAR in Pakistan" event lists (CC BY-SA 4.0), each event with the headline, publisher, date and link of the report it cites, plus the day's items from the app's own feeds; filtered by the same story filter and interview-fit test as the app. 15% of reports (by link) are held out and never appear in a training prompt |
| Question-writing setups | 240 | A government role, category and difficulty with 3-5 reports as research, as the app sends them; "exactly N" news questions asked for. Teacher drafts are kept only if the app's own `_from_llm` accepts exactly N news questions that cite a report and discuss it |
| Answer sets | ~160 training + ~30 held out, four answers each | The teacher writes a correct, a partial, a contradicting and an off-topic answer to the app's template question, with feedback. The label is the kind of answer asked for (synthetic, tagged `teacher-synthetic-label`), checked against the report (the correct and contradicting answers must discuss it, the off-topic one must not); scores come from the app's own label-to-rubric mapping, as for SciEntsBank |

**Update run** (Colab, about 2 hours): open the notebook as before; with `UPDATE = True` (the default) and the previous
run's files still in `MyDrive/interviewai_finetune`, it drafts only the new requests, assembles them with a replay of
1,200 examples from the previous `train.jsonl` (in their original task shares; prompts refreshed to today's wording), and
continues training from the previous adapter (`--init-adapter`, learning rate 5e-5). Results go to `out/update/`:
`results.json` compares the previous fine-tune (`previous`) with the update (`fine_tuned`) on the old held-out sets and on
held-out current-affairs answers (`news_evaluation`). Install `out/update/interviewai-qwen3-4b.Q4_K_M.gguf` with
`install_ollama_model.py` as before (same model name, so `.env` does not change). Without the previous run's files the
notebook runs the whole pipeline, which includes the current-affairs data.

**Measuring on the PC** (Ollama, exactly as the app calls it, on held-out reports):
`python ml/finetune/evaluate_ollama.py --model interviewai-qwen3-4b --news --limit 10` counts how often the model
writes exactly the number of news questions asked for, and how many of them say what was reported and when; with
`eval_news.jsonl` from a teacher run it also scores held-out current-affairs answers. Results are appended to
`data/ollama_news_results.json`.

Baseline before the update (2026-12-10, `interviewai-qwen3-4b` from the 2026-12-09 run, 10 setups on held-out reports,
about 70 seconds each on the PC):

| Measure | Result |
| --- | --- |
| Replied with at least one valid question | 9 of 10 |
| Wrote at least one question from the news reports | 8 of 10 |
| Wrote exactly the number of news questions asked for | 2 of 10 (usually too many: the app drops the extras and fills gaps with a template) |
| News questions that say what was reported and when | 16% |

The update teaches the last two; compare after installing it by running the same command (same setups, fixed seed).

## Gemma 3 4B

Topic grouping runs only when a document has no subject headings; its output is filtered to topics
that occur in the document. Report summaries receive only the report's own figures. Both worked
acceptably with the base model in testing, so they are not fine-tuned ("fine-tune if necessary",
"optional"). The notebook can fine-tune Gemma with `BASE = "unsloth/gemma-3-4b-it"`, but the response
markers in `train_on_responses_only` must then be changed to Gemma's
(`<start_of_turn>user\n` / `<start_of_turn>model\n`) and the data limited to the `topics`/`summary` tasks.

## Limits

- The notebook was run end to end on a Colab T4 on 2026-12-09 (about 3 hours of GPU time: teacher drafts 1.6 h; training, evaluation and GGUF export 1.4 h); library updates (vLLM, Unsloth, TRL) can change their APIs. Each step saves progress so a failed cell can be fixed and re-run.
- The teacher (Qwen3-14B) can be wrong. Validation removes unsupported CV claims and malformed questions, not subtle inaccuracies; read a sample of `train.jsonl` before training.
- SciEntsBank is school-science answers, not interview answers; held-out scores measure grading skill on short answers, not interview performance.
