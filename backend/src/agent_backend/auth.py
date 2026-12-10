"""OpenAI OAuth ("Sign in with ChatGPT") handled entirely by the backend.

Flow (browser-driven, works with any frontend):
  1. Frontend links the browser to  GET {backend}/auth/login
  2. Backend redirects to OpenAI's sign-in page; the user approves *this app* by name
     (OpenAI registers an OAuth client per app + ChatGPT account; usage can be capped per app
     in ChatGPT settings).
  3. OpenAI redirects to  GET {backend}/auth/callback  (must be http://127.0.0.1:PORT/auth/callback)
  4. Backend exchanges the code, stores the credentials on disk (outside the repo) and redirects
     the browser back to FRONTEND_URL (or to `?return_to=` on /auth/login, if that is one of the
     allowed frontends in CORS_ORIGINS).
Tokens never reach the frontend. The provider refreshes them automatically and saves each refresh.

Local/personal use only: offering plan usage in a paid or hosted app needs OpenAI approval.
See https://pydantic.dev/docs/ai/models/openai-chatgpt/
"""

import dataclasses
import json
import logging
import uuid
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import RedirectResponse
from pydantic import BaseModel
from pydantic_ai.providers.openai_chatgpt import (
    OpenAIChatGPTCredentials,
    OpenAIChatGPTCredentialSource,
    OpenAIChatGPTOAuthFlow,
)

from agent_backend.config import get_settings

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/auth", tags=["auth"])

# Login attempts in progress, keyed by OAuth `state` (CSRF token). Holds the PKCE verifier.
_pending_flows: dict[str, OpenAIChatGPTOAuthFlow] = {}
# Where to send the browser after each login attempt (one of the allowed frontends).
_return_to: dict[str, str] = {}


# --- Storage -------------------------------------------------------------------------------


def _credentials_path() -> Path:
    return get_settings().oauth_dir / "openai_chatgpt_credentials.json"


def _registration_path() -> Path:
    # Survives sign-out: lets the next sign-in reuse the same app registration on OpenAI's side.
    return get_settings().oauth_dir / "openai_chatgpt_registration.json"


def _write_private(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")
    path.chmod(0o600)


def _load_registration() -> dict:
    path = _registration_path()
    reg = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    if "host_id" not in reg:  # stable, opaque id for this installation
        reg["host_id"] = uuid.uuid4().urn
        _write_private(path, reg)
    return reg


class FileCredentialSource(OpenAIChatGPTCredentialSource):
    """Credentials as a JSON file. Refresh tokens are single-use, so the provider calls save()
    after every refresh to keep the file current."""

    def __init__(self, path: Path) -> None:
        self.path = path

    async def load(self) -> OpenAIChatGPTCredentials:
        return OpenAIChatGPTCredentials(**json.loads(self.path.read_text(encoding="utf-8")))

    async def save(self, credentials: OpenAIChatGPTCredentials) -> None:
        _write_private(self.path, dataclasses.asdict(credentials))
        reg = _load_registration()
        if reg.get("client_id") != credentials.client_id:
            _write_private(_registration_path(), {**reg, "client_id": credentials.client_id})


def credential_source() -> FileCredentialSource:
    return FileCredentialSource(_credentials_path())


def load_credentials() -> OpenAIChatGPTCredentials | None:
    path = _credentials_path()
    if not path.exists():
        return None
    return OpenAIChatGPTCredentials(**json.loads(path.read_text(encoding="utf-8")))


# --- Endpoints -----------------------------------------------------------------------------


class AuthStatus(BaseModel):
    required: bool  # False when AGENT_MODEL uses an API key instead of OAuth
    signed_in: bool
    plan_usage_granted: bool
    login_url: str


@router.get("/status", response_model=AuthStatus)
async def status() -> AuthStatus:
    from agent_backend.models import needs_sign_in  # local import avoids a cycle

    creds = load_credentials()
    return AuthStatus(
        required=needs_sign_in(),
        signed_in=creds is not None,
        plan_usage_granted=bool(creds and creds.plan_usage_granted),
        login_url=f"{get_settings().public_backend_url}/auth/login",
    )


def _allowed_return(url: str | None) -> str:
    """The frontend to return to: `url` if it belongs to an allowed frontend, else the default.
    (Never redirect to arbitrary sites - that would be an open redirect.)"""
    settings = get_settings()
    if url:
        origin = "/".join(url.split("/")[:3])  # scheme://host:port
        if origin in {*settings.cors_origins, settings.frontend_url.rstrip("/")}:
            return url
    return settings.frontend_url


def _with_param(url: str, param: str) -> str:
    """Add a query parameter to a URL, before any #fragment."""
    base, hash_, fragment = url.partition("#")
    return f"{base}{'&' if '?' in base else '?'}{param}{hash_}{fragment}"


@router.get("/login")
async def login(consent: bool = False, return_to: str | None = None) -> RedirectResponse:
    """Redirect the browser to OpenAI's sign-in page; afterwards back to `return_to` (an
    allowed frontend URL) or FRONTEND_URL."""
    settings = get_settings()
    reg = _load_registration()
    flow = OpenAIChatGPTOAuthFlow(
        app_name=settings.oauth_app_name,
        host_id=reg["host_id"],
        client_id=reg.get("client_id"),
        redirect_uri=f"http://127.0.0.1:{settings.port}/auth/callback",
    )
    _pending_flows[flow.state] = flow
    _return_to[flow.state] = _allowed_return(return_to)
    extra = {"prompt": "consent"} if consent else None
    logger.info("Starting OpenAI sign-in (reusing registration: %s)", bool(reg.get("client_id")))
    return RedirectResponse(flow.authorization_url(extra_params=extra))


@router.get("/callback")
async def callback(
    state: str,
    code: str | None = None,
    client_id: str | None = None,
    error: str | None = None,
) -> RedirectResponse:
    """OpenAI redirects here after sign-in; exchange the code and return to the frontend."""
    flow = _pending_flows.pop(state, None)
    if flow is None:
        raise HTTPException(400, "Unknown or expired sign-in attempt. Please sign in again.")
    frontend = _return_to.pop(state, None) or get_settings().frontend_url
    if error or not code:
        logger.warning("OpenAI sign-in failed: %s", error)
        return RedirectResponse(_with_param(frontend, f"auth_error={error or 'no_code'}"))

    credentials = await flow.exchange_code(code, client_id=client_id)
    await credential_source().save(credentials)
    _reset_model()
    logger.info("OpenAI sign-in complete (plan usage granted: %s)", credentials.plan_usage_granted)
    return RedirectResponse(_with_param(frontend, "signed_in=1"))


@router.post("/logout")
async def logout() -> dict[str, bool]:
    _credentials_path().unlink(missing_ok=True)
    _reset_model()
    logger.info("Signed out of OpenAI")
    return {"signed_in": False}


def _reset_model() -> None:
    from agent_backend.models import reset_models

    reset_models()  # next request builds a provider with the new credentials
