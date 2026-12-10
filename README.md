# Hackathon template

A starter for building an AI agent app fast: a [PydanticAI](https://ai.pydantic.dev) agent
behind a [FastAPI](https://fastapi.tiangolo.com) HTTP API, and a plain HTML/CSS/JS chat UI (no
build step, no Node). Clone it, sign in, chat, then replace the example agent and tools with
your own.

What's already set up:

- **Chat UI** (`web/`): conversation list, new chat, replies that stream in word by word, a
  model picker, sign-in state, file upload (images, PDFs, Office files, text/code).
- **Any model** (`models.py`): "Sign in with ChatGPT" (uses your ChatGPT plan, no API key) or
  any PydanticAI provider with an API key (OpenAI, Anthropic, Google, ...). Users pick per chat.
- **Conversations saved** in SQLite, so they survive restarts.
- **Tracing** of every agent run, model call and tool call: console, a local
  [Arize Phoenix](https://phoenix.arize.com) viewer, or [Logfire](https://logfire.pydantic.dev).
- **Safe local defaults**: everything binds to `127.0.0.1`, CORS and a Host allow-list on the
  API, OAuth tokens stored outside the repo and scrubbed from traces.
- **Tests** that never call a real LLM, plus ruff for lint/format.

## Prerequisites

- Windows with PowerShell (macOS/Linux work too; use the manual run commands).
- [uv](https://docs.astral.sh/uv/getting-started/installation/). It installs Python 3.12 for you;
  you don't need Python installed. Install uv in PowerShell with:

  ```powershell
  powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
  ```

- A ChatGPT account (for "Sign in with ChatGPT"), or an API key for a model provider.

No Node.js needed.

## Setup

1. Clone and enter the repo:

   ```powershell
   git clone <this repository> my-project
   cd my-project
   ```

2. Install everything (creates `.venv`, installs Python if needed):

   ```powershell
   uv sync --all-packages
   ```

3. Create your settings file:

   ```powershell
   copy .env.example .env
   ```

4. Choose how to reach a model (in `.env`):
   - **ChatGPT plan (default):** nothing to set. When you open the app, click
     **Sign in with ChatGPT**. Tokens are stored in `~/.hackathon-agent/`, outside the repo.
   - **API key:** set `AGENT_MODEL` and `AVAILABLE_MODELS` to API-key models and add the key,
     e.g. `AGENT_MODEL=openai:gpt-6.2-sol`, `AVAILABLE_MODELS=["openai:gpt-6.2-sol"]`,
     `OPENAI_API_KEY=sk-...`. For other providers see [Add a provider](#add-a-provider).

## Run

**Easiest (Windows):** double-click `start.bat`. It starts the backend and the web UI, each in
its own window, and opens http://127.0.0.1:8502. Close the windows to stop.

Or by hand, in two terminals:

```powershell
uv run agent-backend          # API on http://127.0.0.1:8000 (interactive docs at /docs)
```

```powershell
uv run python web/serve.py    # web UI on http://127.0.0.1:8502
```

Both reload on their own: the backend restarts when Python files change; the web UI has caching
off, so reload the page after editing `web/`.

Claude Code users: `.claude/launch.json` defines `backend`, `web` and `traces` (Phoenix) for the
preview tools.

## Project layout

```
.
├── pyproject.toml          # uv workspace root + dev tools (pytest, ruff) and their config
├── .env.example            # copy to .env (git-ignored)
├── start.bat               # starts backend + web UI, opens the browser
├── backend/                # FastAPI + PydanticAI + Logfire (package agent_backend, src layout)
│   ├── pyproject.toml
│   ├── src/agent_backend/
│   │   ├── config.py         # all settings (from env / .env)
│   │   ├── agent.py          # the agent: instructions + list of tools
│   │   ├── tools/            # tools the agent can call (example.py = placeholders)
│   │   ├── models.py         # model name -> model (API key or ChatGPT OAuth); model choice
│   │   ├── auth.py           # "Sign in with ChatGPT": /auth/login, /callback, /status, /logout
│   │   ├── api.py            # HTTP contract: /health, /api/models, /api/chat(/stream), /api/conversations
│   │   ├── files.py          # uploaded files -> prompt content
│   │   ├── store.py          # conversations in SQLite
│   │   ├── observability.py  # logging + tracing setup
│   │   └── main.py           # FastAPI app (CORS, Host allow-list) + `agent-backend` entry point
│   └── tests/
└── web/                    # chat UI - plain HTML/CSS/JS, no build
    ├── index.html, styles.css, app.js
    ├── config.js           # BACKEND_URL
    └── serve.py            # static server on http://127.0.0.1:8502
```

The backend and the UI are separate: the UI only knows `BACKEND_URL` and the HTTP API, so you
can replace it (React, Streamlit, a CLI, ...) without touching the backend. A browser frontend
on another origin must be listed in `CORS_ORIGINS`.

## API

- `GET /health` → status and default model.
- `GET /api/models` → `{"default": "...", "models": [{"id", "label"}]}` (from `AVAILABLE_MODELS`
  plus `AGENT_MODEL`).
- `POST /api/chat` `{"message": "hi", "conversation_id": null, "model": null, "attachments": []}`
  → `{"conversation_id": "...", "reply": "..."}`. Send the `conversation_id` back to continue.
  `model` is one of `/api/models` (empty = default). Attachments:
  `[{"filename": "a.pdf", "media_type": "application/pdf", "data": "<base64>"}]` (up to 5, 10 MB
  each). Images and documents (pdf, docx, xlsx, pptx) go to the model as files; text and code
  files go into the prompt as text; anything else → 415.
- `POST /api/chat/stream` (same body) streams the reply as newline-delimited JSON
  (`application/x-ndjson`): `{"type": "conversation", "conversation_id"}` first, then
  `{"type": "text", "text"}` pieces and `{"type": "tool", "name"}` when the agent calls a tool,
  then `{"type": "done", "reply"}` (saved) or `{"type": "error", "message"}` (nothing saved).
- `GET /api/conversations` (newest first) · `GET /api/conversations/{id}` (user/assistant turns)
  · `DELETE /api/conversations/{id}`.
- `GET /auth/status` → `{"required", "signed_in", "plan_usage_granted", "login_url"}`; send the
  browser to `login_url` to sign in. `POST /auth/logout`.

Errors before a model is called are HTTP errors: 400 unknown model, 401 not signed in, 415
unsupported file, 422 invalid request.

**How sign-in works:** the UI links to the backend's `/auth/login`, which redirects to OpenAI.
You approve this app by name (`OAUTH_APP_NAME`; you can cap its usage in ChatGPT settings).
OpenAI redirects to `http://127.0.0.1:8000/auth/callback` (it only accepts `127.0.0.1`), the
backend stores the tokens in `OAUTH_DIR` and sends the browser back to the UI. Tokens never
reach the UI and are refreshed automatically. Personal/local use only: offering plan usage in a
hosted or paid app needs OpenAI's approval. See the
[PydanticAI docs](https://pydantic.dev/docs/ai/models/openai-chatgpt/).

## Make it yours

### Change the agent

Edit `backend/src/agent_backend/agent.py`: the `instructions` (system prompt) and `tools=[...]`.
For structured output, give the agent an `output_type` (a pydantic model). For more agents, make
more `Agent(...)` objects (one module each) and an endpoint per use case in `api.py`.

### Add a tool

1. Write a function in `backend/src/agent_backend/tools/` (a new module, e.g. `weather.py`).
   Type hints and the docstring are what the model sees, so describe what it does and each
   argument:

   ```python
   def get_weather(city: str) -> str:
       """Return today's weather for a city.

       Args:
           city: City name, e.g. "Lisbon".
       """
       ...
   ```

   Use `async def` for network calls (e.g. with `httpx.AsyncClient`). Need the run context
   (dependencies, the conversation)? Take `ctx: RunContext[...]` as the first argument.
2. Register it in `agent.py`: `tools=[get_current_time, roll_dice, get_weather]`.
3. Add a test with `FunctionModel` that calls it (see `tests/test_chat_stream.py`).

The UI shows "🔧 Using tool: get_weather" while it runs; Phoenix/Logfire show its arguments and
result.

### Add a page or view

The UI is one page (`web/index.html` + `app.js`). For another view, add a section to
`index.html` and render it from `app.js`, or add a second HTML file in `web/` (served
automatically by `serve.py`) that includes `config.js` and calls the API with `fetch`. Rules:
call the backend only through `BACKEND_URL`; escape all API text with `esc()` before inserting it
as HTML (model output can contain anything); no inline scripts or `onclick=` attributes (the
Content-Security-Policy in `index.html` blocks them). Need new data? Add an endpoint in `api.py`
first.

### Add a provider

1. Install the provider's extra: `uv add --package agent-backend "pydantic-ai-slim[anthropic]"`
   (or `[google]`, `[groq]`, `[mistral]`, ...).
2. Put its key in `.env` (`ANTHROPIC_API_KEY=...`, `GOOGLE_API_KEY=...`).
3. Add the model to `AVAILABLE_MODELS` (and/or make it `AGENT_MODEL`), e.g.
   `AVAILABLE_MODELS=["openai-chatgpt:gpt-6.1-sol","anthropic:claude-sonnet-5-5"]`.

Model names are PydanticAI model strings (`provider:model`). To show a nicer label in the picker
(e.g. "· Anthropic API key"), add the prefix to `_SOURCES` in `models.py`.

### Add a setting

Add a field to `Settings` in `config.py` (it's read from the upper-case env var / `.env`) and
document it in `.env.example`. Read it with `get_settings().my_setting`.

### Change ports

`PORT` in `.env` moves the backend; then update `BACKEND_URL` in `web/config.js` and
`connect-src` in `web/index.html`. The web UI port is in `web/serve.py`; if you change it, update
`CORS_ORIGINS` and `FRONTEND_URL`.

## Tracing

Every HTTP request is a trace; agent runs, model calls, tool calls and HTTP calls to the provider
are nested spans. Use `logging.getLogger(__name__)` in your code; logs land in the trace too.

- Default: traces print to the backend console only.
- **Local viewer (Phoenix)**, nothing leaves your machine:

  ```powershell
  $env:PHOENIX_HOST = "127.0.0.1"; uvx --python 3.12 arize-phoenix serve
  ```

  Then set `OTEL_EXPORTER_OTLP_TRACES_ENDPOINT=http://127.0.0.1:6006/v1/traces` in `.env`,
  restart the backend and open http://127.0.0.1:6006 for AGENT → LLM → TOOL spans with messages
  and token usage.
- **Logfire:** set `LOGFIRE_TOKEN` in `.env`. Traces contain full prompts and uploaded files.

## Tests and lint

```powershell
uv run pytest                                  # no API key or sign-in needed
uv run ruff check . ; uv run ruff format .     # lint / format
```

Tests use PydanticAI's `TestModel` / `FunctionModel` (`agent.override(model=...)`), never a real
LLM, and put the database and OAuth files in a temp folder (`tests/conftest.py`).

## For coding agents

See [AGENTS.md](AGENTS.md) (Claude Code reads it through `CLAUDE.md`).
