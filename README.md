# R&R Assistant

## Summary

**R&R Assistant** is an AI partner for the hardest part of publishing: answering a **revise and
resubmit (R&R)**. It integrates the editors' and reviewers' reports into a clear set of issues,
grounded in the reviewers' exact words. It then helps the author work through each issue in a
dialogue where **the author thinks first and the AI challenges them**, never the other way
around. The aim is better responses *and* better thinking: AI as a critical sparring partner,
not a ghostwriter.

## Description: what the tool does

An R&R typically brings three to five reports (AE/SE and reviewers) and dozens of overlapping
comments. The author must work out which comments are really the same concern, what each
reviewer wants, and how to answer them paragraph by paragraph. The R&R Assistant:

- **Takes the whole R&R in one go.** The author uploads the paper and all reports (PDF, Word or
  text), together or one by one. The app sorts them by file name into the paper and the AE, SE
  and reviewer reports.
- **Asks for the author's view first.** While the agent works, the author writes down their
  overall thoughts on the reviews: what matters, what they disagree with. This step is
  required. The issues appear only after it (Next), even if the agent finished earlier. Every
  issue chat takes these thoughts into account.
- **Integrates the reviews into issues.** An agent reads the paper and all the reports. It
  groups the comments into coherent issues, by section of the paper plus an "Overarching" tab,
  each with a stable ID, a summary and a severity. A progress bar shows the stage, the time
  left and the issues found so far.
- **Keeps the reviewers' words intact.** Every issue shows the *whole* review paragraphs it
  comes from, never cut, with the relevant words highlighted. Every highlight is checked word
  for word against the original report; ones that fail are flagged.
- **Shows overlap.** When one review paragraph feeds several issues, they link to each other,
  so one answer can cover them all.
- **Puts the author in charge.** There is no automatic ranking. Authors tick the issues they
  want to tackle first, which collects them in their own tab, and mark them resolved when done.
- **Makes the author think first.** Each issue has its own chat that starts empty. The author
  writes their own reading and plan first. Only then does the AI say whether they read the
  reviewers correctly, give its own view, challenge the plan, and ask what in its view is
  irrelevant or particularly important.
- **Runs locally and is model-agnostic.** The paper and reviews stay on the author's machine,
  apart from the calls to the chosen model. The model can be picked per project and per chat:
  ChatGPT plan, OpenAI API, other providers, or a local Ollama model.

## How it moves research forward

### For authors and the publication process

Peer review is how science corrects itself, but the R&R stage is costly and largely invisible.
Authors spend weeks decoding long, overlapping and sometimes contradictory reports. Junior
researchers and non-native speakers carry an extra burden. Responses can miss what a reviewer
actually meant, which costs another round. By turning the reports into a verified,
cross-linked map of issues, the tool lets authors spend their time on the substance of the
revision rather than on bookkeeping.

### For responsible use of AI in science

Generative AI could make revisions faster, but it brings a risk: if the AI writes the
response, authors outsource the very thinking that review is meant to provoke. That leads to
automation bias, deskilling and generic answers. This tool takes the opposite design stance.
It structures the problem and keeps the reviewers' verbatim words in view. The author always
commits to their own view before the AI offers one, and the AI then challenges that view. The
author stays the one who decides.

### As a research instrument

The tool is also an instrument for research on human-AI collaboration and on scholarly
publishing:

- **Human-AI collaboration and critical thinking.** It enables experiments on "think first,
  then AI" designs versus "AI first" designs. Outcomes include response quality, author
  learning, over-reliance and sense of ownership.
- **Design science.** It is an artifact with explicit design principles: verbatim grounding,
  human-first turn-taking, author-controlled prioritization and transparent provenance. These
  principles can be evaluated and refined in field use.
- **Understanding peer review.** Integrated issues across reports make it possible to study
  reviewer agreement and overlap. They also show how editors' (AE/SE) concerns relate to
  reviewers', and which kinds of concerns authors prioritize or resolve.
- **Equity in publishing.** It can be used to test whether structured, critical AI support
  narrows the gap for early-career and non-native-English authors.
- **Process data.** The author's first thoughts, ticks, resolutions and chats are a
  fine-grained trace of how authors work through reviews. This is a rarely observable
  process; with consent, it could be analysed.

## Limitations

- **The integration is only as good as the model.** The agent can miss a comment, merge two
  distinct concerns or split one. Severity and section assignments are the model's
  judgement. Authors should still read the full reports.
- **Paragraph splitting is heuristic for PDFs.** In a PDF, a short line marks the end of a
  paragraph, and repeated page headers are dropped. Unusual layouts can merge or split
  paragraphs. Word and text files are more reliable. Scanned PDFs (images) are not supported.
- **Verbatim checks cover the reviews, not the AI's reasoning.** The chat's own claims, and
  any quotes it makes in the chat, are not verified automatically.
- **It does not bring in the literature.** The AI argues from the paper, the reviews and its
  own training. It does not search for or cite papers, so any reference it mentions must be
  checked.
- **The paper text is capped** at 200,000 characters per model call. Very long papers or
  appendices may be cut.
- **It takes time and model access.** Integrating a full R&R takes a few minutes, and it
  needs an API key or a ChatGPT sign-in. The sign-in is meant for personal, local use only.
  Small local models (e.g. via Ollama) are offered but untested and may not handle the long
  extraction.
- **It is a single-user, local prototype.** There are no co-author accounts, no shared
  editing, and no export of a response letter yet.
- **It is not evaluated yet.** Its effect on response quality, learning or review outcomes
  has not been studied. Model output can be wrong or confident without basis; the author
  remains responsible for every answer.
- **Privacy.** Manuscripts and reviews are confidential. They are stored only on the author's
  machine, but they are sent to the model provider chosen. Check that this is acceptable for
  the journal and the co-authors.

## Future work

- **Citing and recommending related papers.** For each issue, search scholarly databases
  (e.g. OpenAlex, Semantic Scholar, Crossref) for papers that help solve it. Examples are a
  method that addresses a reviewer's endogeneity concern, a theory that sharpens the
  contribution, or studies the reviewers expect to see cited. Each recommendation would carry
  its real, checkable reference (DOI) and a short note on why it is relevant. The AI would
  never invent citations: only papers found in a database are shown. The same check could
  verify the references the paper already cites and flag ones the reviewers ask about.
- **Grounding the chat.** Verify the AI's quotes from the paper and the reviews in the chat,
  as the issue sources are verified now.
- **From issues to a response letter.** Draft a point-by-point response document in the
  journal's usual format, built from the author's own decisions in each chat, and keep track
  of where the paper was changed for each issue.
- **Several rounds and co-authors.** Carry issues over to the next round of reviews, see which
  concerns came back, and let co-authors share a project, divide issues and comment.
- **Evaluation.** Study the tool with authors of real R&Rs: response quality, time, learning,
  over-reliance and editors' judgements, compared with working without AI or with an "AI
  first" assistant.
- **Fully local use.** Test and tune small local models, so that confidential manuscripts
  never leave the author's machine.
## Technical overview

Built on a [PydanticAI](https://ai.pydantic.dev) backend (FastAPI) and a plain HTML/CSS/JS UI (no
build step, no Node). Keep it simple: small modules, no frameworks beyond these.

## How it works

1. **Upload** the paper and the reports (PDF, Word or text), mark each report as AE, SE or
   Reviewer, and choose the model. Or pick all files at once: the app sorts them by file name
   (paper, AE, SE, Reviewer 1, ...) for you to check. The backend extracts the text and splits
   each report into paragraphs. In a PDF, a short line ends a paragraph and repeated page headers are dropped.
2. **In the background**, the extractor agent integrates the reports into issues. A progress bar
   shows the stage, the time elapsed and left, and how many issues it has found so far. The time
   estimate learns from earlier runs. Each issue has:
   - a stable **ID** ("Issue 7");
   - a title and summary;
   - its section: one tab per section of the paper, plus an **Overarching** tab;
   - a severity (1-5);
   - its sources: **whole review paragraphs**, never cut. Authors answer reviews paragraph by
     paragraph. The words that belong to this issue are highlighted. One paragraph can feed
     several issues: it then links to the others ("also in Issue 4, Issue 8"), so one answer can
     cover them all.

   Every highlight is checked against its paragraph; ones not found word for word are flagged.
3. **Meanwhile you write your thoughts** on the reviews (required) and press **Next**. Only then
   do you see the issues, even if the agent is already done. The issue chats use your thoughts.
4. **You decide what comes first.** Tick "Tackle first" on issues and they appear in the
   **Tackle first** tab, in the order you ticked them. Untick any time. Mark issues
   **Resolved** when they are done.
5. **Each issue has its own chat**, empty at the start, with its own model picker. You write
   your take first. The coach agent then tells you whether you read the reviewers correctly and
   gives its own view. It challenges your plan and asks which parts of its view you find
   irrelevant or especially important. From then on it keeps challenging you.

Models are pluggable: the model comes from `AGENT_MODEL` / `AVAILABLE_MODELS` (the pickers in the
UI), so adding a model is a settings change, not a code change.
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
│   ├── config.py           # all settings (env / .env)
│   ├── agents.py           # extractor and coach agents (output types)
│   ├── prompts/*.md        # the agents' prompts, one Markdown file each
│   ├── projects.py         # background pipeline + progress; tackle first / resolved
│   ├── documents.py        # uploaded files -> text -> paragraphs; verbatim check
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
  (`extracting` → `ready`, or `error` with `error`), `progress`, `sections`, `notes`, `reviews`
  and `issues`. Poll while the status is `extracting`.
  - `progress` has `stage` (1-3), `stage_label`, `stage_labels`, `started_at`,
    `estimate_seconds`, `issues_found` (so far), and `seconds` (actual duration, once ready).
  - Each issue has `id` (stable), `title`, `summary`, `section`, `severity`, `sources`,
    `resolved`, `focused_at` (when ticked "tackle first", else null) and `chat_started`.
  - Each source has `report`, `role`, `paragraph` (number), `passage` (the whole paragraph),
    `highlight` (the words that belong to the issue), `verified`, and `also_in` (ids of the
    other issues that quote the same paragraph).
- `PATCH /api/projects/{id}/issues/{issue_id}` `{"focus": true|false, "resolved": true|false}`
  (either one): ticks or unticks "tackle first", or resolves or reopens the issue. Returns the
  issue.
- `PUT /api/projects/{id}/notes` `{"notes": "..."}`: saves your thoughts on the reviews (must not
  be blank: 422).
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
  (`extractor.md`, `coach.md`). Edits apply from the next run on, with no
  restart. Output fields and their descriptions are in `agents.py`.
- **Models:** add to `AVAILABLE_MODELS` in `.env`. For another provider:
  `uv add --package agent-backend "pydantic-ai-slim[anthropic]"`, then put its key in `.env`
  (e.g. `ANTHROPIC_API_KEY`) and use `anthropic:<model>`.
- **Local models (Ollama):** `ollama:<model>` uses an Ollama server at `OLLAMA_BASE_URL`
  (default `http://ollama:11434/v1`); `ollama:qwen3:4b` is in the model list by default. The app
  only connects to it when that model is picked and run. A small local model may struggle with
  the long structured extraction.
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
