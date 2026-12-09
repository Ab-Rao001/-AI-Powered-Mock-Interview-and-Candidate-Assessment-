# Implementation status

## Project understanding

InterviewAI is a candidate-focused preparation system for technical and Pakistan-specific government interviews. A candidate registers with a personal email, manages a profile, uploads a CV and study material, selects a role, reviews role references, takes an interactive mock interview with adaptive follow-ups, and receives a scored report with PDF export and progress tracking. Scores are practice guidance about submitted answers only.

Stack: FastAPI + SQLAlchemy + Alembic (SQLite locally, PostgreSQL in Compose), React 19 + Vite + react-router, local trained models (fastembed/ONNX all-MiniLM-L6-v2 + scikit-learn, see `backend/ml/README.md`), optional Gemini/OpenAI LLM, optional Tavily search.

## Status by module

Legend: **Done** = implemented and covered by tests; **Partial** = works with stated limits; **Not implemented**.

| Module | Status | Notes |
| --- | --- | --- |
| A. Authentication and profile | Done | Registration (personal email), verification, login with lockout, reset, JWT with revocation on password change/reset (`token_version`), no account enumeration, uniform login timing, validated profile fields. Logout is client-side; tokens expire after 24 h. |
| B. Dashboard | Done | Stats, score trend, criterion focus areas, weakest topics, progress by role, upcoming and recent sessions. **Practice plan**: answers scoring below 60% enter a retry queue ordered by weakness and age (spaced repetition) and leave it once a retry scores 70%+; one-click retry sessions repeat the original question (also from the report), and the retry report shows the previous score and answer next to the new one; a recommended next session whose difficulty moves with recent results; weekly goal (3) and day streak; questions improved on retry. `GET /api/practice-plan`, `POST /api/interviews/retry`. |
| C. CV upload and analysis | Done | PDF/DOCX with signature and size checks, versioning, owner download, delete (past interviews keep their reports). Analysis: requirement-coverage score with keyword and embedding matching (the matched CV line is shown as evidence); trained job-category classifier (81.4% accuracy, 43 categories) with role fit; AI findings (local Qwen3-4B via Ollama, or Gemini/OpenAI) must quote the CV verbatim, and the quote must support the claim (term match or embedding similarity), which removes the base model's unsupported matches. |
| D. Study material | Done | PDF/DOCX/TXT, subjects and topics from the document's structure or, without subject headings, grouped into subjects by local Gemma 3 4B (topics kept only if found in the document), or by meaning with the embedding model when no LLM runs; hybrid BM25 + embedding retrieval of relevant chunks. Scanned (image-only) PDFs are rejected: no OCR. |
| E. Role selection and research | Partial | 14 roles (technical and government) with Pakistan Affairs, General Knowledge, Current Affairs and Situational judgment categories. Live sources: Wikipedia (technical; requires `HTTP_CONTACT`, which Wikimedia's robot policy demands; it was silently returning nothing before) and, if `TAVILY_API_KEY` is set, web search limited to official domains. Without a key, only curated references are available and the UI says live retrieval is not configured. Administrators add, edit and retire roles in the admin panel. |
| F. Question generation | Done | Question bank ranked by semantic relevance to the role and topics; LLM questions (local Qwen3-4B, JSON-schema constrained; government interviews get research sources as context) with citations resolved server-side; duplicates removed by wording and meaning; syllabus-only questions must cite the material. |
| G. Mock interview | Done | One question at a time, answers saved per question, at most one follow-up per question (decided by the trained follow-up model, 0.70 macro-F1 on unseen questions; it names an uncovered key point), pause/resume, refresh-safe session URLs, ending early assesses submitted answers. |
| H. Assessment | Done | Six-criterion rubric with score bands. Content criteria from the trained answer model (SciEntsBank, 0.415 macro-F1 on unseen questions vs 0.146 baseline); clarity and communication measured from the writing; Qwen3-4B writes the feedback. `ANSWER_SCORER=llm` lets Qwen score all criteria (for a fine-tuned model that beats the classifier). Answers are scored in the background as they are submitted, so finishing an interview does not wait for every LLM call. Method recorded per answer and stated in the report. |
| I. Reports | Done | Overall and criterion scores, strengths, improvement tips, topic scores, per-answer scores and feedback, recommendations, rubric, scoring-method statement, PDF export, history. A short narrative summary is written in the background by local Gemma 3 4B from the report's own figures, cleaned to whole distinct sentences, and labelled as model-written. |
| J. Speech analysis | Done | Server-side Whisper small (faster-whisper, CPU, consent-gated): the recording is transcribed on the server and not stored. Words per minute over the measured speaking time, filler words, and pause analysis from word timestamps (long pauses of 2 s or more). Falls back to the browser's speech recognition if Whisper is unavailable. |
| Camera / facial analysis | Not implemented, by design | Emotional or personality inference is out of scope. Legacy `confidence_level`/`nervousness_level`/`engagement_level` columns and the `delivery_samples` table remain in the schema unused; dropping them is a destructive migration awaiting approval. |
| AI engine status | Done | Settings > AI engine shows which local models are installed and running (Qwen3-4B, Gemma 3 4B, whether fine-tuned), Whisper, the trained models, the answer scorer in use and live research sources; `GET /api/ai-status`. `scripts/start-local.ps1` starts Ollama, the API and the web app. |
| Administration | Done | Admin panel (`/admin`, admins only; grant with `scripts/make_admin.py`): platform statistics (accounts, interviews, 14-day activity, scoring engines used, popular roles), account search with disable/enable (signs the account out everywhere) and admin rights, job roles (add, edit, retire), the curated question bank (now stored in the database, seeded from code; add, edit, deactivate; used by new interviews within a minute), support messages, and an audit log of every administrative change. Admins cannot see passwords, CVs or answers, and cannot disable or demote themselves. |
| Live progress | Done | Slow AI requests (interview preparation, CV analysis, scoring and report) show each step as it runs, the model doing it (e.g. Qwen3-4B local) and its time, polled from `GET /api/progress/{id}` (owner only, kept in memory for 10 minutes). |
| Mobile app | Done (installable web app) | Progressive web app: manifest, icons, a service worker that caches only the app shell (never API data) and an offline page; "Install app" appears in the top bar where the browser supports it (Android/desktop Chrome and Edge; iPhone: Share > Add to Home Screen). The layout is responsive with a bottom navigation bar on phones. No native app-store build. |

## Database

Alembic revisions:

- `dfbeaeac275e`: initial schema.
- `dba724c19be9`: additive only. Foreign-key indexes; `users.token_version`; `resume_analyses.method`; `syllabi.subjects_json`/`topic_method`; `research_sources.source_type`; `answer_scores.subject_knowledge`/`clarity`/`method`.

- `b7c3e91a4d20`: additive only. `resume_analyses.role_fit`.
- `c4d8e2f1a7b3`: additive only. `users.is_admin`/`disabled`, `job_roles.active`, new `bank_questions` (seeded from `app/data/question_bank.py` on first start) and `audit_events` tables.

Apply with `python scripts/migrate.py`. A test applies all migrations to an empty database and asserts no drift from the models. All datetimes are stored and returned in UTC (`UTCDateTime`).

## Testing status (2026-12-09)

- `pytest backend`: 77 passed (admin access control, disabling accounts, role retirement, question-bank edits reaching interviews, audit log, live progress ownership and failure marking, practice plan queue/retry/mastery/difficulty; AI-status endpoint, Wikipedia contact header; local LLM routing, JSON schemas and retry, transcription endpoint (consent, ownership, errors), pause analysis, background pre-scoring, report summary, CV claim-support check; trained models: scoring, follow-ups, CV classifier and evidence, topic grouping, hybrid retrieval, recorded metrics; auth and lockout, owner isolation, uploads, revocation, enumeration, delete-in-use documents, migrations, AI grounding with adversarial LLM output, rubric and method labelling, end-to-end report and dashboard, timezone serialisation).
- `npm run lint`: 0 warnings. `npm run build`: succeeds.
- Manual browser run against a throwaway database (2026-12-09): admin panel (overview, disabling an account, adding a bank question, audit entries), live progress while Qwen3-4B wrote questions (55 s) and while scoring, practice plan with a real weak answer and a retry session, the production build's service worker and manifest. Earlier: registration, government role setup, curated-only research status, interview with follow-up, refresh-safe session, report, PDF, dashboard progress.
- Local models measured on this laptop (i7-1260P, no GPU): Qwen3-4B question generation 5/5 runs succeeded, 46-56 s each; CV analysis 112-122 s; Gemma topic grouping 23-45 s; feedback wording ~19 s; Whisper small 4-8.5 s for 15 s of audio, transcript word-perfect on a test recording with pauses detected.
- Fine-tuning pipeline (`backend/ml/finetune`): one-click Colab notebook. Its CPU stages (dataset download, prompt building, assembly) were run on a fresh copy of the repository and produce byte-identical prompts (2,604 requests incl. 264 syllabus-based); the GPU stages were run on a Colab T4 on 2026-12-09 and the exported model is installed in Ollama as `interviewai-qwen3-4b`. Fine-tuned Qwen3-4B scores held-out answers better than the trained classifier (Colab, 240 answers: MAE 14.7 vs 18.6, verdict macro-F1 0.605 vs 0.455; laptop through Ollama, 60 answers: MAE 16.9 vs 19.2, F1 0.586 vs 0.515), so `ANSWER_SCORER=llm` is used; it is not better at follow-up decisions (0.63 vs 0.80), which stay with the trained follow-up model. Details: `backend/ml/finetune/README.md`.
- Not verified here: real Gemini/OpenAI and Tavily calls (no keys in this environment; covered with stubbed responses), Docker Compose (Docker not installed).

## Known limitations

- Local LLM calls take 20-120 s on a CPU. Interview setup with LLM questions takes 40-110 s and CV analysis 85-120 s (both models stay loaded on a 12 GB machine, so timings vary). Finishing an interview is immediate: answers are scored in the background as they are submitted, and the report's written summary (15-60 s) is added a few seconds after the report opens. A GPU or a smaller context would shorten this.
- Qwen3-4B is fine-tuned on school-science answers and teacher-written drafts, not on real interview answers; its scores have not been checked against human ratings of interview answers. Gemma 3 4B is the base model. A fresh installation uses base `qwen3:4b` and the classifier until the fine-tuned GGUF is installed (`install_ollama_model.py`).
- Scoring with the LLM takes about 12 s per answer on a CPU (the classifier under 0.1 s); answers are scored in the background while the interview continues.

- The answer models were trained on school science answers; see `backend/ml/README.md` for domain shift and other model limitations.

- Rule-based scoring is a rough proxy (keyword coverage, length, structure). Configure an LLM key for meaningful scores.
- An answer can attempt prompt injection against the AI scorer; this only affects the candidate's own practice score.
- Curated government references can become stale and are labelled as background, not current affairs.
- Uploaded files use local or volume storage; cloud object storage and backups are deployment tasks.
