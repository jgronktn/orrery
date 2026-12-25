"""FastAPI application entry point."""
from __future__ import annotations

import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from orrery_lib.observability import configure_observability

from .admin import router as admin_router
from .agents import router as agents_router
from .approvals import router as approvals_router
from .auth import router as auth_router
from .config import settings
from .db import SessionLocal, engine
from .engineering.parts import router as engineering_router
from .files import router as files_router
from .functions import provision_folders, provision_streams
from .functions_api import home_router
from .functions_api import router as functions_router
from .internal import router as internal_router
from .labels import sync_labels
from .ops import internal_router as ops_internal_router
from .ops import router as ops_router
from .projects import router as projects_router
from .transfer import router as transfer_router
from .vault import router as vault_router

logging.basicConfig(level=logging.INFO)

app = FastAPI(title="Orrery Backend", version="0.1.0")

# Observability: trace the FastAPI request → agent HTTP call → Postgres queries
# as one tree. Inert until LOGFIRE_TOKEN is set. (PydanticAI itself is
# instrumented inside the agent services, where the agent loop runs.)
# FastAPI instrumentation requires fastapi<0.137 — see web/backend/pyproject.toml.
configure_observability("orrery-backend", app=app, engine=engine)


@app.on_event("startup")
def _provision() -> None:
    """Auto-provision one perpetual stream per active function, and bring the
    search index's function labels up to date."""
    db = SessionLocal()
    try:
        provision_streams(db)
        provision_folders()
        try:
            sync_labels(db)
        except Exception:  # search store down: serve anyway, retry next start
            logging.getLogger("orrery.labels").exception("could not sync search labels")
    finally:
        db.close()

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "service": "backend", "env": settings.env}


app.include_router(auth_router)
app.include_router(admin_router)
app.include_router(projects_router)
app.include_router(functions_router)
app.include_router(home_router)
app.include_router(agents_router)
app.include_router(approvals_router)
app.include_router(internal_router)
app.include_router(files_router)
app.include_router(vault_router)
app.include_router(transfer_router)
app.include_router(engineering_router)
app.include_router(ops_router)
app.include_router(ops_internal_router)
