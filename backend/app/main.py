from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.config import settings
from app.routers import admin, auth, dashboard, interviews, profile, resumes, roles, syllabi
from app.services import question_bank, questions, reports
from app.services.seed import seed_roles
from app.database import SessionLocal

@asynccontextmanager
async def lifespan(_: FastAPI):
    db = SessionLocal()
    try:
        seed_roles(db)
        question_bank.seed(db)
    finally:
        db.close()
    questions.resume_unfinished()
    reports.resume_pending_summaries()
    yield


is_production = settings.app_env.lower() in {"production", "prod"}
app = FastAPI(
    title=settings.app_name,
    lifespan=lifespan,
    docs_url=None if is_production else "/docs",
    redoc_url=None if is_production else "/redoc",
    openapi_url=None if is_production else "/openapi.json",
)

app.add_middleware(
    TrustedHostMiddleware,
    allowed_hosts=[*settings.allowed_host_list, "localhost", "127.0.0.1"] if is_production else ["*"],
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-Progress-Id"],
)


@app.middleware("http")
async def security_headers(request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "camera=(self), microphone=(self), geolocation=()"
    response.headers["Cross-Origin-Opener-Policy"] = "same-origin"
    if request.url.scheme == "https":
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    return response

app.include_router(auth.router)
app.include_router(profile.router)
app.include_router(resumes.router)
app.include_router(syllabi.router)
app.include_router(roles.router)
app.include_router(interviews.router)
app.include_router(dashboard.router)
app.include_router(admin.router)


