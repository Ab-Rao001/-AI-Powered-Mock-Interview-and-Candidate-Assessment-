# Implementation status

## Project understanding

InterviewAI is a candidate-focused preparation system for technical and Pakistan-specific government interviews. A candidate registers with a personal email, manages a profile, uploads a CV and study material, selects a role, reviews role references, takes an interactive mock interview with adaptive follow-ups, and receives a scored report with PDF export and progress tracking. Scores are practice guidance about submitted answers only.

Stack: FastAPI + SQLAlchemy + Alembic (SQLite locally, PostgreSQL in Compose), React 19 + Vite + react-router, optional Gemini/OpenAI LLM, optional Tavily search.

## Status by module

Legend: **Done** = implemented and covered by tests; **Partial** = works with stated limits; **Not implemented**.

| Module | Status | Notes |
| --- | --- | --- |
| A. Authentication and profile | Done | Registration (personal email), verification, login with lockout, reset, JWT with revocation on password change/reset (`token_version`), no account enumeration, uniform login timing, validated profile fields. Logout is client-side; tokens expire after 24 h. |
| B. Dashboard | Done | Stats, score trend, criterion focus areas, weakest topics, progress by role, upcoming and recent sessions. |
| C. CV upload and analysis | Done | PDF/DOCX with signature and size checks, versioning, owner download, delete (past interviews keep their reports). Analysis: requirement-coverage score; AI findings must quote the CV verbatim or are discarded; rule-based fallback labelled as such. |
| D. Study material | Done | PDF/DOCX/TXT, subjects and topics (AI grouping validated against the text, heading fallback), BM25 retrieval of relevant chunks for question generation. Scanned (image-only) PDFs are rejected: no OCR. |
| E. Role selection and research | Partial | 14 roles (technical and government) with Pakistan Affairs, General Knowledge, Current Affairs and Situational judgment categories. Live sources: Wikipedia (technical) and, if `TAVILY_API_KEY` is set, web search limited to official domains. Without a key, only curated references are available and the UI says live retrieval is not configured. Roles are seeded from code; there is no admin screen to add roles. |
| F. Question generation | Done | Structured LLM output with per-question difficulty and topic, citations resolved server-side, near-duplicate removal, syllabus-only questions must cite the material; fallback to excerpt-based and question-bank questions. |
| G. Mock interview | Done | One question at a time, answers saved per question, one context-aware follow-up per question at most, pause/resume, refresh-safe session URLs, ending early assesses submitted answers. |
| H. Assessment | Done | Six-criterion rubric (relevance, accuracy, completeness, subject knowledge, clarity, communication) with score bands; AI scores validated, otherwise rule-based estimates; method recorded per answer; answers scored in parallel. |
| I. Reports | Done | Overall and criterion scores, strengths, improvement tips, topic scores, per-answer scores and feedback, recommendations, rubric, scoring-method statement, PDF export, history. |
| J. Speech analysis | Partial | Browser speech recognition (optional, consent-gated), words per minute and filler words from the transcript. Pause analysis needs raw audio and is not implemented. In Chrome, speech recognition is processed by Google's service. |
| Camera / facial analysis | Not implemented, by design | Emotional or personality inference is out of scope. Legacy `confidence_level`/`nervousness_level`/`engagement_level` columns and the `delivery_samples` table remain in the schema unused; dropping them is a destructive migration awaiting approval. |
| Mobile app | Not implemented | The API is client-agnostic; the web UI is responsive. |

## Database

Alembic revisions:

- `dfbeaeac275e`: initial schema.
- `dba724c19be9`: additive only. Foreign-key indexes; `users.token_version`; `resume_analyses.method`; `syllabi.subjects_json`/`topic_method`; `research_sources.source_type`; `answer_scores.subject_knowledge`/`clarity`/`method`.

Apply with `python scripts/migrate.py`. A test applies all migrations to an empty database and asserts no drift from the models. All datetimes are stored and returned in UTC (`UTCDateTime`).

## Testing status (2026-12-08)

- `pytest backend`: 42 passed (auth and lockout, owner isolation, uploads, revocation, enumeration, delete-in-use documents, migrations, AI grounding with adversarial LLM output, rubric and method labelling, end-to-end report and dashboard, timezone serialisation).
- `npm run lint`: 0 warnings. `npm run build`: succeeds.
- Manual browser run against a throwaway database: registration, government role setup, curated-only research status, interview with follow-up, refresh-safe session, report, PDF, dashboard progress.
- Not verified here: real Gemini/OpenAI and Tavily calls (no keys in this environment; covered with stubbed responses), Docker Compose (Docker not installed).

## Known limitations

- Rule-based scoring is a rough proxy (keyword coverage, length, structure). Configure an LLM key for meaningful scores.
- An answer can attempt prompt injection against the AI scorer; this only affects the candidate's own practice score.
- Curated government references can become stale and are labelled as background, not current affairs.
- Uploaded files use local or volume storage; cloud object storage and backups are deployment tasks.
