import os

import pytest

# Tests never call a real LLM or need OAuth sign-in; set before settings are first loaded.
os.environ["AGENT_MODEL"] = "test"
# FastAPI's TestClient sends "Host: testserver".
os.environ["ALLOWED_HOSTS"] = '["127.0.0.1", "localhost", "testserver"]'
# Don't send test traces to Phoenix/any OTel collector configured in .env (.env never
# overrides variables that are already set).
for signal in ("TRACES", "METRICS", "LOGS"):
    os.environ[f"OTEL_{signal}_EXPORTER"] = "none"


@pytest.fixture(autouse=True)
def app_settings(monkeypatch, tmp_path):
    """Isolate settings per test: OAuth files and the chat DB go to tmp_path. Call it to override env values."""
    from agent_backend.config import get_settings
    from agent_backend.models import reset_models

    monkeypatch.setenv("OAUTH_DIR", str(tmp_path))
    monkeypatch.setenv("CONVERSATIONS_DB", str(tmp_path / "conversations.db"))

    def _apply(**env):
        for key, value in env.items():
            monkeypatch.setenv(key, value)
        get_settings.cache_clear()
        reset_models()

    _apply()
    yield _apply
    get_settings.cache_clear()
    reset_models()
