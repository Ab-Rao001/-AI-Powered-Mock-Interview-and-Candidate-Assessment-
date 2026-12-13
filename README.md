# InterviewAI

AI-powered mock interview and candidate assessment platform for technical and Pakistan-specific government interview preparation.

## Project layout

- `frontend/` — responsive React + Vite candidate application (`src/pages`, `src/components`, `src/lib/api.js`; URL routing with react-router)
- `backend/app/` — FastAPI routes, SQLAlchemy models and services (`services/retrieval.py`, `cv_analysis.py`, `topics.py`, `research.py`, `questions.py`, `assessment.py`, `reports.py` hold the AI and business logic)
- `backend/migrations/` — Alembic database revisions
- `scripts/migrate.py` — safe migration bootstrap, including adoption of the previous local SQLite schema
- `compose.yaml` — one-command local stack with PostgreSQL, API, and Nginx-served web app
- `IMPLEMENTATION_STATUS.md` — feature checklist, decisions, and known gaps

## Quick start with Docker Compose

1. Copy `.env.example` to `.env` and replace `SECRET_KEY` and `POSTGRES_PASSWORD` with long random values.
2. Install and start Docker Desktop.
3. From the project root, run:

```powershell
docker compose up --build
```

Open [http://localhost:8080](http://localhost:8080). In local development, API docs are at [http://localhost:8080/api/docs](http://localhost:8080/api/docs). Compose creates internal-only persistent volumes for PostgreSQL and uploaded files; only the web port is published and it binds to localhost. `docker compose down` stops the stack and preserves data. Add `-v` only when you intentionally want to delete the local database and uploads.

AI question generation and SMTP delivery are optional in local development. Add API keys and SMTP details to `.env` to enable them. Without SMTP, the development API returns email verification and reset links in its response. Never enable development tokens on a public deployment.

## Run without Docker (Windows PowerShell)

Requirements: Python 3.12 and Node.js 22 or newer.

```powershell
Copy-Item .env.example .env
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
.\.venv\Scripts\python.exe scripts\migrate.py
```

To start everything at once (Ollama with the local models, the API and the web app, each in its own window):

```powershell
.\scripts\start-local.ps1
```

On the first run, add `-PullModels` to download Qwen3-4B and Gemma 3 4B (about 5.5 GB). Settings > AI engine in the app shows which models are active. Run it again after editing `.env`: it stops the API that is already running (on Windows a second server could otherwise share port 8000 and keep the old settings) and starts it with the new ones; a running web app is left as it is. Or start the parts yourself.

Run the backend in one terminal:

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --app-dir backend --reload
```

Run the frontend in another terminal:

```powershell
cd frontend
npm ci
npm run dev
```

Open the Vite URL (normally [http://localhost:5173](http://localhost:5173)). Its `/api` requests are proxied to the FastAPI service at port 8000. The local `.env` defaults to a SQLite database at `backend/interviewai.db`; Docker Compose uses PostgreSQL.

## Environment variables

| Variable | Purpose |
| --- | --- |
| `APP_ENV` | Use `development` locally or `production` on a deployed service. |
| `SECRET_KEY` | JWT signing secret. Production startup rejects the placeholder or short secrets. |
| `DATABASE_URL` | SQLAlchemy connection string; local SQLite by default, Compose PostgreSQL configured automatically. |
| `EXPOSE_DEV_TOKENS` | Returns verification/reset links only for local development; must be `false` in production. |
| `PUBLIC_APP_URL`, `CORS_ORIGINS` | Deployed web origin and allowed browser origins. Links in verification and reset emails start with `PUBLIC_APP_URL` (`http://localhost:5173` with `start-local.ps1`, `http://localhost:8080` with Docker). The web build also reads it for the landing page's canonical link, social preview tags, structured data and `sitemap.xml`. |
| `GROQ_API_KEY`, `OPENROUTER_API_KEY`, `GEMINI_API_KEY`, `OPENAI_API_KEY` (each with a `*_MODEL`), `CLOUD_ORDER`, `LLM_TIMEOUT_SECONDS` | Optional cloud language models, tried in `CLOUD_ORDER` (default Groq, Gemini, OpenRouter, then any OpenAI-compatible API at `OPENAI_BASE_URL`) when the local model is down, fails or is busy. A provider that hits its limit, fails or takes longer than `LLM_TIMEOUT_SECONDS` for its whole reply rests for a while and the next one is tried. Measured on 2026-12-10: Groq wrote a 4-question government set from live news in 3.8 s, Gemini a question in 2 s; OpenRouter's free router took up to 141 s before the whole-reply deadline existed, so it comes last. **Groq** (free; does not train on or keep the text) and **OpenRouter** (`openrouter/free`, its current free models; requests are restricted to providers that do not collect the text; 50 free requests a day) may receive CV, study-material and answer text. A **free Gemini key** (`GEMINI_FREE_TIER=true`, the default) only writes questions from role descriptions, research and news, never CVs, uploads or answers, because Google may use free-tier data to improve its products. The Privacy Policy names every configured provider, and adding or changing one asks every account to accept the updated policy. `GEMINI_MODEL` defaults to `gemini-flash-latest,gemini-3.5-flash-lite`: Google's alias for its current Flash model, then Flash-Lite when the alias is overloaded or retired (`gemini-2.0-flash` was shut down on 1 June 2026). Without any model the app uses its question bank and trained scoring, and reports say so. |
| `CLOUD_WHEN_LOCAL_BUSY` | Default `true`: with a cloud key set, a request goes to the cloud when the local model is already working, so candidates do not wait in line behind background work. `false` uses the cloud only when Ollama is down. |
| `OLLAMA_URL`, `OLLAMA_MAIN_MODEL`, `OLLAMA_LIGHT_MODEL`, `OLLAMA_TIMEOUT_SECONDS`, `OLLAMA_THREADS`, `OLLAMA_PARALLEL` | Local language models via Ollama (default Qwen3-4B and Gemma 3 4B), tried before Gemini/OpenAI. Empty `OLLAMA_URL` disables them. `OLLAMA_PARALLEL` is how many requests Ollama runs at once (1 on a CPU); while it is busy, follow-ups use template wording instead of waiting. |
| `ANSWER_SCORER` | `model` (default: trained classifier scores, LLM writes feedback) or `llm` (Qwen scores all criteria; use after a fine-tune that beats the classifier). With `llm`, answers under 8 words or judged off-topic by the classifier are capped at the classifier's scores. With either setting, an answer to a different question is capped (see "How the AI features stay grounded"). |
| `OPERATOR_NAME`, `OPERATOR_ADDRESS`, `CONTACT_EMAIL` | Who runs the installation and how to reach them, shown in the Privacy Policy and Terms. Name and email are required in production. |
| `BACKUP_RETENTION_DAYS` | Days `scripts/backup.py` keeps backups (default 14); the Privacy Policy states this period. |
| `WHISPER_ENABLED`, `WHISPER_MODEL` | Server-side speech recognition for voice answers (faster-whisper `small`, ~480 MB, downloaded on first use). Audio is never stored. |
| `ML_ENABLED`, `ML_CACHE_DIR` | Local trained models (default on). The embedding model (~90 MB) is downloaded into `backend/ml/cache` on first use; the Docker image includes it. |
| `HTTP_CONTACT` | Your project URL or an email, sent in the User-Agent of outgoing requests. Wikipedia rejects automated requests without a contact, so live Wikipedia research needs it. |
| `TAVILY_API_KEY` | Optional live web search for role research, restricted to official/authoritative domains. Without it, research uses Wikipedia (technical roles), the news feeds below (government roles) and curated references labelled as such. |
| `NEWS_FEEDS_ENABLED` | Current affairs for government interviews (default `true`, free, no key): recent Pakistan news from the RSS feeds of APP, Dawn, Business Recorder and The Express Tribune, read at most every 30 minutes, filtered to stories a panel asks about (`backend/app/services/news.py`). One or two questions of a government interview, and most of a Current Affairs one, are written from these reports; each shows its publisher and date, links to the report in the feedback, and is scored against the reported facts. |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM` | Email verification, password reset and notification delivery. Required for production startup. Email counts as set up only when the password is present too. Gmail (free, about 500 emails a day): `smtp.gmail.com`, port 587, the Gmail address as `SMTP_USER` and in `SMTP_FROM` (e.g. `"InterviewAI <you@gmail.com>"`), and an app password (Google Account > Security > 2-Step Verification on > App passwords), not the normal password. Check it with `python scripts\send_test_email.py you@example.com`. |
| `CAPTCHA_REQUIRED`, `TURNSTILE_SITE_KEY`, `TURNSTILE_SECRET_KEY` | Cloudflare Turnstile on sign-up, sign-in and password reset (free; create a widget for your domain in the Cloudflare dashboard). Required in production. To try the flow locally, Cloudflare's published test keys always pass: site key `1x00000000000000000000AA`, secret `1x0000000000000000000000000000000AA`. |
| `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD` | Compose's local PostgreSQL credentials. |
| `MAX_UPLOAD_BYTES` | Maximum upload size (default 10 MB). |

`.env` is ignored by Git. Do not commit secrets or real candidate data.

## Trained models

The backend runs its own models on the CPU, with no API key: a pretrained sentence-embedding model (all-MiniLM-L6-v2) plus models trained for this project:

- **Answer scoring** and **follow-up decisions**: trained on SciEntsBank (about 5,000 human-graded answers); 0.415 macro-F1 on questions the model never saw (majority baseline 0.146).
- **CV job category**: trained on ResumeAtlas (13,389 CVs, 43 categories); 81.4% accuracy, 93.4% top-3 on held-out CVs.
- **Requirement matching, study-topic grouping, question ranking and retrieval** use the embedding model.

### Local language models and speech

| Module | Model | Approach |
| --- | --- | --- |
| CV text extraction | PyMuPDF / python-docx | no AI |
| CV analysis, syllabus, technical and government questions, follow-ups, answer feedback/evaluation | Qwen3-4B (Ollama) | fine-tuned with a one-click Colab notebook: [backend/ml/finetune](backend/ml/finetune/README.md); government questions and role research use retrieved sources (RAG) |
| Study-topic grouping, report summaries | Gemma 3 4B (Ollama) | base model, output checked against the document/report |
| Speech recognition | Whisper small (faster-whisper) | separate model, CPU int8 |

Every LLM call asks for JSON that matches a schema, and the result passes the same checks as before (verbatim CV evidence that supports the claim, citations to real sources, topics found in the document). On a CPU each call takes roughly 20-60 s, so answers are scored in the background while the candidate answers the next question, and the report's written summary is added in the background after the report opens. With Ollama stopped, the app falls back to Gemini/OpenAI if configured, then to the trained models and rules.

Start Ollama with its models on drive E: (PowerShell):

```powershell
$env:OLLAMA_MODELS = 'E:\ollama\models'; E:\ollama\bin\ollama.exe serve
```

With Docker Compose, run `docker compose --profile llm up --build` to add an Ollama container (no published port), then pull the models once with `docker compose exec ollama ollama pull qwen3:4b` and `... gemma3:4b`. Without the profile the API uses its fallbacks. Whisper's model is cached in the `model_cache` volume.

Gemini/OpenAI remain optional: with a key they write feedback wording, and they take over only where no trained model applies. See [backend/ml/README.md](backend/ml/README.md) for datasets, evaluation, limitations and how to retrain.

## How the AI features stay grounded

- Long documents are chunked and only the most relevant chunks (BM25 ranking) are sent to the LLM.
- CV findings must quote the CV verbatim; quotes not found in the CV are discarded. The match score is requirement coverage, so it is reproducible.
- Study-material topics proposed by the LLM are kept only if they occur in the document.
- Generated questions cite labelled context (`[S1]` research, `[M1]` study material); titles and URLs are filled in by the server from those labels, never by the model.
- Answers are scored on a six-criterion rubric. Every score records whether the AI model or the rule-based fallback produced it, and reports state this.
- A language model can be generous with an answer that says nothing (in testing, the fine-tuned model gave "I would keep it simple." 95% accuracy and praised points it never made). With `ANSWER_SCORER=llm`, answers under 8 words, or judged off-topic by the trained classifier, cannot score above the classifier, and its feedback replaces the LLM's.
- Both scorers can rate a fluent answer to a *different* question as relevant (a load-balancer answer to a code-quality question got 68 for relevance). An answer that addresses a different question (checked by meaning for every scorer: compared with the asked question and the 44-question local bank) has its content criteria capped at the level the trained model gives an irrelevant answer, and is told it did not address the question. Measured on answers a local model wrote for 37 bank questions: none of 111 genuine answers (strong, vague and mistaken) was flagged; about 67% of answers written for another question of the same role, 92% from other roles and 96% of generic replies ("I am hardworking…") were. Zero of 111 still allows a real false-flag rate of up to about 3%, and an answer to a closely related question is often not caught; the LLM's own judgement covers those. Story questions (HR, behavioural, situational) use a lower line, because a genuine story sits further from the question's wording. Needs the embedding model; without it the check stays silent.
- An interview opens with two questions at once (from the question bank, or excerpts of the candidate's material) while the LLM writes the rest in the background; the session adds them as they arrive and shows "Writing your next question" if the candidate gets there first. Finishing or ending the interview discards questions that arrive later.
- Research sources are labelled **live** (retrieved now) or **curated** (static background). When no live source is available the UI says so.

## Administration

Grant administrator access to a verified account from the command line (there is no way to become an admin from the web app):

```powershell
.\.venv\Scripts\python.exe scripts\make_admin.py person@example.com
```

The account then sees **Admin** in the navigation: platform statistics, accounts (disable/enable, admin rights), job roles (add, edit, retire), the question bank, support messages and the audit log. Every change is recorded with the admin who made it. Use `--revoke` to remove access.

## Privacy Policy, Terms and data export

`/privacy` and `/terms` are public pages built from the installation's real configuration (operator, contact, which AI and email services are on, upload limit, backup period), so they never describe a service that is not running. Sign-up requires accepting both; the accepted version is stored per account (`TERMS_VERSION` in `backend/app/legal.py`). Changing that version asks every existing account to accept again before continuing. Settings > Export my data downloads everything the app holds about the account as JSON: profile, CVs and their analyses, study material, interviews with every question, answer, score and report, notifications and support messages. Have the text reviewed by a lawyer before a public launch.

## Backups and monitoring

```powershell
.\.venv\Scripts\python.exe scripts\backup.py                 # writes backups\<UTC time>\
.\.venv\Scripts\python.exe scripts\backup.py --list
```

Each backup holds the database (SQLite copied with the online backup API and integrity-checked, or PostgreSQL via `pg_dump --format=custom`), a tested zip of the uploaded files, and a manifest with SHA-256 checksums. Backups older than `BACKUP_RETENTION_DAYS` are deleted, so run it daily (Task Scheduler or cron) and copy the folder off the server; it holds personal data and is ignored by Git. Restore steps are in the script's header.

`GET /api/health` returns 200 only when the database answers (503 otherwise) and is what the Compose health check and an uptime monitor should poll.

## Install as an app

The production build is a progressive web app. In Chrome or Edge (Android or desktop) use **Install app** in the top bar; on an iPhone use Share > Add to Home Screen. Only the app shell is cached for offline start; interview data always comes from the server.

## Migrations

Schema changes are tracked in `backend/migrations/versions/`. The local bootstrap command applies the current migration. If it sees the complete schema created by the earlier version of this app, it stamps the baseline migration without modifying existing rows. If it sees a partial legacy schema, it stops and asks for a database backup and repair rather than guessing.

To create a new revision after changing SQLAlchemy models:

```powershell
.\.venv\Scripts\python.exe -m alembic -c alembic.ini revision --autogenerate -m "describe schema change"
```

Review the generated migration, then apply it with `python scripts/migrate.py`.

## Checks

```powershell
.\.venv\Scripts\python.exe -m pytest backend
cd frontend
npm run lint
npm run build
```

Backend tests always use a fresh temporary SQLite database and temporary upload directory. They do not read or drop the local application database, even when `.env` sets `DATABASE_URL`.

GitHub Actions runs the backend suite plus frontend lint and build on pushes and pull requests.

## Deployment notes

Signed-out visitors see a public landing page at `/`; sign-in and sign-up are at `/login` and `/signup`. `npm run build` renders the landing page into `dist/index.html` as plain HTML, so search engines and link previews read it without running JavaScript (`scripts/prerender.mjs`). Every other address is served `dist/app.html`, the plain app shell (`frontend/nginx.conf`). Set `PUBLIC_APP_URL` to the site's https address before building, so the build can write the canonical link and sitemap. Docker Compose passes it from `.env`. Edit the landing text in `frontend/src/lib/landingContent.js`; every statement there must describe what the app really does.

Production mode requires a strong secret, PostgreSQL, SMTP credentials, a public HTTPS app URL, and non-local CORS origins. Configure TLS at the deployment platform and schedule `scripts/backup.py`. The Compose stack is a reproducible local stack, not a hardened public deployment. Camera coaching runs in the browser (no video leaves the device); a separate native mobile app is not implemented; see `IMPLEMENTATION_STATUS.md`.

## Security configuration

See [`SECURITY.md`](SECURITY.md) for the checklist, current controls, and deployment requirements. Production startup also requires a non-wildcard `ALLOWED_HOSTS` value and Cloudflare Turnstile site/secret keys with `CAPTCHA_REQUIRED=true`. Configure the real production hostname and HTTPS CORS origin in `.env`; never publish the API or database ports directly.
