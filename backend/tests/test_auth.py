from urllib.parse import parse_qs, urlsplit

from agent_backend import auth
from agent_backend.main import app
from fastapi.testclient import TestClient
from pydantic_ai.providers.openai_chatgpt import OpenAIChatGPTOAuthFlow

from tests.helpers import make_credentials

client = TestClient(app, follow_redirects=False)


def _start_login(**params) -> dict[str, str]:
    resp = client.get("/auth/login", params=params)
    assert resp.status_code == 307
    query = parse_qs(urlsplit(resp.headers["location"]).query)
    return {k: v[0] for k, v in query.items()}


def test_status_signed_out(app_settings):
    app_settings(AGENT_MODEL="openai-chatgpt:gpt-6.1-sol")
    body = client.get("/auth/status").json()
    assert body == {
        "required": True,
        "signed_in": False,
        "plan_usage_granted": False,
        "login_url": "http://127.0.0.1:8100/auth/login",
    }


def test_login_redirects_to_openai():
    params = _start_login()
    assert params["redirect_uri"] == "http://127.0.0.1:8100/auth/callback"
    assert params["agent_name_hint"] == "Hackathon Agent"
    assert params["state"] in auth._pending_flows


def test_callback_success_signs_in(app_settings, monkeypatch):
    app_settings(AGENT_MODEL="openai-chatgpt:gpt-6.1-sol")

    async def fake_exchange(self, code, *, client_id=None):
        assert code == "the-code"
        return make_credentials()

    monkeypatch.setattr(OpenAIChatGPTOAuthFlow, "exchange_code", fake_exchange)
    state = _start_login()["state"]

    resp = client.get("/auth/callback", params={"state": state, "code": "the-code"})
    assert resp.status_code == 307
    assert resp.headers["location"] == "http://127.0.0.1:8602?signed_in=1"
    status = client.get("/auth/status").json()
    assert status["signed_in"] and status["plan_usage_granted"]

    # Next sign-in reuses the app registration (client_id) instead of registering again.
    assert _start_login()["client_id"] == "client-123"

    client.post("/auth/logout")
    assert client.get("/auth/status").json()["signed_in"] is False


def test_callback_error_returns_to_frontend():
    state = _start_login()["state"]
    resp = client.get("/auth/callback", params={"state": state, "error": "access_denied"})
    assert resp.headers["location"] == "http://127.0.0.1:8602?auth_error=access_denied"


def test_login_returns_to_an_allowed_frontend():
    state = _start_login(return_to="http://localhost:8602/#r=abc")["state"]
    resp = client.get("/auth/callback", params={"state": state, "error": "access_denied"})
    assert resp.headers["location"] == "http://localhost:8602/?auth_error=access_denied#r=abc"


def test_login_never_returns_to_other_sites():
    state = _start_login(return_to="https://evil.example/phish")["state"]
    resp = client.get("/auth/callback", params={"state": state, "error": "access_denied"})
    assert resp.headers["location"].startswith("http://127.0.0.1:8602?")


def test_callback_unknown_state_rejected():
    resp = client.get("/auth/callback", params={"state": "bogus", "code": "x"})
    assert resp.status_code == 400


def test_upload_requires_sign_in(app_settings):
    app_settings(AGENT_MODEL="openai-chatgpt:gpt-6.1-sol")
    doc = {"filename": "a.txt", "data": "aGk="}
    review = {**doc, "role": "Reviewer", "label": "R1"}
    resp = client.post("/api/projects", json={"paper": doc, "reviews": [review]})
    assert resp.status_code == 401
