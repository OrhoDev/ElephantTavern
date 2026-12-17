"""engine.ingest dispatcher sniff and ZIP rejection."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from engine.chat_import import (
    FORMAT_CAI_TOOLS,
    FORMAT_ET_SESSION,
    FORMAT_ST_JSONL,
    FORMAT_UNKNOWN,
    sniff_import_bytes,
)
from engine.ingest import IngestError, dispatch_import_bytes
from tests.helpers.chat_import_fixtures import cai_tools_json as _cai_tools_json
from tests.helpers.chat_import_fixtures import st_jsonl as _st_jsonl


def test_ingest_sniff_png_jsonl_et_zip():
    assert sniff_import_bytes(_st_jsonl(), "nyx.jsonl") == FORMAT_ST_JSONL
    assert sniff_import_bytes(_cai_tools_json(), "nyx.json") == FORMAT_CAI_TOOLS
    et = json.dumps(
        {
            "export_info": {"engine": "ElephantTavern", "format_version": "1.2"},
            "metadata": {"session_id": "abc"},
            "context": {},
            "turn_log": [],
        }
    ).encode()
    assert sniff_import_bytes(et, "save.json") == FORMAT_ET_SESSION
    assert sniff_import_bytes(b"PK\x03\x04not-a-chat", "pack.etw") == FORMAT_UNKNOWN
    assert sniff_import_bytes(b"PK\x03\x04not-a-chat", "export.zip") == FORMAT_UNKNOWN


def test_dispatch_rejects_zip_and_empty():
    with pytest.raises(IngestError):
        dispatch_import_bytes(b"PK\x03\x04nope", "export.zip")
    with pytest.raises(IngestError, match="Empty"):
        dispatch_import_bytes(b"", "x.json")


def test_dispatch_et_session_mints_new_id():
    raw = json.dumps(
        {
            "export_info": {"engine": "ElephantTavern", "format_version": "1.1"},
            "metadata": {"session_id": "keep-me"},
            "context": {
                "user_character_label": "Jordan",
                "characters": [{"name": "Jordan", "character_id": "jordan"}],
                "scene": "Alley",
            },
            "turn_log": [
                {
                    "turn": 1,
                    "user_input": "Hi",
                    "panels": [{"type": "narration", "text": "Nyx nodded."}],
                }
            ],
        }
    ).encode()
    out = dispatch_import_bytes(raw, "save.json")
    assert out["kind"] == "session"
    assert out["session_id"] != "keep-me"
    assert out.get("success") is True


def test_chat_import_source_does_not_import_api_init_runtime():
    text = Path("engine/chat_import.py").read_text(encoding="utf-8")
    assert "api.init_runtime" not in text
    assert "api.play_runtime" not in text
    demo = Path("engine/demo_session.py").read_text(encoding="utf-8")
    assert "api.init_runtime" not in demo
    assert "api.play_runtime" not in demo
