"""FastAPI application entrypoint, CORS configuration, and router aggregation."""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.formparsers import MultiPartParser
from app.config import settings
from app.models.api import HealthResponse
from app.services.ai_provider import model_name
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
    workspace_router,
)

# A zero spool threshold keeps multipart uploads in RAM on Starlette's
# supported parser versions. Processing has no plaintext upload directory.
if hasattr(MultiPartParser, "spool_max_size"):
    MultiPartParser.spool_max_size = 0
else:
    MultiPartParser.max_file_size = 0

app = FastAPI(
    title="Migration Copilot API",
    description="AI-Verified Dealership Data Migration: Safe Division of Work, Privacy Wall, and Deterministic Financial Proof.",
    version="1.0.0"
)

# CORS Configuration
origins = [
    settings.FRONTEND_ORIGIN,
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:3000",
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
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
app.include_router(report_router.router)
app.include_router(workspace_router.router)

@app.get("/health", response_model=HealthResponse)
async def health_check():
    return {
        "status": "healthy",
        "app_env": settings.APP_ENV,
        "ai_mode": settings.AI_MODE,
        "demo_mode": settings.DEMO_MODE,
        "anthropic_model": settings.ANTHROPIC_MODEL,
        "ai_provider": settings.AI_PROVIDER,
        "ai_model": model_name()
    }
