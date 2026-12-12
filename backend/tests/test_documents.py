"""Text extraction from uploads and verbatim quote checks."""

import base64
import io

import pytest
from agent_backend.documents import UnsupportedFileError, contains, extract_text, paragraphs


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


def test_text_and_markdown_files():
    assert extract_text("notes.md", b64(b"# Hi\nthere")) == "# Hi\nthere"


def test_docx_files():
    from docx import Document

    doc = Document()
    doc.add_paragraph("First paragraph.")
    doc.add_paragraph("Second one.")
    buf = io.BytesIO()
    doc.save(buf)
    text = extract_text("review.docx", b64(buf.getvalue()))
    assert paragraphs(text) == ["First paragraph.", "Second one."]


def test_paragraphs_of_text_files():
    text = "First para\nwraps here.\n\n  \nSecond."
    assert paragraphs(text) == ["First para wraps here.", "Second."]


def test_paragraphs_of_pdf_text():
    """PDF text has no blank lines: a short line ends a paragraph; page headers are dropped."""
    full = "x" * 60
    text = "\n".join(
        [
            "1. Heading",
            f"{full} non-",
            "generative tools.",
            "Journal header",
            f"{full}",
            f"{full}",
            "end.",
            "Journal header",
            "Journal header",
            "Page 2 of 9",
            "Page 3 of 9",
            "Page 4 of 9",
        ]
    )
    assert paragraphs(text) == [
        "1. Heading",
        f"{full} non-generative tools.",
        f"{full} {full} end.",
    ]


@pytest.mark.parametrize(
    ("name", "data", "error"),
    [
        ("a.exe", b64(b"MZ"), "use a PDF"),
        ("a.txt", "not base64!", "not valid base64"),
        ("a.txt", b64(b"   "), "no text found"),
        ("a.pdf", b64(b"not a pdf"), "could not read"),
    ],
)
def test_bad_files_are_refused(name, data, error):
    with pytest.raises(UnsupportedFileError, match=error):
        extract_text(name, data)


def test_quotes_match_despite_line_breaks_case_and_quote_style():
    source = "The authors\nclaim that “trust” is central. The ﬁndings are weak."
    assert contains(source, 'claim that "trust" is central')
    assert contains(source, "the findings")
    assert not contains(source, "trust is central")  # not verbatim
    assert not contains(source, "  ")  # empty quote
