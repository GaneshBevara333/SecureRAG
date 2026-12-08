import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import get_settings
from app.routers import auth, orgs, teams, documents, query, api_keys, admin, feedback, evals

logger = logging.getLogger(__name__)

LOCAL_DEV_ORIGINS = [
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:3000",
    "http://127.0.0.1:3000",
]


def build_allowed_origins(extra_origins: str) -> list:
    """Local dev origins plus any comma-separated origins from the CORS_ORIGINS setting."""
    extra = [o.strip().rstrip("/") for o in (extra_origins or "").split(",") if o.strip()]
    return LOCAL_DEV_ORIGINS + [o for o in extra if o not in LOCAL_DEV_ORIGINS]


_settings = get_settings()
if _settings.JWT_SECRET == "change-me":
    logger.warning("JWT_SECRET is still the default value. Set a long random JWT_SECRET before deploying.")

app = FastAPI(
    title="SecureRAG API",
    description="Multi-tenant RAG platform with retrieval-time access control",
    version="0.1.0",
)

# CORS middleware for frontend integration
app.add_middleware(
    CORSMiddleware,
    allow_origins=build_allowed_origins(_settings.CORS_ORIGINS),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health", tags=["system"])
def health_check():
    """Health check endpoint."""
    return {"status": "healthy", "service": "SecureRAG"}


# Include API routers
app.include_router(auth.router)
app.include_router(orgs.router)
app.include_router(teams.router)
app.include_router(documents.router)
app.include_router(query.router)
app.include_router(api_keys.router)
app.include_router(admin.router)
app.include_router(feedback.router)
app.include_router(evals.router)
