# R&R Assistant

Helps authors work through a **revise and resubmit**. Upload your paper and its review reports
(AE, SE, reviewers). An agent integrates the reports into one ranked list of issues, by section
of the paper, while you write down your own thoughts on the reviews. Then you work through each
issue in its own chat, where you think first and the AI challenges you.

Built on a [PydanticAI](https://ai.pydantic.dev) backend (FastAPI) and a plain HTML/CSS/JS UI (no
build step, no Node). Keep it simple: small modules, no frameworks beyond these.

## How it works

1. **Upload** the paper and the reports (PDF, Word or text). Mark each report as AE, SE or
   Reviewer. The backend extracts the text.
2. **In the background**, the extractor agent reads everything and returns issues. Each issue has:
   - a title and summary;
   - its section (one tab per section of the paper, plus an **Overarching** tab);
   - a severity;
   - the **verbatim passages** from the reports, with the part that belongs to this issue
     highlighted (one passage can feed several issues);
   - a verbatim quote from the paper.

   Every quote is checked against the source text; ones not found word for word are flagged.
3. **Meanwhile you write your thoughts** on the reviews in a text box: what matters, what you
   disagree with. The prioritizer agent reads them and marks issues as more or less important
   to you.
4. **Ranking** is computed in code (`projects.py`), so it is transparent:
   `severity × source weight (AE/SE 1.5, reviewer 1.0) × your weight (more 1.3, less 0.7)
   + 0.5 per additional report`. All weights are settings.
5. **Each issue has its own chat**, empty at the start. You write your take first. The coach
   agent then tells you whether you read the reviewers correctly and gives its own view. It
   challenges your plan and asks which parts of its view you find irrelevant or especially
   important. From then on it keeps challenging you.

Models are pluggable: the model comes from `AGENT_MODEL` / `AVAILABLE_MODELS` (model picker in
the UI), so adding a model is a settings change, not a code change.

## Run with Docker (recommended)

Needs [Docker Desktop](https://www.docker.com/products/docker-desktop/).

```powershell
copy .env.example .env      # optional: model and API key settings
docker compose up --build
```

Open http://127.0.0.1:8602 and **Sign in with ChatGPT**, or set an API-key model in `.env`. The
backend runs on http://127.0.0.1:8100 (API docs at `/docs`). Sign-in tokens and the database live
in the `data` Docker volume. Both ports are published on `127.0.0.1` only.

## Run without Docker

Needs [uv](https://docs.astral.sh/uv/getting-started/installation/) (it installs Python itself).

```powershell
uv sync --all-packages
copy .env.example .env
```

Then double-click `start.bat`, or run these in two terminals:

```powershell
uv run agent-backend          # API on http://127.0.0.1:8100
```

```powershell
uv run python web/serve.py    # web UI on http://127.0.0.1:8602
```

Data is stored in `~/.hackathon-agent/`, outside the repo.

## Project layout

```
.
├── Dockerfile, docker-compose.yml, .dockerignore
├── pyproject.toml          # uv workspace root + dev tools (pytest, ruff)
├── .env.example            # copy to .env (git-ignored)
├── start.bat               # runs backend + web UI without Docker
├── backend/src/agent_backend/
│   ├── config.py           # all settings (env / .env), incl. ranking weights
│   ├── agents.py           # extractor, prioritizer, coach (output types)
│   ├── prompts/*.md        # the agents' prompts, one Markdown file each
│   ├── projects.py         # background pipeline: extract -> check quotes -> rank
│   ├── documents.py        # uploaded files -> text; verbatim quote check
│   ├── store.py            # SQLite: projects + issue chats
│   ├── api.py              # HTTP contract (see below)
│   ├── models.py, auth.py  # model choice; "Sign in with ChatGPT"
│   ├── observability.py    # logging + tracing
│   └── main.py             # FastAPI app + `agent-backend` entry point
├── backend/tests/          # pytest, fake models only
└── web/                    # plain HTML/CSS/JS, no build
    ├── colors.css          # ALL colors (primary, secondary, ...) - re-theme here
    ├── styles.css          # layout and components (uses colors.css variables only)
    ├── index.html, app.js, config.js (BACKEND_URL)
    └── serve.py            # static server on :8602
```

## API

- `GET /health` · `GET /api/models` → `{"default", "models": [{"id", "label"}]}`.
- `POST /api/projects`: create a project and start processing it in the background. Body:

  ```json
  {"title": "", "model": null,
   "paper": {"filename": "paper.pdf", "data": "<base64>"},
   "reviews": [{"filename": "r1.docx", "data": "<base64>", "role": "AE|SE|Reviewer", "label": "Reviewer 1"}]}
  ```

  Limits: up to 10 reports, 10 MB per file, labels must be unique. Returns the project with
  status `"extracting"`.
- `GET /api/projects` (newest first) · `GET /api/projects/{id}`: returns `status`
  (`extracting` → `ranking` → `ready`, or `error` with `error`), `sections`, `notes`, `reviews`,
  and `issues`. Each issue has `id`, `rank`, `score`, `title`, `summary`, `section`, `severity`,
  `sources`, `paper_quote`, `paper_quote_verified`, `author_view` (`more`/`less`/null),
  `author_note` and `chat_started`. Each source has `report`, `role`, `passage`, `highlight` and
  `verified`. Poll while the status is `extracting` or `ranking`.
- `PUT /api/projects/{id}/notes` `{"notes": "..."}`: saves your thoughts and re-ranks the issues.
- `DELETE /api/projects/{id}`: deletes the project and its chats.
- `GET /api/projects/{id}/issues/{issue_id}/chat` → `[{"role", "content"}]` (empty at first).
- `POST /api/projects/{id}/issues/{issue_id}/chat/stream` `{"message", "model": null}`: streams
  NDJSON. You get `{"type": "text", "text"}` pieces, then either `{"type": "done", "reply"}`
  (saved) or `{"type": "error", "message"}` (nothing saved).
- `GET /auth/status`, `GET /auth/login`, `POST /auth/logout`: Sign in with ChatGPT.

Errors before a model is called are HTTP errors: 400 unknown model, 401 not signed in, 404
unknown project/issue, 415 unreadable file, 422 invalid request.

**Sign in with ChatGPT:** the backend sends the browser to OpenAI, and OpenAI redirects back to
`http://127.0.0.1:8100/auth/callback` (the only address it accepts). The tokens are stored in
`OAUTH_DIR` and never reach the UI. This is for personal/local use only. See the
[PydanticAI docs](https://pydantic.dev/docs/ai/models/openai-chatgpt/).

## Change things

- **Colors:** `web/colors.css`.
- **Prompts:** `backend/src/agent_backend/prompts/` has one Markdown file per agent
  (`extractor.md`, `prioritizer.md`, `coach.md`). Edits apply from the next run on, with no
  restart. Output fields and their descriptions are in `agents.py`.
- **Ranking weights:** `EDITOR_WEIGHT`, `REVIEWER_WEIGHT`, `AUTHOR_MORE_WEIGHT`,
  `AUTHOR_LESS_WEIGHT` in `.env`.
- **Models:** add to `AVAILABLE_MODELS` in `.env`. For another provider:
  `uv add --package agent-backend "pydantic-ai-slim[anthropic]"`, then put its key in `.env`
  (e.g. `ANTHROPIC_API_KEY`) and use `anthropic:<model>`.
- **Ports:** `PORT` moves the backend; then update `BACKEND_URL` in `web/config.js`, `connect-src`
  in `web/index.html` and the ports in `docker-compose.yml`.

## Tracing

Traces print to the backend console. For a local viewer, run Phoenix
(`$env:PHOENIX_HOST = "127.0.0.1"; uvx --python 3.12 arize-phoenix serve`), then set
`OTEL_EXPORTER_OTLP_TRACES_ENDPOINT=http://127.0.0.1:6006/v1/traces` in `.env`. You can also set
`LOGFIRE_TOKEN`, but then traces, including full papers and reviews, go to Logfire.

## Tests and lint

```powershell
uv run pytest                                  # fake models only: no API key or sign-in
uv run ruff check . ; uv run ruff format .
```

## For coding agents

See [AGENTS.md](AGENTS.md) (Claude Code reads it through `CLAUDE.md`).
