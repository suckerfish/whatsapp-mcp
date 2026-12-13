"""get_document returns a document's raw bytes as an embedded resource."""

import base64

import document_content
import main

PDF = b"%PDF-1.4\n%fake\n"


def _stub(monkeypatch, path, media_type="document", filename=None):
    monkeypatch.setattr(main, "whatsapp_download_media", lambda *_a: str(path))
    monkeypatch.setattr(document_content, "stored_media_info", lambda *_a: (media_type, filename))


async def test_pdf_without_extension_is_a_pdf_blob(tmp_path, monkeypatch):
    src = tmp_path / "document_20260101_000000_ABC"
    src.write_bytes(PDF)
    _stub(monkeypatch, src)

    content = (await main.mcp.call_tool("get_document", {"message_id": "ABC", "chat_jid": "1@s.whatsapp.net"}))[0]

    assert content.type == "resource"
    assert content.resource.mimeType == "application/pdf"
    assert base64.b64decode(content.resource.blob) == PDF


async def test_stored_filename_sets_office_type(tmp_path, monkeypatch):
    src = tmp_path / "document_x"
    src.write_bytes(b"PK\x03\x04rest")
    _stub(monkeypatch, src, filename="Homework 3.docx")

    content = (await main.mcp.call_tool("get_document", {"message_id": "m", "chat_jid": "c@g.us"}))[0]

    assert content.resource.mimeType.endswith("wordprocessingml.document")
    assert str(content.resource.uri).endswith("/Homework%203.docx")


async def test_text_file_comes_back_as_text(tmp_path, monkeypatch):
    src = tmp_path / "document_t"
    src.write_text("a,b\n1,2\n")
    _stub(monkeypatch, src, filename="data.csv")

    content = (await main.mcp.call_tool("get_document", {"message_id": "m", "chat_jid": "c@g.us"}))[0]

    assert content.resource.mimeType == "text/csv"
    assert content.resource.text == "a,b\n1,2\n"


def test_voice_note_is_refused_before_download(monkeypatch):
    monkeypatch.setattr(document_content, "stored_media_info", lambda *_a: ("audio", None))
    monkeypatch.setattr(
        main, "whatsapp_download_media", lambda *_a: (_ for _ in ()).throw(AssertionError("no download"))
    )

    assert main.get_document("m", "c")["success"] is False


def test_oversized_file_is_refused(tmp_path, monkeypatch):
    src = tmp_path / "big"
    src.write_bytes(PDF)
    _stub(monkeypatch, src)
    monkeypatch.setattr(document_content, "MAX_DOCUMENT_BYTES", 4)

    result = main.get_document("m", "c")

    assert result["success"] is False and "limit" in result["message"]


def test_percent_encoded_filename_is_not_encoded_twice():
    uri = document_content.resource_uri("c@g.us", "m", "%EA%B5%AC%EB%A7%A4.xlsx")

    assert uri.endswith("/%EA%B5%AC%EB%A7%A4.xlsx")
