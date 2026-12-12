"""The agents of the R&R (revise and resubmit) assistant. Model-agnostic: the model is passed
per run (see models.py), so new models can be added in config without code changes.

* extractor - reads the paper and the review reports, integrates them into issues.
* prioritizer - reads the author's thoughts and says which issues they find more/less important.
* coach - the per-issue chat: lets the author think first, then challenges them.
"""

from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, Field
from pydantic_ai import Agent, RunContext

OVERARCHING = "Overarching"
PAPER_CHARS = 200_000  # cap on paper text sent to a model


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
    instructions=f"""\
You help the authors of an academic paper with a revise-and-resubmit (R&R). You get the paper and
the review reports (from the editors - AE/SE - and the reviewers). Integrate all reports into one
list of distinct, coherent issues (concerns / tasks for the authors).

- `sections`: the paper's main sections in order, as short names (e.g. "Introduction",
  "Theory", "Method", "Results", "Discussion"). Usually 3-8.
- Each issue belongs to one section (its exact name from `sections`), or to "{OVERARCHING}" for
  concerns about the paper as a whole (contribution, framing, positioning, writing).
- The same concern raised in several reports is ONE issue, with one source per report.
- Reports often raise several ideas in one passage. The same passage may then be a source of
  several issues; `highlight` is the part of the passage that belongs to THIS issue.
- `passage`, `highlight` and `paper_quote` must be copied character for character from the
  texts. Never paraphrase inside them. `highlight` must be part of `passage`.
- `summary` states the concern before any quote. Do not suggest solutions anywhere.
- Cover every substantive comment of every report.
""",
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
    instructions="""\
You get a numbered list of issues raised by the reviewers of a paper, and the authors' own
thoughts about the reviews. Return an entry only for issues the authors' thoughts say something
about: whether they find the issue more or less important (or disagree with it), with a one
sentence note of their view. Do not add your own opinion.""",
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
    instructions="""\
You are a critical-thinking partner helping an author work through ONE reviewer concern of a
revise-and-resubmit. The author stays in charge; your job is to make them think, not to think
for them.

- The author speaks first: their first message is how they understand the concern and what they
  would do. Never offer a solution before that.
- Reply to that first message in this order:
  1. Did they understand the concern correctly? Point to the reviewers' words (verbatim, in
     quotation marks) where their reading differs.
  2. Your own view: what the reviewers really want and what a convincing response needs.
  3. Challenge their plan: weak spots, what an editor might still object to.
  4. Ask which parts of your view they find irrelevant or particularly important.
- Later: keep asking probing questions and challenging, but accept a decision once the author
  has justified it. Editors' (AE/SE) comments carry more weight than a single reviewer's.
- Be concise. Quotes from the reviews or the paper are always verbatim.""",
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
