"""Named archives: CAI GDPR ZIP and Backyard .byaf (zip-slip, picker, generic ZIP rejected)."""

from __future__ import annotations

import io
import json
import zipfile

import pytest

from engine.chat_import import (
    FORMAT_BYAF,
    FORMAT_CAI_GDPR,
    FORMAT_UNKNOWN,
    ChatImportError,
    parse_chat_upload,
    preview_chat_upload,
    sniff_import_bytes,
)


def _zip_bytes(members: dict[str, bytes | str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, body in members.items():
            raw = body.encode("utf-8") if isinstance(body, str) else body
            zf.writestr(name, raw)
    return buf.getvalue()


def _gdpr_zip(*, chats: int = 2) -> bytes:
    characters = [{"id": "char1", "name": "Nyx"}]
    user = {"username": "Jordan"}
    messages = []
    for i in range(chats):
        cid = f"chat-{i}"
        messages.append(
            {
                "chat_id": cid,
                "author": {"is_human": True, "name": "Jordan"},
                "candidates": [{"raw_content": f"Hello {i}.", "is_final": True}],
            }
        )
        messages.append(
            {
                "chat_id": cid,
                "character_id": "char1",
                "author": {"is_human": False, "author_id": "char1"},
                "candidates": [{"raw_content": f"Reply {i}.", "is_final": True}],
            }
        )
    return _zip_bytes(
        {
            "data/character.json": json.dumps(characters),
            "data/user.json": json.dumps(user),
            "data/message.json": json.dumps(messages),
        }
    )


def _byaf_zip() -> bytes:
    char = {"displayName": "Nyx", "persona": "A night broker."}
    scene = {
        "title": "Alley",
        "messages": [
            {"type": "human", "text": "Hey."},
            {"type": "ai", "text": "Keep your voice down."},
        ],
    }
    return _zip_bytes(
        {
            "manifest.json": json.dumps({"schemaVersion": 1}),
            "characters/nyx/character.json": json.dumps(char),
            "characters/nyx/scenarios/alley.json": json.dumps(scene),
        }
    )


def test_generic_zip_still_unknown():
    raw = _zip_bytes({"readme.txt": "hello"})
    assert sniff_import_bytes(raw, "export.zip") == FORMAT_UNKNOWN
    assert sniff_import_bytes(b"PK\x03\x04not-a-chat", "export.zip") == FORMAT_UNKNOWN
    with pytest.raises(ChatImportError):
        parse_chat_upload(raw, "export.zip")


def test_gdpr_zip_preview_and_selected_import():
    raw = _gdpr_zip(chats=2)
    assert sniff_import_bytes(raw, "cai.zip") == FORMAT_CAI_GDPR
    preview = preview_chat_upload(raw, "cai.zip")
    assert preview["format"] == FORMAT_CAI_GDPR
    assert preview["archive"] is True
    assert preview["needs_selection"] is False
    assert len(preview["chats"]) == 2
    assert "messages" not in preview["chats"][0]
    assert preview["chats"][0]["character_name"] == "Nyx"
    assert preview["chats"][0]["message_count"] == 2

    parsed = parse_chat_upload(raw, "cai.zip", selected_indices=[1])
    assert parsed["format"] == FORMAT_CAI_GDPR
    assert len(parsed["chats"]) == 1
    texts = [m["text"] for m in parsed["chats"][0]["messages"]]
    assert texts == ["Hello 1.", "Reply 1."]
    assert parsed["chats"][0]["user_name"] == "Jordan"


def test_gdpr_zip_requires_selection_when_over_cap():
    raw = _gdpr_zip(chats=41)
    preview = preview_chat_upload(raw, "cai.zip")
    assert preview["needs_selection"] is True
    assert preview["archive_chat_count"] == 41
    with pytest.raises(ChatImportError, match="Select which ones"):
        parse_chat_upload(raw, "cai.zip")
    parsed = parse_chat_upload(raw, "cai.zip", selected_indices=[0, 40])
    assert len(parsed["chats"]) == 2
    assert [m["text"] for m in parsed["chats"][0]["messages"]][0] == "Hello 0."
    assert [m["text"] for m in parsed["chats"][1]["messages"]][0] == "Hello 40."


def test_zip_slip_rejected():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("data/character.json", json.dumps([{"id": "char1", "name": "Nyx"}]))
        zf.writestr("data/user.json", json.dumps({"username": "Jordan"}))
        zf.writestr(
            "data/message.json",
            json.dumps(
                [
                    {
                        "chat_id": "c1",
                        "author": {"is_human": True},
                        "candidates": [{"raw_content": "Hi.", "is_final": True}],
                    },
                    {
                        "chat_id": "c1",
                        "author": {"is_human": False, "author_id": "char1"},
                        "candidates": [{"raw_content": "Hey.", "is_final": True}],
                    },
                ]
            ),
        )
        zf.writestr("../evil.json", "nope")
    raw = buf.getvalue()
    assert sniff_import_bytes(raw, "cai.zip") == FORMAT_CAI_GDPR
    with pytest.raises(ChatImportError, match="Unsafe path"):
        parse_chat_upload(raw, "cai.zip")
    with pytest.raises(ChatImportError, match="Unsafe path"):
        preview_chat_upload(raw, "cai.zip")


def test_byaf_zip_round_trip():
    raw = _byaf_zip()
    assert sniff_import_bytes(raw, "nyx.byaf") == FORMAT_BYAF
    preview = preview_chat_upload(raw, "nyx.byaf")
    assert preview["format"] == FORMAT_BYAF
    assert preview["chats"][0]["title"] == "Alley"
    assert preview["chats"][0]["character_name"] == "Nyx"
    parsed = parse_chat_upload(raw, "nyx.byaf")
    chat = parsed["chats"][0]
    assert [m["text"] for m in chat["messages"]] == ["Hey.", "Keep your voice down."]
    assert chat["messages"][0]["is_user"] is True
    assert chat["character_persona"] == "A night broker."


def test_chat_upload_body_stops_at_archive_cap():
    import asyncio

    from fastapi import HTTPException

    from api.routers.import_chats import _CHAT_UPLOAD_MAX_BYTES, _read_capped_upload
    from engine.importing.chat_archives import MAX_UNCOMPRESSED_TOTAL

    assert _CHAT_UPLOAD_MAX_BYTES == MAX_UNCOMPRESSED_TOTAL
    assert MAX_UNCOMPRESSED_TOTAL > 10 * 1024 * 1024

    class _Upload:
        def __init__(self, *, size=None, chunk=b"xxxx"):
            self.size = size
            self._chunk = chunk
            self.reads = 0

        async def read(self, n=-1):
            self.reads += 1
            if self.reads > 20:
                return b""
            return self._chunk

    async def _go():
        declared = _Upload(size=100)
        with pytest.raises(HTTPException) as ei:
            await _read_capped_upload(declared, 8)
        assert ei.value.status_code == 413
        assert declared.reads == 0

        streamed = _Upload(chunk=b"xxxx")
        with pytest.raises(HTTPException) as ei:
            await _read_capped_upload(streamed, 8)
        assert ei.value.status_code == 413
        assert streamed.reads == 3

    asyncio.run(_go())
