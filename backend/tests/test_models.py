import asyncio

import pytest
from agent_backend.auth import credential_source
from agent_backend.models import NotSignedInError, get_model, uses_oauth
from pydantic_ai.models.openai import OpenAIResponsesModel

from tests.helpers import make_credentials


def test_api_key_model_passes_through(app_settings):
    app_settings(AGENT_MODEL="openai:gpt-6.2-sol")
    assert not uses_oauth()
    assert get_model() == "openai:gpt-6.2-sol"


def test_oauth_not_signed_in(app_settings):
    app_settings(AGENT_MODEL="openai-chatgpt:gpt-6.1-sol")
    assert uses_oauth()
    with pytest.raises(NotSignedInError, match="Not signed in"):
        get_model()


def test_oauth_without_plan_usage(app_settings):
    app_settings(AGENT_MODEL="openai-chatgpt:gpt-6.1-sol")
    asyncio.run(credential_source().save(make_credentials(plan_usage=False)))
    with pytest.raises(NotSignedInError, match="plan usage"):
        get_model()


def test_oauth_signed_in(app_settings):
    app_settings(AGENT_MODEL="openai-chatgpt:gpt-6.1-sol")
    creds = make_credentials()
    asyncio.run(credential_source().save(creds))
    assert asyncio.run(credential_source().load()) == creds
    model = get_model()
    assert isinstance(model, OpenAIResponsesModel)
    assert model.model_name == "gpt-6.1-sol"
