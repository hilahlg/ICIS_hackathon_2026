"""Choosing the model - fake models only, no real LLM."""

import asyncio

import pytest
from agent_backend import api, models
from agent_backend.agents import coach, extractor
from agent_backend.auth import credential_source
from agent_backend.main import app
from fastapi.testclient import TestClient
from pydantic_ai.models.openai import OpenAIResponsesModel
from pydantic_ai.models.test import TestModel

from tests.helpers import make_credentials
from tests.test_projects import EXTRACTION, structured, upload

client = TestClient(app)
CHOICES = '["test", "openai:gpt-other"]'


@pytest.fixture
def used_models(monkeypatch):
    """Record which model names the issue chat asks for (TestModel still answers)."""
    names = []

    def fake_get_model(name=None):
        names.append(models.resolve(name))
        return TestModel(custom_output_text="ok")

    monkeypatch.setattr(api, "get_model", fake_get_model)
    return names


def test_model_list_has_the_default_first(app_settings):
    app_settings(AGENT_MODEL="openai-chatgpt:gpt-6.1-sol", AVAILABLE_MODELS=CHOICES)
    body = client.get("/api/models").json()
    assert body["default"] == "openai-chatgpt:gpt-6.1-sol"
    assert [m["id"] for m in body["models"]] == [
        "openai-chatgpt:gpt-6.1-sol",
        "test",
        "openai:gpt-other",
    ]
    assert body["models"][0]["label"] == "gpt-6.1-sol · ChatGPT plan"
    assert body["models"][2]["label"] == "gpt-other · OpenAI API key"


def test_unknown_model_is_refused(app_settings):
    app_settings(AVAILABLE_MODELS=CHOICES)
    with pytest.raises(models.UnknownModelError):
        models.get_model("openai:not-in-the-list")


def test_project_keeps_its_model_and_chat_may_choose_another(app_settings, used_models):
    app_settings(AVAILABLE_MODELS=CHOICES)
    with extractor.override(model=structured(EXTRACTION)):
        project = upload(model="openai:gpt-other")
    assert project["model"] == "openai:gpt-other"
    url = f"/api/projects/{project['id']}/issues/1/chat/stream"
    with coach.override(model=TestModel(custom_output_text="ok")):
        client.post(url, json={"message": "hi"})
        client.post(url, json={"message": "hi", "model": "test"})
    # checked at upload, then the project's model, then the one chosen for the chat
    assert used_models == ["openai:gpt-other", "openai:gpt-other", "test"]


def test_chatgpt_models_share_one_provider(app_settings):
    app_settings(
        AGENT_MODEL="openai-chatgpt:gpt-6.1-sol",
        AVAILABLE_MODELS='["openai-chatgpt:gpt-6.2-sol"]',
    )
    asyncio.run(credential_source().save(make_credentials()))
    a = models.get_model()
    b = models.get_model("openai-chatgpt:gpt-6.2-sol")
    assert isinstance(a, OpenAIResponsesModel) and isinstance(b, OpenAIResponsesModel)
    assert (a.model_name, b.model_name) == ("gpt-6.1-sol", "gpt-6.2-sol")
    assert a._provider is b._provider  # one owner refreshes the tokens


def test_sign_in_is_offered_when_any_model_needs_it(app_settings):
    app_settings(AVAILABLE_MODELS='["openai:gpt-other"]')
    assert client.get("/auth/status").json()["required"] is False
    app_settings(AVAILABLE_MODELS='["openai-chatgpt:gpt-6.1-sol"]')
    assert client.get("/auth/status").json()["required"] is True
