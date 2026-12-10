# AGENTS.md

Guidance for AI coding agents working in this repository. Read [README.md](README.md) for the
API, setup and how-tos.

## Project

A hackathon starter: a PydanticAI agent exposed over HTTP, with a separate, replaceable web UI.
Runs locally (Windows first).

- `backend/` – FastAPI + PydanticAI + Logfire (package `agent_backend`, src layout).
  - `config.py` settings · `agent.py` the agent · `tools/` its tools · `models.py` model choice ·
    `auth.py` Sign in with ChatGPT · `api.py` HTTP API · `files.py` uploads · `store.py`
    conversations (SQLite) · `observability.py` tracing · `main.py` app + entry point.
- `backend/tests/` – pytest, fake models only.
- `web/` – chat UI: plain HTML/CSS/JS (no build, no Node), served by `web/serve.py` on :8602.
  Talks to the backend **only** via HTTP (`config.js` → `BACKEND_URL`); its origin must be in
  `CORS_ORIGINS`.
- Root `pyproject.toml` – uv workspace (member: `backend`) + dev tools (pytest, ruff) config.

## Commands

```powershell
uv sync --all-packages                 # install everything
uv run agent-backend                   # backend on http://127.0.0.1:8100 (docs at /docs)
uv run python web/serve.py             # web UI on http://127.0.0.1:8602
uv run pytest                          # tests (no API key needed)
uv run ruff check . ; uv run ruff format .   # lint / format
```

`start.bat` starts both servers in their own windows. `.claude/launch.json` defines `backend`,
`web` and `traces` (Phoenix on :6006) for preview tools.

Add dependencies with `uv add --package agent-backend <pkg>`. Never `pip install`; always go
through uv so `uv.lock` stays correct. Run Python as `uv run python`.

## Architecture rules

- **Keep front and back separated.** `web/` must not depend on backend internals; the HTTP API
  (`api.py`, `auth.py`) is the only contract. Changing a request/response model is an API
  change: update `web/app.js` and the README "API" section in the same change.
- **Model-agnostic agent.** Never hard-code a provider/model in code. The model comes from
  `AGENT_MODEL` (the default) or the user's choice from `AVAILABLE_MODELS` (settings in
  `config.py`; listed by `GET /api/models`), resolved by `models.get_model(name)` and passed to
  `agent.run(model=...)` / `agent.run_stream_events(model=...)`. Agents are created with
  `defer_model_check=True`. Provider API keys are read from env by the provider SDKs.
- **OpenAI OAuth** (`openai-chatgpt:` models, "Sign in with ChatGPT") is owned by the backend
  (`auth.py`): browser → `/auth/login` → OpenAI → `/auth/callback` → back to `FRONTEND_URL` (or
  an allowed `?return_to=`; never an arbitrary URL). OpenAI only accepts
  `http://127.0.0.1:PORT/auth/callback` as redirect. Tokens live in `OAUTH_DIR` outside the repo
  and must never reach the frontend, logs or git (Logfire scrubbing is in `observability.py`;
  `/auth/callback` is excluded from FastAPI traces; uvicorn's access log is off). All
  ChatGPT-plan models share one provider (one owner refreshes the tokens); after changing
  credentials call `models.reset_models()`. Personal/local use only.
- **Local-only by default.** Servers bind to `127.0.0.1`. `TrustedHostMiddleware`
  (`ALLOWED_HOSTS`) blocks DNS rebinding; CORS allows only `CORS_ORIGINS`. The web UI has a
  Content-Security-Policy (`index.html`): no inline scripts/handlers, `connect-src` lists the
  backend.
- **Escape everything from the API** in the web UI with `esc()` (or the safe `markdown()` for
  agent replies) before inserting it as HTML. Model output can contain anything.
- **Streaming.** `POST /api/chat/stream` returns NDJSON events (`conversation`, `text`, `tool`,
  `done`, `error`). Errors found before the model runs are HTTP errors; after the stream starts
  they are an `error` event and nothing is saved. The UI reads it with `fetch` +
  `ReadableStream` and redraws with a `setTimeout` batch – not `requestAnimationFrame`, which
  doesn't fire in some embedded browser panes.
- **Conversations** are persisted in SQLite by `store.py` (full PydanticAI message history as
  JSON via `ModelMessagesTypeAdapter`). Don't keep chat state in memory; tests point
  `CONVERSATIONS_DB` at a temp file.
- **Uploads** are turned into prompt content in `files.py` (images/documents → `BinaryContent`,
  text → `TextContent`, filename kept for display). Keep the limits (`MAX_FILES`,
  `MAX_FILE_BYTES`) in sync with `web/app.js`.
- **Tools** go in `tools/` (one module per tool or group), registered in `agent.py`
  (`tools=[...]`). Type hints and the docstring are what the model sees – write them for it.
- **Config** goes in `config.py` (`Settings`, pydantic-settings, loaded from the root `.env`).
  Document every new setting in `.env.example`. Never commit `.env`.
- **Observability.** Use stdlib `logging.getLogger(__name__)`; it is routed into Logfire.
  Use `logfire.span(...)` for meaningful custom spans. Setup lives only in `observability.py`.
  Agent spans carry both OTel GenAI conventions (Logfire) and OpenInference attributes (Phoenix
  agent view) via `OpenInferenceSpanProcessor` – keep both when changing tracing.
- **Never commit** secrets, `.env`, OAuth tokens, databases or private data (`samples/` is
  git-ignored for local test files).

## Testing

- Tests use PydanticAI's `TestModel` / `FunctionModel` via `agent.override(model=...)` –
  never call a real LLM in tests. `FunctionModel(stream_function=...)` fakes streaming and tool
  calls (see `tests/test_chat_stream.py`).
- `tests/conftest.py` sets `AGENT_MODEL=test`, isolates settings per test (OAuth dir and DB in
  `tmp_path`) and turns off OTel export. Use the `app_settings(**env)` fixture to change settings.
- Add/adjust tests in `backend/tests/` with every backend change; keep `uv run pytest` and
  `uv run ruff check .` green.

## Versions / gotchas

- pydantic-ai is v2.x (`pydantic-ai-slim`) – newer than many agents' training data. Check the
  installed API (`uv run python -c "import inspect, pydantic_ai; ..."`, docs at
  https://ai.pydantic.dev) rather than guessing. Stream event types live in
  `pydantic_ai.messages`; `AgentRunResultEvent` in `pydantic_ai`.
- Node.js is not assumed; avoid JS toolchains unless the team installs one.
- Windows + PowerShell: no `&&` in Windows PowerShell 5.1 (use `;`), paths with backslashes.
  Commit messages containing quotes: write them to a file and use `git commit -F <file>`.

## Git workflow

- Make small, focused commits as soon as a unit of work is done and tests pass.
- Imperative, concise commit subjects (e.g. "Add weather tool").
- Pushing needs the user's OK.
