"""The R&R pipeline, run in the background after an upload:

    status "extracting": the extractor turns paper + reports into issues (quotes are checked)
    status "ranking":    the prioritizer reads the author's notes; every issue gets a score
    status "ready"       (or "error", with a message)

Score = severity (1-5) x source weight (editor or reviewer, the highest of its sources)
        x author weight (more / less important to the author, else 1)
        + 0.5 for every additional report raising the same issue.
The weights are settings (config.py), so they are easy to tune.
"""

import logging

import logfire

from agent_backend import models, store
from agent_backend.agents import OVERARCHING, PAPER_CHARS, Extraction, extractor, prioritizer
from agent_backend.config import get_settings
from agent_backend.documents import contains

logger = logging.getLogger(__name__)
EDITOR_ROLES = {"AE", "SE"}


def _extraction_prompt(project: dict) -> str:
    reports = "\n\n".join(
        f'<report label="{r["label"]}" role="{r["role"]}">\n{r["text"]}\n</report>'
        for r in project["reviews"]
    )
    return f"<paper>\n{project['paper_text'][:PAPER_CHARS]}\n</paper>\n\n{reports}"


def build_issues(extraction: Extraction, project: dict) -> tuple[list[str], list[dict]]:
    """Sections and issues as stored, with every quote checked against its source text."""
    reports = {r["label"]: r for r in project["reviews"]}
    sections = [s for s in extraction.sections if s != OVERARCHING]
    by_name = {s.lower(): s for s in sections}
    issues = []
    for n, draft in enumerate(extraction.issues, start=1):
        sources = []
        for q in draft.sources:
            report = reports.get(q.report)
            sources.append(
                {
                    "report": q.report,
                    "role": report["role"] if report else "Reviewer",
                    "passage": q.passage,
                    "highlight": q.highlight,
                    "verified": bool(report)
                    and contains(report["text"], q.passage)
                    and contains(q.passage, q.highlight),
                }
            )
        issues.append(
            {
                "id": n,
                "title": draft.title,
                "summary": draft.summary,
                "section": by_name.get(draft.section.lower(), OVERARCHING),
                "severity": draft.severity,
                "sources": sources,
                "paper_quote": draft.paper_quote,
                "paper_quote_verified": contains(project["paper_text"], draft.paper_quote),
                "author_view": None,
                "author_note": "",
            }
        )
    return sections, issues


def score(issue: dict) -> float:
    s = get_settings()
    weight = max(
        s.editor_weight if src["role"] in EDITOR_ROLES else s.reviewer_weight
        for src in issue["sources"]
    )
    author = {"more": s.author_more_weight, "less": s.author_less_weight}.get(
        issue["author_view"], 1.0
    )
    extra_reports = len({src["report"] for src in issue["sources"]}) - 1
    return round(issue["severity"] * weight * author + 0.5 * extra_reports, 2)


def apply_ranking(issues: list[dict], views: dict[int, tuple[str, str]]) -> list[dict]:
    """Set author views, scores and ranks (1 = most important)."""
    for issue in issues:
        issue["author_view"], issue["author_note"] = views.get(issue["id"], (None, ""))
        issue["score"] = score(issue)
    for rank, issue in enumerate(sorted(issues, key=lambda i: -i["score"]), start=1):
        issue["rank"] = rank
    return issues


async def _author_views(issues: list[dict], notes: str, model) -> dict[int, tuple[str, str]]:
    if not notes.strip():
        return {}
    listing = "\n".join(f"{i['id']}. {i['title']}: {i['summary']}" for i in issues)
    prompt = f"<issues>\n{listing}\n</issues>\n\n<author_thoughts>\n{notes}\n</author_thoughts>"
    result = await prioritizer.run(prompt, model=model)
    return {v.issue: (v.view, v.note) for v in result.output}


async def rank(project_id: str) -> None:
    """Rank the issues by the current notes; again if the notes changed in the meantime."""
    while True:
        project = store.get_project(project_id)
        notes = project["notes"]
        views = await _author_views(project["issues"], notes, models.get_model(project["model"]))
        store.update_project(project_id, issues=apply_ranking(project["issues"], views))
        if store.get_project(project_id)["notes"] == notes:
            store.update_project(project_id, status="ready")
            return


async def process(project_id: str) -> None:
    """Background job after an upload: extract the issues, then rank them."""
    with logfire.span("process project {project_id}", project_id=project_id):
        try:
            project = store.get_project(project_id)
            model = models.get_model(project["model"])
            result = await extractor.run(_extraction_prompt(project), model=model)
            sections, issues = build_issues(result.output, project)
            store.update_project(project_id, sections=sections, issues=issues, status="ranking")
            await rank(project_id)
        except Exception as exc:
            logger.exception("processing project %s failed", project_id)
            store.update_project(project_id, status="error", error=str(exc))


async def rerank(project_id: str) -> None:
    """Background job after the author changed their notes."""
    try:
        await rank(project_id)
    except Exception as exc:
        logger.exception("ranking project %s failed", project_id)
        store.update_project(project_id, status="error", error=str(exc))
