# AGENTS.md

Guidance for AI coding agents working in this repository. Read [README.md](README.md) for the
API, setup and how-tos.

## Project

R&R Assistant: helps authors handle a revise-and-resubmit. Agents integrate review reports
into issues per paper section; each issue has a chat that makes the author think first
and then challenges them. Runs locally (Docker or uv; Windows first).

**KISS.** Prefer the simplest code that works: plain functions, few modules, no new frameworks
or abstractions until they are needed.

- `backend/` – FastAPI + PydanticAI + Logfire (package `agent_backend`, src layout).
  - `config.py` settings · `agents.py` extractor / coach agents · `projects.py`
    background pipeline, progress, issue state · `documents.py` file → text → paragraphs, verbatim checks · `store.py`
    projects + issue chats (SQLite) · `models.py` model choice · `auth.py` Sign in with
    ChatGPT · `api.py` HTTP API · `observability.py` tracing · `main.py` app + entry point.
- `backend/tests/` – pytest, fake models only.
- `web/` – UI: plain HTML/CSS/JS (no build, no Node), served by `web/serve.py` on :8602.
  Talks to the backend **only** via HTTP (`config.js` → `BACKEND_URL`); its origin must be in
  `CORS_ORIGINS`. **All colors live in `web/colors.css`** as variables; `styles.css` uses only
  those variables.
- `Dockerfile` + `docker-compose.yml` – one image, two services (backend, web), ports published
  on 127.0.0.1 only, data in the `data` volume.
- Root `pyproject.toml` – uv workspace (member: `backend`) + dev tools (pytest, ruff) config.

## Product rules (R&R)

- Sources are WHOLE review paragraphs (`documents.paragraphs`), never cut: authors answer
  reviews paragraph by paragraph. The extractor cites a paragraph number + a verbatim
  `highlight`; the code fills in the paragraph and checks the highlight (`documents.contains`);
  the UI flags highlights that fail. Issues show their summary before the quotes.
- The same paragraph may feed several issues; `highlight` marks the part for each.
- Issues have stable ids ("Issue 7"). There is no automatic ranking: the author ticks issues
  to "tackle first" (own tab, in tick order) and marks them resolved.
- Long agent work shows progress (stage, elapsed/left, issues found) in `progress`.
- An issue chat starts empty: the author speaks first, the AI never suggests a solution before
  that. Then it judges the author's reading, gives its view, challenges, and asks what the
  author finds irrelevant or important (`agents.coach`).

## Commands

```powershell
docker compose up --build              # everything in Docker (backend :8100, web :8602)
uv sync --all-packages                 # install everything locally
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
- **Background work.** An upload schedules `projects.process`
  with FastAPI `BackgroundTasks`; the project's `status` tells the UI what is going on (it polls).
  Errors there set `status="error"` with a message.
- **Streaming.** Issue chats (`POST .../issues/{id}/chat/stream`) return NDJSON events
  (`text`, `done`, `error`). Errors found before the model runs are HTTP errors; after the stream
  starts they are an `error` event and nothing is saved. The UI reads it with `fetch` +
  `ReadableStream` and redraws with a `setTimeout` batch – not `requestAnimationFrame`, which
  doesn't fire in some embedded browser panes.
- **Storage** is SQLite via `store.py`: projects (JSON columns) and issue chats (full PydanticAI
  message history, id `"<project>:<issue>"`). Don't keep state in memory; tests point
  `CONVERSATIONS_DB` at a temp file.
- **Uploads** are turned into text in `documents.py` (PDF, DOCX, TXT/MD). Keep the limits
  (`MAX_FILE_BYTES`, `MAX_REVIEWS`) in sync with `web/app.js`.
- **Agents** live in `agents.py`; their prompts are Markdown files in `prompts/` (one per agent,
  read on every run). Prompts and output types (pydantic models with field descriptions) are
  what the model sees – write them for it.
- **Config** goes in `config.py` (`Settings`, pydantic-settings, loaded from the root `.env`).
  Document every new setting in `.env.example`. Never commit `.env`.
- **Observability.** Use stdlib `logging.getLogger(__name__)`; it is routed into Logfire.
  Use `logfire.span(...)` for meaningful custom spans. Setup lives only in `observability.py`.
  Agent spans carry both OTel GenAI conventions (Logfire) and OpenInference attributes (Phoenix
  agent view) via `OpenInferenceSpanProcessor` – keep both when changing tracing.
- **Never commit** secrets, `.env`, OAuth tokens, databases or private data (`samples/` is
  git-ignored for local test files).

## Testing

- Tests use PydanticAI's `TestModel` / `FunctionModel` via `<agent>.override(model=...)` –
  never call a real LLM in tests. `tests/test_projects.py` shows how to fake structured output
  (`structured(...)`) and streaming (`FunctionModel(stream_function=...)`).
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
