from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from app.core.config import get_settings
from app.db.base import Base
from app.db.seed import seed_demo_workspace
from app.db.session import AsyncSessionLocal, async_engine
from app.routers import (
    assistant,
    auth,
    items,
    knowledge,
    mapping_templates,
    reconciliations,
    uploads,
    vendors,
)

settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    if settings.ENVIRONMENT in {"development", "local"}:
        async with async_engine.begin() as conn:
            await conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
            await conn.run_sync(Base.metadata.create_all)
            await conn.execute(
                text(
                    "ALTER TABLE users ADD COLUMN IF NOT EXISTS chat_retention_days INTEGER NOT NULL DEFAULT 30"
                )
            )
        if settings.SEED_DEMO_WORKSPACE:
            async with AsyncSessionLocal() as db:
                await seed_demo_workspace(db)
    yield


app = FastAPI(
    title="GST Invoice Reconciliation Platform API",
    version="0.1.0",
    description="Multi-tenant GST reconciliation with deterministic matching & LangGraph HITL AI agents",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router)
app.include_router(mapping_templates.router)
app.include_router(uploads.router)
app.include_router(reconciliations.router)
app.include_router(items.router)
app.include_router(vendors.router)
app.include_router(assistant.router)
app.include_router(knowledge.router)


@app.get("/health")
async def health():
    return {"status": "ok", "environment": settings.ENVIRONMENT}
