"""Text extraction from uploads and verbatim quote checks."""

import base64
import io

import pytest
from agent_backend.documents import UnsupportedFileError, contains, extract_text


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
    assert extract_text("review.docx", b64(buf.getvalue())) == "First paragraph.\nSecond one."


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
