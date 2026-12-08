"""FastAPI application entrypoint, CORS configuration, and router aggregation."""

import asyncio
from contextlib import asynccontextmanager, suppress
from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from starlette.formparsers import MultiPartParser
from app.config import configured_key, settings
from app.db.duckdb_manager import acquire_workspace, release_workspace, sweep_idle_workspaces
from app.services.export_crypto import export_cipher, signing_key
from app.models.api import HealthResponse
from app.services.upload_limits import RequestLimits
from app.routers import (
    auth_router,
    upload_router,
    profile_router,
    migrations_router,
    mapping_router,
    validation_router,
    dedup_router,
    evaluate_router,
    review_router,
    report_router,
    domains_router,
    workspace_router,
)

# A zero spool threshold keeps multipart uploads in RAM on Starlette's
# supported parser versions. Processing has no plaintext upload directory.
if hasattr(MultiPartParser, "spool_max_size"):
    MultiPartParser.spool_max_size = 0
else:
    MultiPartParser.max_file_size = 0

async def _workspace_sweep_loop():
    while True:
        await asyncio.sleep(settings.WORKSPACE_SWEEP_INTERVAL_SECONDS)
        sweep_idle_workspaces()


@asynccontextmanager
async def lifespan(app):
    if settings.secure_cookies:
        origins = [urlsplit(value) for value in settings.frontend_origins]
        if settings.DEMO_MODE or not settings.FRONTEND_ORIGIN or any(
            origin.scheme != "https" or not origin.hostname or origin.path or origin.query
            or origin.fragment or origin.username is not None for origin in origins
        ):
            raise RuntimeError("Production requires DEMO_MODE=false and an exact HTTPS FRONTEND_ORIGIN.")
        if not settings.AUTH_USERS_FILE:
            raise RuntimeError("Production requires a private AUTH_USERS_FILE.")
        configured_key("SESSION_SECRET_KEY")
        signing_key(configured_key("REPORT_SIGNING_KEY"))
        export_cipher(settings.EXPORT_ENCRYPTION_KEY)
    sweep_task = asyncio.create_task(_workspace_sweep_loop())
    try:
        yield
    finally:
        sweep_task.cancel()
        with suppress(asyncio.CancelledError):
            await sweep_task


app = FastAPI(
    title="Migration Copilot API",
    description="AI-Verified Dealership Data Migration: Safe Division of Work, Privacy Wall, and Deterministic Financial Proof.",
    version="1.0.0",
    lifespan=lifespan,
    docs_url=None if settings.secure_cookies else "/docs",
    redoc_url=None if settings.secure_cookies else "/redoc",
    openapi_url=None if settings.secure_cookies else "/openapi.json",
)


@app.middleware("http")
async def protect_in_flight_workspace(request: Request, call_next):
    acquired = [seg for seg in request.url.path.split("/") if seg and acquire_workspace(seg)]
    try:
        return await call_next(request)
    finally:
        for seg in acquired:
            release_workspace(seg)


app.add_middleware(RequestLimits)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.frontend_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH"],
    allow_headers=["Content-Type", "X-CSRF-Token"],
    expose_headers=["X-CSRF-Token"],
)

app.include_router(auth_router.router)
app.include_router(upload_router.router)
app.include_router(profile_router.router)
app.include_router(migrations_router.router)
app.include_router(mapping_router.router)
app.include_router(validation_router.router)
app.include_router(dedup_router.router)
app.include_router(evaluate_router.router)
app.include_router(review_router.router)
app.include_router(domains_router.router)
app.include_router(report_router.router)
app.include_router(workspace_router.router)

@app.get("/health", response_model=HealthResponse)
async def health_check():
    return {"status": "healthy"}
