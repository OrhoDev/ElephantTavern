"""SillyTavern JSONL, CAI Tools, generic, Janitor, and Backyard chat import."""

from __future__ import annotations

import json

from engine.chat_import import (
    FORMAT_CAI_TOOLS,
    FORMAT_ET_SESSION,
    FORMAT_GENERIC_CHAT,
    FORMAT_ST_CARD_JSON,
    FORMAT_ST_JSONL,
    FORMAT_UNKNOWN,
    messages_to_turn_log,
    parse_cai_tools_json,
    parse_chat_upload,
    parse_generic_chat,
    parse_sillytavern_jsonl,
    sniff_import_bytes,
)


def _st_jsonl() -> bytes:
    header = {
        "user_name": "Jordan",
        "character_name": "Nyx",
        "create_date": 1,
        "chat_metadata": {},
    }
    lines = [
        json.dumps(header),
        json.dumps(
            {
                "name": "Nyx",
                "is_user": False,
                "mes": "The alley is quiet.",
                "send_date": "January 1, 2024 12:00am",
                "swipes": ["ignored swipe"],
                "gen_started": True,
            }
        ),
        json.dumps(
            {
                "name": "Jordan",
                "is_user": True,
                "mes": '*nods* "Just passing through."',
            }
        ),
        json.dumps(
            {
                "name": "Nyx",
                "is_user": False,
                "mes": 'Nyx: "Papers, then."',
            }
        ),
    ]
    return ("\n".join(lines) + "\n").encode("utf-8")


def _cai_tools_json() -> bytes:
    return json.dumps(
        {
            "histories": {
                "histories": [
                    {
                        "msgs": [
                            {"src": {"is_human": True, "name": "You"}, "text": "Hey."},
                            {
                                "src": {"is_human": False, "name": "Nyx"},
                                "text": "Keep your voice down.",
                            },
                        ]
                    }
                ]
            }
        }
    ).encode("utf-8")


def test_sniff_st_jsonl_and_cai_tools_and_et_session():
    assert sniff_import_bytes(_st_jsonl(), "nyx.jsonl") == FORMAT_ST_JSONL
    assert sniff_import_bytes(_cai_tools_json(), "nyx.json") == FORMAT_CAI_TOOLS
    card = json.dumps({"spec": "chara_card_v3", "data": {"name": "Nyx", "description": "A broker"}}).encode()
    assert sniff_import_bytes(card, "nyx.json") == FORMAT_ST_CARD_JSON
    et = json.dumps(
        {
            "export_info": {"engine": "ElephantTavern", "format_version": "1.1"},
            "metadata": {"session_id": "abc"},
            "context": {},
            "turn_log": [],
        }
    ).encode()
    assert sniff_import_bytes(et, "save.json") == FORMAT_ET_SESSION
    assert sniff_import_bytes(b"PK\x03\x04not-a-chat", "export.zip") == FORMAT_UNKNOWN


def test_parse_st_jsonl_drops_swipes_and_keeps_user_markup():
    parsed = parse_sillytavern_jsonl(_st_jsonl(), "nyx.jsonl")
    assert parsed["format"] == FORMAT_ST_JSONL
    chat = parsed["chats"][0]
    assert chat["character_name"] == "Nyx"
    assert chat["user_name"] == "Jordan"
    texts = [m["text"] for m in chat["messages"]]
    assert "The alley is quiet." in texts
    assert '*nods* "Just passing through."' in texts
    assert all("ignored swipe" not in t for t in texts)


def test_st_jsonl_to_turn_log_shape():
    parsed = parse_sillytavern_jsonl(_st_jsonl(), "nyx.jsonl")
    chat = parsed["chats"][0]
    log = messages_to_turn_log(
        chat["messages"],
        character_name=chat["character_name"],
        user_name=chat["user_name"],
        scene="Imported chat",
    )
    assert any(e.get("bootstrap") for e in log)
    user_turn = next(e for e in log if e.get("user_input"))
    assert '*nods* "Just passing through."' in str(user_turn.get("user_input"))
    assert any(p.get("type") == "user_action" for p in user_turn.get("panels") or [])
    assert int(user_turn.get("turn") or 0) >= 1
    assert user_turn.get("drafts")


def test_parse_cai_tools_json_maps_src_is_human():
    parsed = parse_cai_tools_json(_cai_tools_json(), "nyx.json")
    assert parsed["format"] == FORMAT_CAI_TOOLS
    assert parsed["stub_recommended"] is True
    chat = parsed["chats"][0]
    assert chat["character_name"] == "Nyx"
    texts = [m["text"] for m in chat["messages"]]
    assert texts == ["Hey.", "Keep your voice down."]
    log = messages_to_turn_log(
        chat["messages"],
        character_name=chat["character_name"],
        user_name=chat["user_name"],
    )
    user_turn = next(e for e in log if e.get("user_input") == "Hey.")
    reply_text = " ".join(str(p.get("text") or "") for p in user_turn.get("panels") or [])
    assert "Keep your voice down." in reply_text


def test_cai_tools_rejects_empty_and_zip_is_not_chat():
    import pytest
    from engine.chat_import import ChatImportError

    with pytest.raises(ChatImportError):
        parse_cai_tools_json(b'{"histories":{"histories":[]}}', "empty.json")
    with pytest.raises(ChatImportError):
        parse_chat_upload(b"PK\x03\x04not-a-chat", "export.zip")


def _openai_messages() -> bytes:
    return json.dumps(
        {
            "title": "Alley",
            "messages": [
                {"role": "user", "content": "Hey."},
                {"role": "assistant", "content": "Keep your voice down."},
            ],
        }
    ).encode("utf-8")


def _sharegpt() -> bytes:
    return json.dumps(
        {
            "conversations": [
                {"from": "human", "value": "Papers?"},
                {"from": "gpt", "value": "Show them."},
            ]
        }
    ).encode("utf-8")


def _chatgpt_mapping() -> bytes:
    return json.dumps(
        {
            "title": "Alley",
            "current_node": "c",
            "mapping": {
                "a": {
                    "parent": None,
                    "message": {
                        "author": {"role": "system"},
                        "content": {"content_type": "text", "parts": ["ignore"]},
                    },
                },
                "b": {
                    "parent": "a",
                    "message": {
                        "author": {"role": "user"},
                        "content": {"content_type": "text", "parts": ["Hey."]},
                    },
                },
                "c": {
                    "parent": "b",
                    "children": [],
                    "message": {
                        "author": {"role": "assistant", "name": "Nyx"},
                        "content": {"content_type": "text", "parts": ["Keep your voice down."]},
                    },
                },
            },
        }
    ).encode("utf-8")


def test_generic_openai_sharegpt_chatgpt_and_transcript():
    openai = parse_generic_chat(_openai_messages(), "alley.json")
    assert openai["format"] == FORMAT_GENERIC_CHAT
    assert [m["text"] for m in openai["chats"][0]["messages"]] == ["Hey.", "Keep your voice down."]
    assert openai["chats"][0]["messages"][0]["is_user"] is True

    share = parse_chat_upload(_sharegpt(), "nyx.json")
    assert share["format"] == FORMAT_GENERIC_CHAT
    assert [m["text"] for m in share["chats"][0]["messages"]] == ["Papers?", "Show them."]

    gpt = parse_chat_upload(_chatgpt_mapping(), "chatgpt.json")
    texts = [m["text"] for m in gpt["chats"][0]["messages"]]
    assert texts == ["Hey.", "Keep your voice down."]
    assert gpt["chats"][0]["character_name"] == "Nyx"

    transcript = parse_chat_upload(b"Jordan: Hey.\nNyx: Keep your voice down.\n", "alley.txt")
    assert transcript["format"] == FORMAT_GENERIC_CHAT
    assert transcript["chats"][0]["user_name"] == "Jordan"
    assert transcript["chats"][0]["character_name"] == "Nyx"

    jsonl = (
        '{"role":"user","content":"Hi."}\n{"role":"assistant","content":"Hello."}\n'
    ).encode("utf-8")
    assert sniff_import_bytes(jsonl, "dump.jsonl") == FORMAT_GENERIC_CHAT
    parsed = parse_chat_upload(jsonl, "dump.jsonl")
    assert [m["text"] for m in parsed["chats"][0]["messages"]] == ["Hi.", "Hello."]


def _janitor_wrapper() -> bytes:
    return json.dumps(
        {
            "character": {"name": "Nyx"},
            "chat": {
                "messages": [
                    {"role": "user", "content": "Hey."},
                    {"is_bot": True, "message": "Keep your voice down."},
                ]
            },
        }
    ).encode("utf-8")


def _backyard_chatitems() -> bytes:
    return json.dumps(
        {
            "character": {"name": "Nyx"},
            "ChatItems": [
                {"input": "Hey.", "output": "Keep your voice down.", "createdAt": 1},
                {"input": "Papers?", "output": "Show them.", "createdAt": 2},
            ],
        }
    ).encode("utf-8")


def test_janitor_wrapper_json_sniff_and_parse():
    from engine.chat_import import FORMAT_JANITOR

    raw = _janitor_wrapper()
    assert sniff_import_bytes(raw, "nyx.json") == FORMAT_JANITOR
    parsed = parse_chat_upload(raw, "nyx.json")
    assert parsed["format"] == FORMAT_JANITOR
    chat = parsed["chats"][0]
    assert chat["character_name"] == "Nyx"
    assert [m["text"] for m in chat["messages"]] == ["Hey.", "Keep your voice down."]
    assert chat["messages"][0]["is_user"] is True
    assert chat["messages"][1]["is_user"] is False

    nested = json.dumps(
        {
            "data": {
                "chat": {
                    "messages": [
                        {"role": "user", "content": "Hi."},
                        {"is_bot": True, "message": "Hello."},
                    ]
                }
            }
        }
    ).encode("utf-8")
    assert sniff_import_bytes(nested, "dump.json") == FORMAT_JANITOR
    nested_parsed = parse_chat_upload(nested, "dump.json")
    assert [m["text"] for m in nested_parsed["chats"][0]["messages"]] == ["Hi.", "Hello."]


def test_backyard_chatitems_input_then_output():
    from engine.chat_import import FORMAT_BACKYARD

    raw = _backyard_chatitems()
    assert sniff_import_bytes(raw, "Nyx.json") == FORMAT_BACKYARD
    parsed = parse_chat_upload(raw, "Nyx.json")
    assert parsed["format"] == FORMAT_BACKYARD
    texts = [m["text"] for m in parsed["chats"][0]["messages"]]
    assert texts == ["Hey.", "Keep your voice down.", "Papers?", "Show them."]
    flags = [m["is_user"] for m in parsed["chats"][0]["messages"]]
    assert flags == [True, False, True, False]
    assert parsed["chats"][0]["character_name"] == "Nyx"


def test_sniff_generic_does_not_steal_cards_or_st():
    assert sniff_import_bytes(_st_jsonl(), "nyx.jsonl") == FORMAT_ST_JSONL
    card = json.dumps({"spec": "chara_card_v3", "data": {"name": "Nyx", "description": "A broker"}}).encode()
    assert sniff_import_bytes(card, "nyx.json") == FORMAT_ST_CARD_JSON
    assert sniff_import_bytes(_openai_messages(), "alley.json") == FORMAT_GENERIC_CHAT
    assert sniff_import_bytes(b"Jordan: Hey.\nNyx: Later.\n", "alley.txt") == FORMAT_GENERIC_CHAT


def test_import_chats_writes_character_dm_session(tmp_path, monkeypatch):
    """Imported JSONL becomes a parked Character DM save (never GAME_SESSION)."""
    worlds = tmp_path / "worlds"
    worlds.mkdir()
    lib = tmp_path / "library"
    lib.mkdir()
    (lib / "characters.json").write_text("{}", encoding="utf-8")
    standalone = worlds / "standalone"
    standalone.mkdir()
    (standalone / "config.json").write_text("{}", encoding="utf-8")
    (standalone / "characters.json").write_text("{}", encoding="utf-8")
    (standalone / "world.json").write_text("{}", encoding="utf-8")

    monkeypatch.setattr("engine.authoring.WORLDS_DIR", worlds)
    monkeypatch.setattr("engine.character_storage.WORLDS_DIR", worlds)
    monkeypatch.setattr("engine.dm_sandbox.WORLDS_DIR", worlds)
    monkeypatch.setattr("engine.studio.library_manager.WORLDS_DIR", worlds)
    monkeypatch.setattr("engine.studio.world_authoring.WORLDS_DIR", worlds)
    monkeypatch.setattr("engine.catalog_resolve.WORLDS_DIR", worlds)
    monkeypatch.setattr("engine.state_manager.ROOT_DIR", tmp_path)

    sess_db = tmp_path / "saves" / "engine.db"
    sess_db.parent.mkdir()
    monkeypatch.setattr("engine.session_store.DB_PATH", sess_db)
    monkeypatch.setattr("engine.session_store._schema_ready", False)
    monkeypatch.setattr("engine.memory_store.DB_PATH", tmp_path / "saves" / "mem.db")
    monkeypatch.setattr("engine.memory_store._schema_ready", False)
    from engine.memory_store import ensure_schema

    ensure_schema()

    from api.state import GAME_SESSION
    from engine.chat_import import import_chats_to_sessions
    from engine.context import export_session, load_session

    before = dict(GAME_SESSION)
    parsed = parse_sillytavern_jsonl(_st_jsonl(), "nyx.jsonl")
    out = import_chats_to_sessions(parsed)
    assert out["sessions"]
    sid = out["sessions"][0]["session_id"]
    pkg = load_session(sid)
    assert pkg is not None
    meta = pkg.get("metadata") or {}
    ctx = pkg.get("context") or {}
    assert str(meta.get("chat_mode") or ctx.get("chat_mode")) == "character_dm"
    assert ctx.get("memory_isolated") is True
    assert str(meta.get("memory_mode") or ctx.get("memory_mode") or "") == "event_sourced"
    assert str(meta.get("world") or "").lower() != "unknown"
    log = pkg.get("turn_log") or []
    assert any((e or {}).get("user_input") for e in log if isinstance(e, dict))
    from engine.memory.retrieval import filter_episodic_hits_for_prompt, retrieve_memory_context
    from engine.memory_store import resolve_memory_event_id

    mem_sid = resolve_memory_event_id(ctx)
    hits = retrieve_memory_context(
        "Papers then",
        session_id=mem_sid,
        include_graph=False,
        total_limit=5,
        limit_per_source=5,
        scene_names=["Nyx", "Jordan"],
    )
    injectable = filter_episodic_hits_for_prompt(hits)
    assert injectable
    assert any("Papers" in str(h.get("content") or "") for h in injectable.values())
    exported = export_session(sid)
    assert (exported.get("export_info") or {}).get("engine") == "ElephantTavern"
    assert GAME_SESSION.get("session_id") == before.get("session_id")
    assert GAME_SESSION.get("context") is before.get("context")


def _isolate_chat_import(tmp_path, monkeypatch):
    worlds = tmp_path / "worlds"
    worlds.mkdir()
    lib = tmp_path / "library"
    lib.mkdir()
    (lib / "characters.json").write_text("{}", encoding="utf-8")
    standalone = worlds / "standalone"
    standalone.mkdir()
    (standalone / "config.json").write_text("{}", encoding="utf-8")
    (standalone / "characters.json").write_text("{}", encoding="utf-8")
    (standalone / "world.json").write_text("{}", encoding="utf-8")
    for mod in (
        "engine.authoring",
        "engine.character_storage",
        "engine.dm_sandbox",
        "engine.studio.library_manager",
        "engine.studio.world_authoring",
        "engine.catalog_resolve",
    ):
        monkeypatch.setattr(f"{mod}.WORLDS_DIR", worlds)
    monkeypatch.setattr("engine.state_manager.ROOT_DIR", tmp_path)
    sess_db = tmp_path / "saves" / "engine.db"
    sess_db.parent.mkdir()
    monkeypatch.setattr("engine.session_store.DB_PATH", sess_db)
    monkeypatch.setattr("engine.session_store._schema_ready", False)
    monkeypatch.setattr("engine.memory_store.DB_PATH", tmp_path / "saves" / "mem.db")
    monkeypatch.setattr("engine.memory_store._schema_ready", False)
    from engine.memory_store import ensure_schema

    ensure_schema()
    return worlds


def test_failed_chat_rolls_back_its_stub(tmp_path, monkeypatch):
    import pytest
    from engine.chat_import import import_chats_to_sessions

    _isolate_chat_import(tmp_path, monkeypatch)

    def boom(**_kwargs):
        raise RuntimeError("disk")

    monkeypatch.setattr("engine.importing.chat_import._write_character_dm_session", boom)
    parsed = parse_sillytavern_jsonl(_st_jsonl(), "nyx.jsonl")
    with pytest.raises(RuntimeError, match="disk"):
        import_chats_to_sessions(parsed)
    chars = list((tmp_path / "library" / "characters").glob("*.json"))
    assert chars == []


def test_earlier_chat_stays_when_a_later_chat_fails(tmp_path, monkeypatch):
    import pytest
    from engine.chat_import import import_chats_to_sessions

    _isolate_chat_import(tmp_path, monkeypatch)
    calls = {"n": 0}

    def write(**_kwargs):
        calls["n"] += 1
        if calls["n"] > 1:
            raise RuntimeError("disk")
        return "sess-kept"

    monkeypatch.setattr("engine.importing.chat_import._write_character_dm_session", write)
    parsed = parse_sillytavern_jsonl(_st_jsonl(), "nyx.jsonl")
    first = parsed["chats"][0]
    second = dict(first)
    second["character_name"] = "Other"
    second["title"] = "Other"
    parsed["chats"] = [first, second]
    with pytest.raises(RuntimeError, match="disk"):
        import_chats_to_sessions(parsed)
    names = sorted(p.stem for p in (tmp_path / "library" / "characters").glob("*.json"))
    assert names == ["nyx"]


def test_import_session_seeds_lane_b_from_turn_log():
    from engine.context.session_persist import export_session, import_session
    from engine.memory.retrieval import filter_episodic_hits_for_prompt, retrieve_memory_context
    from engine.memory_store import resolve_memory_event_id

    pkg = {
        "metadata": {"session_id": "import-roundtrip", "world": "standalone", "label": "Nyx"},
        "context": {
            "memory_session_id": "import-roundtrip-mem",
            "memory_isolated": True,
            "chat_mode": "character_dm",
            "user_character": "jordan",
            "user_character_label": "Jordan",
            "characters": [
                {"name": "Jordan", "character_id": "jordan"},
                {"name": "Nyx", "character_id": "nyx"},
            ],
            "scene": "Alley",
        },
        "turn_log": [
            {
                "turn": 1,
                "user_input": "Just passing through.",
                "panels": [{"type": "dialogue", "text": 'Nyx: "Papers, then."'}],
            }
        ],
    }
    result = import_session(pkg)
    sid = result["session_id"]
    assert sid != "import-roundtrip"
    assert result.get("memory_imported") is True
    exported = export_session(sid)
    assert (exported.get("export_info") or {}).get("format_version") == "1.2"
    ctx = exported["context"]
    mem_sid = resolve_memory_event_id(ctx)
    hits = retrieve_memory_context(
        "Papers then",
        session_id=mem_sid,
        include_graph=False,
        total_limit=5,
        limit_per_source=5,
        scene_names=["Nyx", "Jordan"],
    )
    injectable = filter_episodic_hits_for_prompt(hits)
    assert 1 in injectable
    assert "Papers" in injectable[1]["content"]
