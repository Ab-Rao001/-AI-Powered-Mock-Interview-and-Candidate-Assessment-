# Implementation status

## Project understanding

InterviewAI is a candidate focused web and mobile preparation system for technical and Pakistan specific government interviews. The candidate can manage a profile, upload a CV and study material, select a career role, retrieve role references, schedule or start a mock interview, submit typed or spoken answers, receive adaptive follow ups and get a scored report with PDF export and history. Consent and privacy controls apply to optional media and profile analysis. The supplied UI references use a warm off white canvas, teal accents, compact cards, responsive navigation and a candidate dashboard.

The project contains a Python / FastAPI API, SQLAlchemy data layer and React / Vite web client. The candidate website connects to the existing API and data model. It covers account access, candidate workspace, interview practice, study materials, CV analysis, history, reports, settings, notifications and help.

## Roadmap and status

| Area | Status | Notes |
| --- | --- | --- |
| Core configuration and setup | Implemented for local development | Root environment template, Windows setup, Docker Compose stack, API/web container builds, health checks, reverse proxy, and CI workflow are configured. Production host secrets and DNS remain deployment-specific. |
| Database and backend architecture | Implemented with deployment limits | SQLAlchemy models, SQLite local setup, PostgreSQL Compose service, Alembic baseline and migration bootstrap are configured. Object storage and production backups are not configured. |
| Authentication and authorization | Implemented | Registration, email verification, login, password reset, JWT, account lockout and owner-scoped API access are present. |
| Candidate profile and consent | Implemented | Profile update, password change, export and account deletion APIs exist; web profile and consent settings are connected. |
| CV management and role analysis | Implemented | PDF/DOCX extraction, versioning, deletion and role match analysis APIs exist; web upload, analyze and delete flows are connected. |
| Syllabus and study material | Implemented | PDF/DOCX/TXT extraction, topic detection and deletion APIs exist; web upload and topic selection are connected. |
| Role research and question generation | Partial with fallback | Technical roles can retrieve a Wikipedia summary; government roles use curated reference text. There is no general official-source search or verified current-affairs feed. Local question bank and optional LLM generation exist. |
| Interview scheduling and reminders | Implemented | Schedule, list, start, cancel and reminder notification APIs exist; web can start now, schedule, reschedule, or cancel. |
| Live interview session | Implemented for web | Typed answers, code answers, progress, TTS playback, optional browser speech recognition, backend follow ups and pause/resume are connected. Reopening a saved session starts at its first unanswered question. |
| Speech and delivery analysis | Partial | Backend calculates transcript pace, fillers and clarity notes. Browser speech recognition is optional. Pitch, volume and robust audio quality analysis are not implemented. |
| Facial expression and gesture analysis | Pending | No face, pose or gesture recognition service exists. The UI does not claim to analyze emotions or personality; camera analysis is identified as unavailable. |
| Assessment and feedback | Implemented | Rule-based scoring and report generation exist, with optional LLM services and fallback behavior. |
| Reports, history and dashboard | Implemented | APIs provide owner scoped summaries, history, progress and PDF reports; web screens consume these endpoints. |
| Responsive UI and error handling | Implemented for core flows | Candidate pages, loading and empty states, form errors, mobile navigation, responsive layouts, device-following light/dark theme, notifications, Help/FAQ, and support message submission are implemented. Voice setup includes an opt-in microphone access check. Formal accessibility and browser compatibility review remain. |
| Validation and verification | Implemented for the current workflow | Tests use a disposable database and storage folder, with checks for upload limits, owner isolation, login lockout, LLM score validation, and production HTTPS configuration. Docker Compose still needs Docker Desktop to run. |
| Application security checklist | Implemented for current candidate app | Owner-scoped data access, server-side validation, Turnstile enforcement in production, Nginx rate limits, private internal storage, production host/CORS checks, response headers, and upload signature checks are configured. See `SECURITY.md` for non-applicable admin/webhook entries and release requirements. |

## Implemented APIs and data models

- Auth: `/api/auth/register`, `/verify-email`, `/login`, `/forgot-password`, `/reset-password`, `/me`.
- Profile: `/api/profile` (PATCH), `/password`, `/export`, account deletion.
- CV: `/api/resumes` list/upload, `/{id}/analyze`, `/{id}` delete.
- Syllabus: `/api/syllabi` list/upload and `/{id}` delete.
- Roles and research: `/api/roles` and `/{id}/research` GET/POST.
- Interviews: `/api/interviews` list/create, `/{id}`, `/start`, `/pause`, `/answers`, `/delivery`, `/complete`, `/cancel`.
- Reports: `/api/interviews/reports/list`, `/reports/{id}`, `/reports/{id}/pdf`.
- Dashboard: `/api/dashboard`, `/notifications`, notification read, `/support`, `/health`.
- SQLAlchemy models cover users, email tokens, job roles, resumes and analyses, syllabi, research sources, interviews, questions, responses, speech analysis, delivery samples, scores, assessments, reports, notifications and support messages.

## UI screens

- Candidate registration, login, email verification and password reset entry point.
- Overview dashboard and preparation checklist.
- Interview setup wizard, role research, scheduled session and live typed/voice session.
- Interview history, report details and PDF export.
- CV upload, role analysis and CV deletion.
- Study material upload, extracted topics and deletion.
- Candidate profile, consent, preferences and data export.
- Notification center with unread state and navigation to related workspace screens.
- Help and FAQ page, plus support messages saved to the user's account for follow-up.

## Known gaps and technical decisions

- The UI follows the supplied HTML design reference and the SDD's responsive, accessible candidate interface principles.
- Browser speech recognition and speech synthesis availability varies by browser. Typed answers remain available.
- Support messages are persisted in the database; SMTP/team routing and an administrative support inbox are not implemented. Email notification preferences do not send mail until SMTP delivery is configured.
- The optional camera mode needs a real camera preview and a validated visual analysis implementation before it should be treated as complete. No psychological or character inference is exposed.
- Local setup uses SQLite and local file storage. Compose is configured for PostgreSQL and persisted uploads. A hosted deployment still needs object storage, backups, TLS, production secrets, SMTP delivery and external AI/search credentials.
- Role research has a small curated set and a Wikipedia summary lookup for technical roles. Government reference snippets can become stale and should not be described as live or verified current affairs.
- The SDD describes a shared backend for mobile; a separate native mobile client is not present in this repository.
- Only the Candidate role is implemented. Email, LLM, research and speech integrations can degrade to local development fallbacks where configured.

## Testing status

- Earlier verification: `python -m pytest` — 3 passed; `npm run build` succeeded; authenticated sign-in and dashboard rendered in a local browser.
- Current verification: `python -m pytest backend` — 14 passed, covering upload size/type checks, owner isolation, auth enforcement, CAPTCHA validation, and security headers. `npm run build`, `npm audit`, and `pip-audit -r backend/requirements.txt` passed; both dependency audits reported zero known vulnerabilities. `npm run lint` completes with five advisory React purity/effect warnings. `git diff --check` and Compose YAML parsing passed.
- Docker and Nginx are not installed in the current environment, so the container stack and Nginx configuration could not be executed here.
