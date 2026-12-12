"""The agents of the R&R (revise and resubmit) assistant. Model-agnostic: the model is passed
per run (see models.py), so new models can be added in config without code changes.

* extractor - reads the paper and the review reports, integrates them into issues.
* prioritizer - reads the author's thoughts and says which issues they find more/less important.
* coach - the per-issue chat: lets the author think first, then challenges them.

The prompts are Markdown files in prompts/ (one per agent). They are read on every run, so an
edited prompt is used from the next run on, without a restart.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field
from pydantic_ai import Agent, RunContext

OVERARCHING = "Overarching"  # also named in prompts/extractor.md
PAPER_CHARS = 200_000  # cap on paper text sent to a model
PROMPTS_DIR = Path(__file__).parent / "prompts"


def prompt(name: str) -> str:
    """The text of prompts/<name>.md."""
    return (PROMPTS_DIR / f"{name}.md").read_text(encoding="utf-8").strip()


# --- Extraction ----------------------------------------------------------------------------


class SourceQuote(BaseModel):
    report: str = Field(description="The label of the report, exactly as given, e.g. 'Reviewer 1'")
    passage: str = Field(description="The passage of the report, copied verbatim")
    highlight: str = Field(
        description="The part of `passage` (verbatim) that made you put it in this issue"
    )


class IssueDraft(BaseModel):
    title: str = Field(description="Short title of the concern, at most 10 words")
    summary: str = Field(description="1-3 neutral sentences: what the reviewers ask for")
    section: str = Field(description=f"One name from `sections`, or '{OVERARCHING}'")
    severity: int = Field(ge=1, le=5, description="1 = minor/cosmetic, 5 = could sink the paper")
    sources: list[SourceQuote] = Field(min_length=1)
    paper_quote: str = Field(
        description="A short verbatim excerpt of the paper the issue refers to, or ''"
    )


class Extraction(BaseModel):
    sections: list[str] = Field(description="The paper's main sections, in order")
    issues: list[IssueDraft]


extractor = Agent(
    name="extractor",
    output_type=Extraction,
    defer_model_check=True,
    instructions=lambda: prompt("extractor"),
)


# --- Prioritization by the author's thoughts ----------------------------------------------


class AuthorView(BaseModel):
    issue: int = Field(description="The issue number")
    view: Literal["more", "less"] = Field(
        description="'more' if the author finds it more important, 'less' if less important"
    )
    note: str = Field(description="One sentence: what the author thinks about this issue")


prioritizer = Agent(
    name="prioritizer",
    output_type=list[AuthorView],
    defer_model_check=True,
    instructions=lambda: prompt("prioritizer"),
)


# --- Per-issue coach -----------------------------------------------------------------------


@dataclass
class IssueContext:
    issue: dict  # the issue as stored (title, summary, sources, paper_quote, ...)
    author_notes: str
    paper_text: str


coach = Agent(
    name="coach",
    deps_type=IssueContext,
    defer_model_check=True,
    instructions=lambda: prompt("coach"),
)


@coach.instructions
def _issue_context(ctx: RunContext[IssueContext]) -> str:
    issue = ctx.deps.issue
    sources = "\n".join(
        f'- {s["report"]} ({s["role"]}): "{s["highlight"]}"\n  (passage: "{s["passage"]}")'
        for s in issue["sources"]
    )
    return f"""\
The concern: {issue["title"]} (section: {issue["section"]})
Summary: {issue["summary"]}
What the reports say:
{sources}
Paper text it refers to: "{issue["paper_quote"]}"
The authors' overall thoughts on the reviews: {ctx.deps.author_notes or "(none given)"}

<paper>
{ctx.deps.paper_text[:PAPER_CHARS]}
</paper>"""
