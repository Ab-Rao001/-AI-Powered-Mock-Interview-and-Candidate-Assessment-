# Security checklist and deployment notes

The screenshot is treated as a checklist reference. Controls below describe this repository's actual behavior; they are not a claim of a completed external penetration test.

| Checklist item | Repository status |
| --- | --- |
| Owner-scoped data / IDOR protection | Candidate API routes authenticate users and scope private resources by owner. Cross-account interview, resume, and report access has regression coverage. This is application-layer authorization, not PostgreSQL-native row-level security policies. |
| Auth on API routes | Candidate endpoints use bearer authentication. Health and authentication/verification routes are intentionally public. |
| Never trust the frontend | IDs, enums, consent, ownership, and uploaded bytes are checked in the API. Frontend checks are only for usability. |
| Rate limiting | Compose's Nginx limits all API traffic and applies a stricter per-IP limit to public authentication endpoints. Login also locks accounts after repeated failures. The API port is not published to the host. Configure trusted client-IP forwarding at any external load balancer. |
| Sanitize and validate inputs | Pydantic validates request shapes and limits; whitespace-only support messages are rejected; React renders user content as text. SQLAlchemy uses bound parameters. |
| Parameterized queries | Database access uses SQLAlchemy ORM/bound values; no string-built SQL found in application routes. |
| CORS | Origins come from configuration, credentials are disabled, and production startup rejects local or non-HTTPS origins and requires the public origin. |
| HTTPS | Production startup requires an HTTPS public URL. Compose is intentionally local HTTP; production TLS must terminate at a trusted ingress. HSTS is emitted by the web/API stack. |
| Stop IDOR bugs | Ownership checks are present on uploaded documents, interviews, notifications, and reports; cross-user tests cover representative access paths. |
| Debug mode off in production | Uvicorn is not run with reload/debug flags. FastAPI docs and OpenAPI schema are disabled in production. |
| CAPTCHA on public forms | Production startup requires Cloudflare Turnstile. Register, login, forgot-password, and reset-password challenges are verified server-side. Local development can omit keys and does not enforce CAPTCHA. |
| Log admin actions | Every administrative change (accounts, roles, question bank, and grants made with `scripts/make_admin.py`) is written to `audit_events` with the actor, action, target and changed fields, and is shown in the admin panel. |
| Private storage buckets | There is no cloud bucket integration. Uploaded documents live in a Docker named volume that is not published and is not served by Nginx; container file creation uses a restrictive umask. Cloud object storage and its private ACL policy remain a deployment/future integration task. |
| Hide admin pages properly | `/api/admin/*` requires `users.is_admin`, checked server-side on every request (tests cover anonymous and candidate access). Admin rights can only be granted by another admin or from the server's command line. Admins see account metadata and counts, never password hashes, CVs or answers. Admins cannot disable or demote themselves, so the last admin cannot lock everyone out. Disabling an account revokes its tokens. |
| Update vulnerable packages | Python pins were updated to remove the findings in the prior audit; the latest `pip-audit -r backend/requirements.txt` and `npm audit --audit-level=low` both report zero known vulnerabilities (2026-12-03). CI repeats both audits. |
| Check file upload types | API checks extension plus PDF signature, DOCX structure, UTF-8 TXT encoding, maximum size, PDF page/text limits, DOCX entry/expanded-size/compression limits before parsing. MIME headers are not trusted. |
| Security headers | Nginx adds CSP, frame, content type, referrer, permissions, and HSTS headers; FastAPI adds response hardening headers for direct internal API responses. Nginx marks API responses non-cacheable. |
| Verify webhook signatures | Not applicable yet: the application has no webhook endpoints. Any future webhook must verify provider signatures and replay timestamps before processing. |
| Claude security review | No Claude integration/tool is available in this workspace. A repository security pass and automated dependency checks are used instead; this is not represented as a Claude review. |

## Changes in the feature/complete-phases work

| Area | Control |
| --- | --- |
| Session revocation | Tokens carry `token_version`; password change or reset increments it, so stolen or other-device tokens stop working. |
| Account enumeration | Registration returns the same response for new and existing emails (the existing owner is emailed instead); login verifies against a dummy hash when the email is unknown. |
| LLM credentials | The Gemini key is sent in the `x-goog-api-key` header and OpenAI-compatible keys in the `Authorization` header, never in a URL. `OPENAI_BASE_URL` must be HTTPS (plain HTTP is accepted only for a gateway on the same machine); the app refuses to start otherwise. OpenRouter requests carry `provider.data_collection: deny`. A free-tier Gemini key never receives CV, upload or answer text (Google may use free-tier data to improve its products). Adding or changing a cloud provider changes the terms version, so every account accepts the updated Privacy Policy before using the app again. LLM and search failures are logged by status/type only, never with CV or answer text. |
| AI output trust | LLM output is validated before use: CV evidence must appear in the CV, topics must appear in the material, citations must reference provided context (URLs come from the database, not the model), and scores must be finite 0-100 for all six criteria. |
| Outgoing requests | The User-Agent carries `HTTP_CONTACT` (a project URL by default here, not a personal email), as Wikimedia's robot policy requires. No candidate data is sent in research requests: only role names. |
| External search | Optional Tavily search is limited to an allowlist of official domains and re-checked server-side. External links open with `rel="noreferrer noopener"`. |
| News feeds | Fixed list of publisher RSS URLs (no user input reaches them; nothing about the user is sent). Responses over 4 MB or declaring XML entities are rejected; the bundled Expat parser (2.4.1 or later) also limits entity expansion. Item links must be https on the feed's own site; text is stripped of markup and capped at 600 characters; the facts reach the model only as labelled context it must cite. |
| Document access | Original CV download is owner-checked; stored paths are never returned to the client. |
| Input validation | Profile text lengths, experience level, target role, interview category, coding language, question source, topics, and future schedule times are validated server-side. |
| Model files | Trained models in `backend/app/ml/artifacts` are joblib files, which can execute code when loaded. They are produced by `backend/ml/train_models.py`; never replace them with files from an untrusted source. Models run locally, so CV and answer text is not sent to a third party unless an LLM key is configured. |
| Local language models | Ollama is reached at `OLLAMA_URL` (default `127.0.0.1:11434`, not exposed beyond the machine), so CV, answer and report text stays on the server. Do not expose Ollama's port: it has no authentication. LLM output keeps the same validation as above, and claims about a CV must be supported by the quoted line. Fine-tuned GGUF files should only come from your own training run. |
| Voice answers | Recording requires the user's audio consent and a voice-mode interview the user owns; uploads are capped at 15 MB, decoded in memory by Whisper on the server and never written to disk or the database. Only the transcript and timing figures (pauses, speaking time) are kept. |
| Background scoring | Answers are scored in a worker thread from plain snapshots (no database session), keyed by answer id and text, so an edited answer is scored again and one user's work cannot be reused for another. |
| CSP | Google Fonts hosts are allowed explicitly for styles and fonts; nothing else was widened. |
| Installable app | The service worker caches only the app shell and hashed build assets, never `/api/` responses, so personal data is not stored offline. `sw.js` is served uncached so updates apply on the next visit. |
| Terms and consent | Sign-up is refused without accepting the Terms and Privacy Policy; the accepted version and time are stored. A new version blocks the app with an accept prompt until the user accepts or leaves. The policy text is built from the running configuration, so it cannot claim a service (cloud AI, email, web search, CAPTCHA) that is off, or omit one that is on. |
| Data export | `GET /api/profile/export` returns only the signed-in account's data (owner-scoped queries), never password hashes or stored file paths. |
| Backups | `scripts/backup.py` writes database and upload backups with checksums and deletes them after `BACKUP_RETENTION_DAYS`. The `backups/` folder holds personal data: it is ignored by Git and must be kept private and copied off the server over an encrypted channel. |
| AI score guard | With `ANSWER_SCORER=llm`, an answer under 8 words or judged off-topic by the trained classifier cannot score above the classifier, so an LLM cannot hand out high scores (or invented praise) for an answer that says nothing. With any scorer, an answer that addresses a different question (checked by meaning against the question bank) has its content scores capped at the irrelevant level. |
| Live progress | Progress entries hold step labels and timings only (no CV or answer text), are visible only to the account that started the request, and expire after 10 minutes. The id is client-generated and validated. |

## Production release checklist

- Set `APP_ENV=production`, a random `SECRET_KEY` of at least 32 characters, PostgreSQL, and working SMTP credentials.
- Set `PUBLIC_APP_URL` to the public HTTPS site, `CORS_ORIGINS` to its HTTPS origin, and `ALLOWED_HOSTS` to its exact hostname.
- Set `CAPTCHA_REQUIRED=true` and provide the matching Cloudflare Turnstile site and secret keys.
- Terminate TLS at a trusted ingress, forward the original scheme/client IP correctly, and keep API/database ports private.
- Set `OPERATOR_NAME` and `CONTACT_EMAIL` (shown in the Privacy Policy and Terms) and have both documents reviewed by a lawyer.
- Schedule `scripts/backup.py` daily, copy its output off the server, and test a restore; keep `BACKUP_RETENTION_DAYS` equal to what the Privacy Policy promises.
- Point an uptime monitor at `/api/health` (503 when the database is down).
- CI runs backend tests, frontend lint/build, `npm audit`, and `pip-audit -r backend/requirements.txt` on pushes and pull requests.
