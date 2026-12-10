"""FastAPI app factory and entry point (`uv run agent-backend`)."""

from pathlib import Path

import logfire
import uvicorn
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware

from agent_backend.api import router
from agent_backend.auth import router as auth_router
from agent_backend.config import get_settings
from agent_backend.observability import setup_observability


def create_app() -> FastAPI:
    settings = get_settings()
    setup_observability(settings)

    app = FastAPI(title="Agent Backend", version="0.1.0")
    # Only answer requests addressed to this computer (see Settings.allowed_hosts).
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=settings.allowed_hosts)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.include_router(router)
    app.include_router(auth_router)
    # One trace per HTTP request, agent spans nested inside. The OAuth callback URL carries the
    # authorization code, so keep it out of traces (auth.py logs the outcome instead).
    logfire.instrument_fastapi(app, excluded_urls="/auth/callback")
    return app


app = create_app()


def run() -> None:
    settings = get_settings()
    uvicorn.run(
        "agent_backend.main:app",
        host=settings.host,
        port=settings.port,
        reload=True,
        reload_dirs=[str(Path(__file__).resolve().parent)],  # don't watch .venv
        log_config=None,  # keep our logging config (access log is disabled in observability.py)
    )


if __name__ == "__main__":
    run()
