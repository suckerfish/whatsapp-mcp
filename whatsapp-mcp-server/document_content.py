"""Return a WhatsApp document's raw bytes as MCP embedded-resource content.

download_media only returns a path inside the server's filesystem, which a
remote client (claude.ai, a cloud agent) cannot open. This module reads the
file and wraps it as an EmbeddedResource with a MIME type, so the client gets
the document itself. Text files go back as text; everything else as a base64
blob. Nothing is converted: whether a client can read a given format (PDF,
docx, ...) is up to the client.
"""

from __future__ import annotations

import base64
import mimetypes
import sqlite3
from pathlib import Path
from urllib.parse import quote, unquote

from mcp.types import BlobResourceContents, EmbeddedResource, TextResourceContents

import whatsapp

# Base64 grows a payload by a third, so 10 MB of file is ~13.4 MB on the wire.
MAX_DOCUMENT_BYTES = 10_000_000

# The bridge saves documents with no extension, so the stored filename is the
# best type hint. These magic bytes cover files whose name gives none.
_MAGIC = (
    (b"%PDF-", "application/pdf"),
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"\xff\xd8\xff", "image/jpeg"),
    (b"GIF8", "image/gif"),
)

# Office Open XML types mimetypes may not know on a slim image.
_EXTRA_TYPES = {
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".md": "text/markdown",
    ".csv": "text/csv",
}

_TEXT_TYPES = {"application/json", "application/xml", "application/x-yaml"}


class DocumentError(Exception):
    """A document cannot be returned; the message is safe to show the user."""


def stored_media_info(message_id: str, chat_jid: str) -> tuple[str | None, str | None]:
    """Return (media_type, filename) for a message, or (None, None) if unknown."""
    try:
        conn = whatsapp._connect_messages_db()
    except FileNotFoundError:
        return None, None
    try:
        row = conn.execute(
            "SELECT media_type, filename FROM messages WHERE id = ? AND chat_jid = ?",
            (message_id, chat_jid),
        ).fetchone()
    except sqlite3.Error:
        return None, None
    finally:
        conn.close()
    return (row[0], row[1]) if row else (None, None)


def guess_mime_type(filename: str | None, head: bytes) -> str:
    """Pick a MIME type from the original filename, then from magic bytes."""
    if filename:
        suffix = Path(filename).suffix.lower()
        if suffix in _EXTRA_TYPES:
            return _EXTRA_TYPES[suffix]
        guessed, _ = mimetypes.guess_type(filename)
        if guessed:
            return guessed
    for magic, mime in _MAGIC:
        if head.startswith(magic):
            return mime
    return "application/octet-stream"


def is_text_type(mime_type: str) -> bool:
    return mime_type.startswith("text/") or mime_type in _TEXT_TYPES


def resource_uri(chat_jid: str, message_id: str, filename: str | None) -> str:
    # Some stored filenames are already percent-encoded; decode once so they
    # are not encoded twice.
    name = quote(unquote(filename) if filename else message_id, safe="")
    return f"whatsapp-media://{quote(chat_jid, safe='')}/{quote(message_id, safe='')}/{name}"


def build_document_resource(path: str | Path, chat_jid: str, message_id: str, filename: str | None) -> EmbeddedResource:
    """Read a downloaded document and wrap it as an MCP embedded resource.

    Raises:
        DocumentError: when the file is missing, too large, or a text file
            is not valid UTF-8 (it is then sent as a blob instead).
    """
    source = Path(path)
    if not source.is_file():
        raise DocumentError(f"Document file not found: {source.name}")
    size = source.stat().st_size
    if size > MAX_DOCUMENT_BYTES:
        raise DocumentError(f"Document is {size:,} bytes; the limit is {MAX_DOCUMENT_BYTES:,} bytes")

    data = source.read_bytes()
    mime_type = guess_mime_type(filename, data[:16])
    uri = resource_uri(chat_jid, message_id, filename)

    if is_text_type(mime_type):
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            pass
        else:
            return EmbeddedResource(
                type="resource",
                resource=TextResourceContents(uri=uri, mimeType=mime_type, text=text),
            )

    return EmbeddedResource(
        type="resource",
        resource=BlobResourceContents(uri=uri, mimeType=mime_type, blob=base64.b64encode(data).decode("ascii")),
    )
