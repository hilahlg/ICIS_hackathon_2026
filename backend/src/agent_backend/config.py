"""Application settings, loaded from environment variables and the repo-root .env file.

Every setting here can be set in `.env` (upper-case name, e.g. AGENT_MODEL=...). Document each
new setting in `.env.example`.
"""

from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv
from pydantic_settings import BaseSettings, SettingsConfigDict

# Repo root (backend/src/agent_backend/config.py -> ../../../..)
ROOT_DIR = Path(__file__).resolve().parents[3]
ENV_FILE = ROOT_DIR / ".env"
# Local data outside the repo: OAuth tokens and the chat database.
DATA_DIR = Path.home() / ".hackathon-agent"

# Export .env into os.environ too, so provider SDKs (OpenAI, Anthropic, ...) and
# Logfire pick up their own keys (OPENAI_API_KEY, LOGFIRE_TOKEN, ...) without extra wiring.
load_dotenv(ENV_FILE)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ENV_FILE, extra="ignore")

    # Two ways to reach OpenAI:
    #   "openai-chatgpt:gpt-6.1-sol" -> OpenAI OAuth: sign in with ChatGPT in the web app
    #   "openai:gpt-6.2-sol"         -> API key in OPENAI_API_KEY
    # Other providers: "anthropic:...", "google-gla:..." + that provider's API key env var.
    agent_model: str = "openai-chatgpt:gpt-6.1-sol"
    # Models the user can pick in the app (per chat). AGENT_MODEL is always included, as the
    # default. Same formats as AGENT_MODEL.
    available_models: list[str] = [
        "openai-chatgpt:gpt-6.1-sol",
        "openai-chatgpt:gpt-6.1-terra",
        "openai-chatgpt:gpt-6.2-sol",
        "openai-chatgpt:gpt-6.2-astra",
    ]

    # OpenAI OAuth
    oauth_app_name: str = "Hackathon Agent"  # shown to the user on OpenAI's consent page
    oauth_dir: Path = DATA_DIR  # tokens stored here, outside the repo

    # Projects and issue chats (SQLite), so they survive backend restarts.
    conversations_db: Path = DATA_DIR / "conversations.db"

    # Issue ranking (see projects.py): score = severity x source weight x author weight.
    editor_weight: float = 1.5  # an AE/SE raised the issue
    reviewer_weight: float = 1.0  # only reviewers raised it
    author_more_weight: float = 1.3  # the author finds it more important
    author_less_weight: float = 0.7  # the author finds it less important (or disagrees)

    service_name: str = "agent-backend"
    environment: str = "local"
    log_level: str = "INFO"

    host: str = "127.0.0.1"
    port: int = 8100
    # Origins allowed to call the API from a browser (the web/ UI on :8602, other frontends).
    # Sign-in may also send the browser back to any of these (?return_to=).
    cors_origins: list[str] = [
        "http://localhost:8602",
        "http://127.0.0.1:8602",
        "http://localhost:5173",
    ]
    # Host names the API answers to. Anything else is refused, which stops "DNS rebinding"
    # (a website pointing its own name at 127.0.0.1 to get around CORS).
    allowed_hosts: list[str] = ["127.0.0.1", "localhost"]
    # Where the browser is sent back after sign-in, unless ?return_to= says otherwise.
    frontend_url: str = "http://127.0.0.1:8602"

    @property
    def public_backend_url(self) -> str:
        # Must be 127.0.0.1: OpenAI only accepts http://127.0.0.1:PORT/auth/callback.
        return f"http://127.0.0.1:{self.port}"


@lru_cache
def get_settings() -> Settings:
    return Settings()
