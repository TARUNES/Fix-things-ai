"""Application factory. One FastAPI app serves API, voice WebSocket and both web UIs."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.staticfiles import StaticFiles

from app import __version__
from app.api import admin, console, operator
from app.config import Settings, get_settings
from app.container import Container, build_container
from app.ingest.pipeline import ingest_directory
from app.obs import setup_logging
from app.seed import seed_all

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
log = logging.getLogger("fixthings")

CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
       "img-src 'self' data:; connect-src 'self' ws: wss:; worker-src 'self'; "
       "manifest-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'")


def _seed_demo(c: Container) -> None:
    if c.store.list("machines", limit=1):
        return
    log.info("empty store: loading synthetic demo data (AUTO_SEED_DEMO)")
    seed_all(c.store)
    ingest_directory(c.store, c.embedder, ROOT / "data" / "corpus")


def create_app(settings: Settings | None = None, container: Container | None = None) -> FastAPI:
    settings = settings or get_settings()
    setup_logging(settings.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        c = container or build_container(settings)
        app.state.container = c
        if settings.auto_seed_demo:
            await asyncio.to_thread(_seed_demo, c)
        stored = c.store.get("settings", "runtime") or {}
        if "retrieval_min_score" in stored:
            c.retrieval.min_score_override = stored["retrieval_min_score"]
        log.info("FixThings %s started (env=%s live=%s store=%s messenger=%s)", __version__,
                 settings.app_env, settings.live_backend, settings.store_backend,
                 settings.messenger)
        yield
        for slot in list(c.calls.values()):  # end calls cleanly on shutdown
            if slot.controller is not None:
                with contextlib.suppress(Exception):
                    await slot.controller.end("server_shutdown")

    app = FastAPI(title="FixThings", version=__version__, docs_url=None, redoc_url=None,
                  lifespan=lifespan)
    app.state.settings = settings
    if container is not None:  # tests may use the container before startup
        app.state.container = container

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        h = response.headers
        h.setdefault("X-Content-Type-Options", "nosniff")
        h.setdefault("Referrer-Policy", "no-referrer")
        h.setdefault("X-Frame-Options", "DENY")
        h.setdefault("Content-Security-Policy", CSP)
        h.setdefault("Permissions-Policy", "microphone=(self), camera=(), geolocation=()")
        if request.url.path.startswith("/api/"):
            h.setdefault("Cache-Control", "no-store")
        elif not request.url.path.endswith((".png", ".svg", ".ico")):
            h.setdefault("Cache-Control", "no-cache")  # always revalidate: deploys show instantly
        return response

    @app.get("/healthz")
    async def healthz() -> dict:
        return {"status": "ok", "version": __version__, "env": settings.app_env}

    app.include_router(operator.router)
    app.include_router(console.router)
    app.include_router(admin.router)

    # Static UIs last so API routes win. Console first: it is the longer prefix.
    if (WEB / "console").is_dir():
        app.mount("/console", StaticFiles(directory=WEB / "console", html=True), name="console")
    if (WEB / "operator").is_dir():
        app.mount("/", StaticFiles(directory=WEB / "operator", html=True), name="operator")
    return app


def _default_app() -> FastAPI:
    return create_app()


app = _default_app()
