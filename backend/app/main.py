import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.config import settings
from app.db import SessionLocal, init_db
from app.engine.manager import RunManager
from app.routes import alerts, auth, extension, healing, profiles, runs, sites, workflows
from app.scheduler import WorkflowScheduler

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    app.state.run_manager = RunManager(SessionLocal)
    app.state.scheduler = WorkflowScheduler(app.state.run_manager)
    app.state.scheduler.start()
    try:
        yield
    finally:
        app.state.scheduler.shutdown()


app = FastAPI(
    title="Resilient Browser Automation & Form Extension API",
    version="1.0.0",
    description=(
        "Hybrid deterministic-first Playwright automation backend with escalating self-healing, "
        "DOM pruning, human-in-the-loop takeover, and privacy-first Chrome Extension form mapping."
    ),
    lifespan=lifespan,
)

# Local dashboard & extension origins
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Static serving for failure/healing screenshots, DOM snapshots, diffs, and downloads
app.mount("/artifacts", StaticFiles(directory=str(settings.ARTIFACTS_DIR)), name="artifacts")

app.include_router(auth.router)
app.include_router(sites.router)
app.include_router(alerts.router)
app.include_router(profiles.router)
app.include_router(workflows.router)
app.include_router(runs.router)
app.include_router(healing.router)
app.include_router(extension.router)


@app.get("/health", tags=["System"])
def health():
    return {
        "status": "ok",
        "llm_provider": settings.LLM_PROVIDER,
        "llm_fallback": settings.LLM_FALLBACK,
        "max_concurrent_runs": settings.MAX_CONCURRENT_RUNS,
        "mock_portal_url": settings.MOCK_PORTAL_URL,
    }
