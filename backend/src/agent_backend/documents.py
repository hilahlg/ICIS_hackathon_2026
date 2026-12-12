"""Turn uploaded files (paper, review reports) into plain text, and check verbatim quotes.

We work on text, not on the original files, so every quote the agent makes can be checked
against the source (see `contains`). Supported: PDF, Word (.docx), plain text / Markdown.
"""

import base64
import binascii
import io
import re
import unicodedata

MAX_FILE_BYTES = 10 * 1024 * 1024
MAX_REVIEWS = 10


class UnsupportedFileError(ValueError):
    pass


def extract_text(filename: str, data_b64: str) -> str:
    """The text of an uploaded file (base64), or UnsupportedFileError."""
    try:
        data = base64.b64decode(data_b64, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise UnsupportedFileError(f"{filename}: data is not valid base64") from exc
    if len(data) > MAX_FILE_BYTES:
        raise UnsupportedFileError(f"{filename}: larger than {MAX_FILE_BYTES // 1024 // 1024} MB")

    name = filename.lower()
    try:
        if name.endswith(".pdf"):
            from pypdf import PdfReader

            text = "\n".join(
                page.extract_text() or "" for page in PdfReader(io.BytesIO(data)).pages
            )
        elif name.endswith(".docx"):
            from docx import Document

            text = "\n".join(p.text for p in Document(io.BytesIO(data)).paragraphs)
        elif name.endswith((".txt", ".md")):
            text = data.decode("utf-8")
        else:
            raise UnsupportedFileError(f"{filename}: use a PDF, Word (.docx) or text file")
    except UnsupportedFileError:
        raise
    except Exception as exc:  # broken or encrypted file
        raise UnsupportedFileError(f"{filename}: could not read the file ({exc})") from exc

    if not text.strip():
        raise UnsupportedFileError(f"{filename}: no text found (scanned PDF?)")
    return text.strip()


_QUOTES = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"', "–": "-"})


def normalize(text: str) -> str:
    """For comparing quotes: same characters (ligatures, curly quotes), whitespace, case."""
    text = unicodedata.normalize("NFKC", text).translate(_QUOTES)
    return re.sub(r"\s+", " ", text).strip().lower()


def contains(source: str, quote: str) -> bool:
    """True if `quote` appears verbatim in `source` (ignoring whitespace, case, quote style)."""
    return bool(quote.strip()) and normalize(quote) in normalize(source)
