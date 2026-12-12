"""The R&R pipeline, run in the background after an upload, and the issues' state.

Status "extracting" goes through three stages, recorded in the project's `progress` so the UI
can show a progress bar:
    1. Reading the files              (during the upload request)
    2. Integrating the reviews        (the extractor; streamed, so issues are counted as they come)
    3. Checking quotes                (each highlight is looked up in its review paragraph)
then status "ready" (or "error", with a message).

Review sources always point to WHOLE paragraphs of a report (authors answer reviews paragraph
by paragraph); `highlight` marks the words that belong to the issue.
"""

import logging
import statistics
from datetime import UTC, datetime

import logfire

from agent_backend import models, store
from agent_backend.agents import OVERARCHING, PAPER_CHARS, Extraction, extractor
from agent_backend.documents import contains, paragraphs

logger = logging.getLogger(__name__)
STAGES = ["Reading the files", "Integrating the reviews into issues", "Checking quotes"]


def _now() -> datetime:
    return datetime.now(UTC)


# --- Progress ------------------------------------------------------------------------------


def _rough_seconds(project: dict) -> float:
    """Rough duration: model output grows with the reports, input reading with the paper."""
    review_chars = sum(len(r["text"]) for r in project["reviews"])
    return 20 + review_chars / 400 + len(project["paper_text"]) / 4000


def new_progress(project: dict) -> dict:
    """Progress of a new project, with a time estimate. The rough estimate is corrected by how
    long earlier projects really took compared to their rough estimate."""
    rough = _rough_seconds(project)
    past = [
        p["seconds"] / p["rough_seconds"]
        for p in store.recent_progress()
        if p.get("seconds") and p.get("rough_seconds")
    ]
    factor = statistics.median(past) if past else 1.0
    return {
        "stage": 1,
        "stage_label": STAGES[0],
        "stages": len(STAGES),
        "stage_labels": STAGES,
        "started_at": _now().isoformat(),
        "rough_seconds": round(rough),
        "estimate_seconds": round(rough * factor),
        "issues_found": 0,
    }


def _stage(progress: dict, n: int) -> dict:
    return {**progress, "stage": n, "stage_label": STAGES[n - 1]}


# --- Extraction ----------------------------------------------------------------------------


def _extraction_prompt(project: dict) -> str:
    def numbered(text: str) -> str:
        return "\n\n".join(f"[P{n}] {p}" for n, p in enumerate(paragraphs(text), start=1))

    reports = "\n\n".join(
        f'<report label="{r["label"]}" role="{r["role"]}">\n{numbered(r["text"])}\n</report>'
        for r in project["reviews"]
    )
    return f"<paper>\n{project['paper_text'][:PAPER_CHARS]}\n</paper>\n\n{reports}"


def _source(quote, reports: dict) -> dict:
    """A source as stored: the whole paragraph, the highlight and whether it was found there.
    If the highlight isn't in the cited paragraph but in another one, that one is used."""
    report = reports.get(quote.report)
    paras = paragraphs(report["text"]) if report else []
    cited = [quote.paragraph] if 1 <= quote.paragraph <= len(paras) else []
    found = next(
        (n for n in [*cited, *range(1, len(paras) + 1)] if contains(paras[n - 1], quote.highlight)),
        None,
    )
    n = found or (cited[0] if cited else None)
    return {
        "report": quote.report,
        "role": report["role"] if report else "Reviewer",
        "paragraph": n,
        "passage": paras[n - 1] if n else "",
        "highlight": quote.highlight,
        "verified": found is not None,
    }


def build_issues(extraction: Extraction, project: dict) -> tuple[list[str], list[dict]]:
    """Sections and issues as stored (ids 1, 2, ... in the order the extractor gave them)."""
    reports = {r["label"]: r for r in project["reviews"]}
    sections = [s for s in extraction.sections if s != OVERARCHING]
    by_name = {s.lower(): s for s in sections}
    issues = [
        {
            "id": n,
            "title": draft.title,
            "summary": draft.summary,
            "section": by_name.get(draft.section.lower(), OVERARCHING),
            "severity": draft.severity,
            "sources": [_source(q, reports) for q in draft.sources],
            "resolved": False,
            "focused_at": None,
        }
        for n, draft in enumerate(extraction.issues, start=1)
    ]
    return sections, issues


async def process(project_id: str) -> None:
    """Background job after an upload: extract the issues, check them, save them."""
    with logfire.span("process project {project_id}", project_id=project_id):
        project = store.get_project(project_id)
        progress = _stage(project["progress"], 2)
        try:
            store.update_project(project_id, progress=progress)
            model = models.get_model(project["model"])
            async with extractor.run_stream(_extraction_prompt(project), model=model) as run:
                async for partial in run.stream_output(debounce_by=2.0):
                    progress["issues_found"] = len(partial.issues)
                    store.update_project(project_id, progress=progress)
                output = await run.get_output()

            progress = {**_stage(progress, 3), "issues_found": len(output.issues)}
            store.update_project(project_id, progress=progress)
            sections, issues = build_issues(output, project)

            started = datetime.fromisoformat(progress["started_at"])
            progress["seconds"] = round((_now() - started).total_seconds())
            store.update_project(
                project_id, sections=sections, issues=issues, status="ready", progress=progress
            )
        except Exception as exc:
            logger.exception("processing project %s failed", project_id)
            store.update_project(project_id, status="error", error=str(exc))


# --- Issue state ---------------------------------------------------------------------------


def link_shared_paragraphs(issues: list[dict]) -> list[dict]:
    """Copies of the issues where every source has `also_in`: the ids of the OTHER issues that
    quote the same review paragraph, so the author sees that one answer touches several issues."""
    users: dict[tuple[str, str], list[int]] = {}
    for issue in issues:
        for s in issue["sources"]:
            ids = users.setdefault((s["report"], s["passage"]), [])
            if s["passage"] and issue["id"] not in ids:
                ids.append(issue["id"])
    return [
        {
            **issue,
            "sources": [
                {
                    **s,
                    "also_in": [n for n in users[(s["report"], s["passage"])] if n != issue["id"]],
                }
                for s in issue["sources"]
            ],
        }
        for issue in issues
    ]


def update_issue(
    project_id: str, issue_id: int, focus: bool | None, resolved: bool | None
) -> dict | None:
    """Mark an issue to tackle first (focus) and/or resolved. None leaves a field as it is.
    Returns the updated issue, or None if there is no such issue."""
    project = store.get_project(project_id)
    issue = next((i for i in project["issues"] if i["id"] == issue_id), None)
    if issue is None:
        return None
    if focus is not None:
        issue["focused_at"] = (issue.get("focused_at") or _now().isoformat()) if focus else None
    if resolved is not None:
        issue["resolved"] = resolved
    store.update_project(project_id, issues=project["issues"])
    return issue
