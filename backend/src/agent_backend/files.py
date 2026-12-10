"""Turn uploaded files into prompt content the model understands.

* Images (png, jpeg, gif, webp)       -> BinaryContent: the model sees the picture.
* Text-like files (txt, md, csv, json, code, ...) -> TextContent: the file's text is put in the
  prompt, wrapped in <file name="..."> so the model knows where it starts and ends.
* Documents (pdf, docx, xlsx, pptx)  -> BinaryContent: sent to the model as a file.
Anything else is rejected.

The filename is kept on each piece (BinaryContent.identifier / TextContent.metadata) so a saved
conversation can show which files were attached.
"""

import base64
import binascii
import mimetypes

from pydantic_ai.messages import BinaryContent, TextContent, UserContent

MAX_FILE_BYTES = 10 * 1024 * 1024
MAX_FILES = 5
IMAGE_TYPES = {"image/png", "image/jpeg", "image/gif", "image/webp"}
DOCUMENT_TYPES = {
    "application/pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",  # docx
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",  # xlsx
    "application/vnd.openxmlformats-officedocument.presentationml.presentation",  # pptx
}


class UnsupportedFileError(ValueError):
    pass


def media_type_for(filename: str, declared: str | None) -> str:
    """The declared type, or a guess from the extension when the browser sent none/generic."""
    if declared and declared != "application/octet-stream":
        return declared.split(";", 1)[0].strip().lower()
    guessed, _ = mimetypes.guess_type(filename)
    return guessed or "application/octet-stream"


TEXT_APPLICATION_TYPES = {
    "application/json",
    "application/xml",
    "application/yaml",
    "application/toml",
    "application/javascript",
    "application/x-sh",
    "application/sql",
}


def _is_text(media_type: str) -> bool:
    return (
        media_type.startswith("text/")
        or media_type in TEXT_APPLICATION_TYPES
        or media_type.endswith(("+json", "+xml"))
    )


def to_prompt_content(filename: str, media_type: str | None, data_b64: str) -> UserContent:
    try:
        data = base64.b64decode(data_b64, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise UnsupportedFileError(f"{filename}: data is not valid base64") from exc
    if len(data) > MAX_FILE_BYTES:
        raise UnsupportedFileError(f"{filename}: larger than {MAX_FILE_BYTES // 1024 // 1024} MB")

    media_type = media_type_for(filename, media_type)
    if media_type in IMAGE_TYPES:
        return BinaryContent(data, media_type=media_type, identifier=filename)
    if _is_text(media_type):
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise UnsupportedFileError(f"{filename}: not UTF-8 text") from exc
        return TextContent(
            f'<file name="{filename}">\n{text}\n</file>', metadata={"filename": filename}
        )
    if media_type in DOCUMENT_TYPES:
        return BinaryContent(data, media_type=media_type, identifier=filename)
    raise UnsupportedFileError(f"{filename}: file type {media_type} is not supported")


def attachment_name(item: object) -> str | None:
    """The filename of an attached file in a saved prompt, or None if it isn't one."""
    if isinstance(item, BinaryContent):
        return item.identifier
    if isinstance(item, TextContent) and isinstance(item.metadata, dict):
        return item.metadata.get("filename")
    return None
