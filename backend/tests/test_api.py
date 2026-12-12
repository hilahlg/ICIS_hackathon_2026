"""API basics - no real LLM calls, no API key needed."""

from agent_backend.main import app
from fastapi.testclient import TestClient

client = TestClient(app)


def test_requests_for_other_host_names_are_refused():
    # A website that points its own name at 127.0.0.1 (DNS rebinding) sends its own Host.
    assert client.get("/api/projects", headers={"Host": "evil.example"}).status_code == 400
    assert client.get("/health", headers={"Host": "127.0.0.1:8100"}).status_code == 200


def test_health():
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


def test_app_starts_up():
    """Run the real startup (lifespan), as `uv run agent-backend` does. Catches library
    combinations that only break at startup (e.g. tracing instrumentation)."""
    with TestClient(app) as started:
        assert started.get("/health").status_code == 200
