"""Resolve a model name (AGENT_MODEL or one of AVAILABLE_MODELS) into something
`agent.run(model=...)` accepts.

* "openai-chatgpt:<model>" - OpenAI OAuth: the user signs in through the web app
                             (see auth.py); usage comes from their ChatGPT plan.
* "ollama:<model>"         - a local Ollama server at OLLAMA_BASE_URL, e.g. "ollama:qwen3:4b".
                             Nothing connects to it until a model run uses it.
* anything else            - a plain PydanticAI model string, e.g. "openai:gpt-6.2-sol"
                             with OPENAI_API_KEY, "anthropic:..." with ANTHROPIC_API_KEY.

The user may pick any model in `available_models()`; AGENT_MODEL is the default.
"""

from functools import lru_cache

from pydantic_ai.models import Model
from pydantic_ai.models.openai import OpenAIChatModel, OpenAIResponsesModel
from pydantic_ai.providers.ollama import OllamaProvider
from pydantic_ai.providers.openai_chatgpt import OpenAIChatGPTProvider

from agent_backend.auth import credential_source, load_credentials
from agent_backend.config import get_settings

OAUTH_PREFIX = "openai-chatgpt:"
OLLAMA_PREFIX = "ollama:"
# How each kind of model is paid for / where it runs, shown next to its name in the app.
_SOURCES = {
    OAUTH_PREFIX: "ChatGPT plan",
    "openai:": "OpenAI API key",
    OLLAMA_PREFIX: "Ollama (local)",
}


class NotSignedInError(RuntimeError):
    pass


class UnknownModelError(ValueError):
    pass


def available_models() -> list[str]:
    """The models the user may choose from: AGENT_MODEL (the default) first."""
    settings = get_settings()
    return list(dict.fromkeys([settings.agent_model, *settings.available_models]))


def default_model() -> str:
    return get_settings().agent_model


def resolve(name: str | None) -> str:
    """The model to use: `name` if it's one of the available models, the default when empty."""
    if not name:
        return default_model()
    if name not in available_models():
        raise UnknownModelError(f"Model {name!r} is not available. Choose one of the list.")
    return name


def label(name: str) -> str:
    """A short display name, e.g. "gpt-6.1-sol · ChatGPT plan"."""
    for prefix, source in _SOURCES.items():
        if name.startswith(prefix):
            return f"{name.removeprefix(prefix)} · {source}"
    return name


def uses_oauth(name: str | None = None) -> bool:
    return (name or default_model()).startswith(OAUTH_PREFIX)


def needs_sign_in() -> bool:
    """True when any available model runs on the ChatGPT plan (so the app offers sign-in)."""
    return any(uses_oauth(m) for m in available_models())


@lru_cache
def _chatgpt_provider() -> OpenAIChatGPTProvider:
    """One provider for every ChatGPT-plan model, so a single owner refreshes the tokens."""
    creds = load_credentials()
    if creds is None:
        raise NotSignedInError("Not signed in to OpenAI. Use 'Sign in with ChatGPT' in the app.")
    if not creds.plan_usage_granted:
        raise NotSignedInError(
            "Signed in, but ChatGPT plan usage was not granted to this app. Sign in again and allow it."
        )
    return OpenAIChatGPTProvider(credential_source=credential_source())


@lru_cache
def _build(name: str) -> Model | str:
    if name.startswith(OLLAMA_PREFIX):  # building it doesn't connect; a run does
        provider = OllamaProvider(base_url=get_settings().ollama_base_url)
        return OpenAIChatModel(name.removeprefix(OLLAMA_PREFIX), provider=provider)
    if not uses_oauth(name):
        return name
    return OpenAIResponsesModel(name.removeprefix(OAUTH_PREFIX), provider=_chatgpt_provider())


def get_model(name: str | None = None) -> Model | str:
    """The model to pass to `agent.run(model=...)`; `name` defaults to AGENT_MODEL.
    Raises UnknownModelError for a model that isn't available, NotSignedInError when a
    ChatGPT-plan model is used without sign-in."""
    return _build(resolve(name))


def reset_models() -> None:
    """Forget built models and the provider (after sign-in/out or a settings change)."""
    _build.cache_clear()
    _chatgpt_provider.cache_clear()
