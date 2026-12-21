"""Unit checks for ElephantTavern character import helpers."""

from __future__ import annotations

import base64
import binascii
import json
import struct
import zlib
from pathlib import Path

import pytest

from engine.card_ingestor import map_card_to_engine_character
from engine.card_parser import parse_card_source
from engine.studio.studio_character_import import (
    card_to_character,
    extract_chara_from_png,
    import_sillytavern_card_bytes,
    normalize_card,
)


def test_normalize_v2_flat():
    v2_raw = {
        "name": "Test",
        "description": "A warrior",
        "personality": "Brave",
        "first_mes": "Hello",
    }
    norm = normalize_card(v2_raw)
    assert norm["name"] == "Test"
    assert norm["first_message"] == "Hello"
    assert norm["source_format"] == "V2"


def test_normalize_v3_wrap():
    v3_raw = {"spec": "chara_card_v3", "data": {"name": "Test", "description": "A wizard"}}
    norm = normalize_card(v3_raw)
    assert norm["name"] == "Test"
    assert norm["description"] == "A wizard"
    assert norm["source_format"] == "chara_card_v3"


def test_card_to_character_does_not_invent_et_fields():
    n = normalize_card({"name": "X", "description": "big", "personality": "", "scenario": "", "tags": [], "spec": "V2"})
    c = card_to_character(n)
    assert c["name"] == "X"
    assert c["source"].startswith("Imported from SillyTavern")
    assert "background" not in c
    assert "speaking_style" not in c


def test_map_card_leaves_et_fields_empty_and_maps_alternates():
    warnings = []
    char = map_card_to_engine_character(
        parse_card_source({
            "name": "Nyx",
            "description": "Silver hair, black coat.\n\nGrew up on the docks.",
            "personality": "Dry",
            "first_mes": "Hey.",
            "alternate_greetings": ["Later that night…", "In the rain."],
        }),
        warnings,
    )
    assert char["speech_style"] == ""
    assert char["combat_behavior"] == ""
    assert char["goals"] == []
    assert "Natural speech" not in json.dumps(char)
    assert char["starting_scenarios"][0]["scenario"] == "Later that night…"
    assert "alternate greeting" not in " ".join(warnings).lower()
    assert "silver hair" in char["appearance"].lower()
    assert "docks" in char["background"].lower()
    assert char["personality"] == "Dry"
    assert "Alternate greetings:" not in char.get("background", "")


def test_extract_png_rejects_random_bytes():
    assert extract_chara_from_png(b"not a png") is None


def test_extract_png_reads_minimal_placeholder(monkeypatch):
    monkeypatch.setattr(
        "engine.studio.studio_character_import.read_character_card_png",
        lambda b: {"name": "Patched", "description": "", "personality": ""},
    )
    png_header = b"\x89PNG\r\n\x1a\n" + b"\x00" * 40
    d = extract_chara_from_png(png_header)
    assert d is not None
    assert d.get("name") == "Patched"


from tests.helpers.worlds_dir import patch_worlds_dir as _patch_worlds_dir


def test_import_world_scaffold_creates_imported(tmp_path, monkeypatch):
    worlds = tmp_path / "worlds"
    _patch_worlds_dir(monkeypatch, worlds)
    from engine.card_ingestor import _ensure_world_scaffold

    _ensure_world_scaffold("imported")
    assert (worlds / "imported" / "config.json").is_file()
    assert (worlds / "imported" / "characters.json").is_file()


def test_import_resolve_world_id_scaffolds_missing_world(tmp_path, monkeypatch):
    from engine.studio.world_authoring import world_exists

    worlds = tmp_path / "worlds"
    _patch_worlds_dir(monkeypatch, worlds)

    from api import _import_resolve_world_id

    wid = _import_resolve_world_id("imported")
    assert wid == "imported"
    assert world_exists("imported")


def _png_chunk(tag: bytes, data: bytes) -> bytes:
    crc = binascii.crc32(tag + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)


def _minimal_png(extra_chunk: bytes) -> bytes:
    ihdr = struct.pack(">IIBBBBB", 1, 1, 8, 6, 0, 0, 0)
    raw_scanline = b"\x00" + b"\x00\x00\x00\x00"
    comp = zlib.compress(raw_scanline)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", ihdr)
        + extra_chunk
        + _png_chunk(b"IDAT", comp)
        + _png_chunk(b"IEND", b"")
    )


def _card_payload(name: str, **data_extra) -> dict:
    data = {
        "name": name,
        "description": "A test bot",
        "personality": "calm",
        "scenario": "Lab",
        "first_mes": "Hello.",
        "mes_example": "",
    }
    data.update(data_extra)
    return {"spec": "chara_card_v2", "spec_version": "2.0", "data": data}


def _png_text_chara(card: dict) -> bytes:
    b64 = base64.b64encode(json.dumps(card).encode("utf-8"))
    return _minimal_png(_png_chunk(b"tEXt", b"chara\x00" + b64))


def _png_ztxt_chara(card: dict) -> bytes:
    b64 = base64.b64encode(json.dumps(card).encode("utf-8"))
    zpayload = b"chara\x00\x00" + zlib.compress(b64)
    return _minimal_png(_png_chunk(b"zTXt", zpayload))


def _png_itxt_ccv3(card: dict) -> bytes:
    b64 = base64.b64encode(json.dumps(card).encode("utf-8"))
    payload = b"ccv3\x00\x00\x00\x00\x00" + b64
    return _minimal_png(_png_chunk(b"iTXt", payload))


@pytest.fixture
def isolated_import(tmp_path, monkeypatch):
    worlds = tmp_path / "worlds"
    worlds.mkdir()
    _patch_worlds_dir(monkeypatch, worlds)
    return worlds


def test_import_v1_json_leaves_et_gaps(isolated_import):
    card = {
        "name": "V1bot",
        "description": "d",
        "personality": "p",
        "scenario": "s",
        "first_mes": "Hi",
        "mes_example": "",
    }
    out = import_sillytavern_card_bytes(json.dumps(card).encode("utf-8"), "standalone")
    assert out["char_id"] == "v1bot"
    char = out["character"]
    assert char["speech_style"] == ""
    assert char["goals"] == []
    assert out["review_required"] is False
    assert "Left ElephantTavern" not in " ".join(out["warnings"])
    lib = isolated_import.parent / "library" / "characters" / "v1bot.json"
    assert lib.is_file()


def test_failed_character_row_removes_lorebook_this_call_created(isolated_import, monkeypatch):
    def boom(*_args, **_kwargs):
        raise RuntimeError("disk")

    monkeypatch.setattr("engine.studio.studio_character_import.import_character_to_db", boom)
    card = _card_payload(
        "Lorist",
        character_book={
            "entries": [
                {
                    "id": "fixed-id-1",
                    "keys": ["Crimson Blade"],
                    "content": "A jagged sword.",
                    "enabled": True,
                }
            ],
        },
    )
    with pytest.raises(RuntimeError, match="disk"):
        import_sillytavern_card_bytes(json.dumps(card).encode("utf-8"), "standalone")
    lore = isolated_import / "standalone" / "lorebooks"
    assert not lore.exists() or list(lore.glob("*.json")) == []
    lib = isolated_import.parent / "library" / "characters"
    assert not lib.exists() or list(lib.glob("*.json")) == []


def test_import_v2_json_lorebook_and_alternates(isolated_import):
    card = _card_payload(
        "Lorist",
        character_book={
            "entries": [
                {
                    "id": "fixed-id-1",
                    "keys": ["Crimson Blade"],
                    "content": "A jagged sword.",
                    "constant": True,
                    "insertionOrder": 250,
                    "group": "weapons",
                    "comment": "Crimson Blade",
                    "enabled": True,
                }
            ],
        },
        alternate_greetings=["At dawn.", "After the duel."],
    )
    out = import_sillytavern_card_bytes(json.dumps(card).encode("utf-8"), "standalone")
    assert out["character"].get("has_lorebook") is True
    assert out["lore_count"] == 1
    assert len(out["character"]["starting_scenarios"]) == 2
    lb = isolated_import / "standalone" / "lorebooks" / f"{out['char_id']}.json"
    assert lb.is_file()
    book = json.loads(lb.read_text(encoding="utf-8"))
    assert book["entries"][0]["id"] == "fixed-id-1"


def test_import_v3_json(isolated_import):
    card = {
        "spec": "chara_card_v3",
        "spec_version": "3.0",
        "data": {"name": "V3bot", "description": "wizard", "first_mes": "Hi"},
    }
    out = import_sillytavern_card_bytes(json.dumps(card).encode("utf-8"), "standalone")
    assert out["char_id"] == "v3bot"
    assert "chara_card_v3" in out["source"]


@pytest.mark.parametrize(
    "builder",
    [_png_text_chara, _png_ztxt_chara, _png_itxt_ccv3],
    ids=["text", "ztxt", "itxt"],
)
def test_import_png_chunk_variants(isolated_import, builder):
    png = builder(_card_payload("Pngbot"))
    out = import_sillytavern_card_bytes(png, "standalone")
    assert out["char_id"] == "pngbot"
    assert out["character"].get("portrait")


def test_duplicate_id_allocates_suffix(isolated_import):
    raw = json.dumps(_card_payload("Twin")).encode("utf-8")
    first = import_sillytavern_card_bytes(raw, "standalone")
    second = import_sillytavern_card_bytes(raw, "standalone")
    assert first["char_id"] == "twin"
    assert second["char_id"] == "twin_2"
    assert second["collision_policy"] == "duplicate"
    lib = isolated_import.parent / "library" / "characters"
    assert (lib / "twin.json").is_file()
    assert (lib / "twin_2.json").is_file()


def test_replace_overwrite_keeps_id(isolated_import):
    raw = json.dumps(_card_payload("Keepid", first_mes="One")).encode("utf-8")
    first = import_sillytavern_card_bytes(raw, "standalone")
    raw2 = json.dumps(_card_payload("Keepid", first_mes="Two")).encode("utf-8")
    second = import_sillytavern_card_bytes(raw2, "standalone", overwrite=True)
    assert first["char_id"] == second["char_id"] == "keepid"
    assert second["collision_policy"] == "replace"
    saved = json.loads(
        (isolated_import.parent / "library" / "characters" / "keepid.json").read_text(encoding="utf-8")
    )
    assert saved["first_message"] == "Two"


def test_sandbox_copies_imported_lorebook(isolated_import):
    from engine import dm_sandbox

    card = _card_payload(
        "Loreful",
        character_book={
            "entries": [{"keys": ["Moon"], "content": "A private moon.", "enabled": True}],
        },
    )
    imported = import_sillytavern_card_bytes(json.dumps(card).encode("utf-8"), "standalone")
    out = dm_sandbox.provision_dm_sandbox("standalone", imported["char_id"])
    dest = isolated_import / out["world_id"] / "lorebooks" / f"{imported['char_id']}.json"
    assert dest.is_file()
    book = json.loads(dest.read_text(encoding="utf-8"))
    assert "private moon" in book["entries"][0]["content"].lower()


def test_card_upload_cap_rejects_before_parse(monkeypatch):
    import asyncio

    from fastapi import HTTPException

    import api.routers.import_cards as cards

    monkeypatch.setattr(cards, "MAX_UPLOAD_BYTES", 8)

    class Fake:
        def __init__(self, data, size=None):
            self._data = data
            self.size = size
            self.filename = "card.json"
            self.reads = []

        async def read(self, n=-1):
            self.reads.append(n)
            if n is None or int(n) < 0:
                return self._data
            return self._data[: int(n)]

    known = Fake(b"x" * 40, size=40)
    with pytest.raises(HTTPException) as ei:
        asyncio.run(cards._read_capped_upload(known))
    assert ei.value.status_code == 413
    assert known.reads == []

    unknown = Fake(b"x" * 40, size=None)
    with pytest.raises(HTTPException) as ei:
        asyncio.run(cards._read_capped_upload(unknown))
    assert ei.value.status_code == 413
    assert unknown.reads == [9]

    small = Fake(b'{"a":1}', size=None)
    assert asyncio.run(cards._read_capped_upload(small)) == b'{"a":1}'


def test_non_destructive_empty_merge_helper():
    from engine.card_ingestor import empty_et_fields

    missing = empty_et_fields({"speech_style": "", "appearance": "coat", "personality": "", "goals": []})
    assert "speech_style" not in missing
    assert "appearance" not in missing
    assert "goals" not in missing
    assert "personality" in missing


def test_bracket_description_fills_sheet_fields():
    description = """
[Mira Ashford's Personality= "pragmatic", "dry", "guarded"]
[Mira Ashford's body= "ash-stained coat", "gray-green eyes", "Guild-gray scarf"]
[Mira Ashford's speech= "short", "dry"]
<START>
{{user}}: Describe your body.
{{char}}: Ash-stained coat, gray-green eyes, a Guild-gray scarf.
[Genre: fantasy; Tags: adventure, Magic; Scenario: You were jumped on the rim road and I pulled you behind the crates]
""".strip()
    warnings = []
    char = map_card_to_engine_character(
        parse_card_source({
            "name": "Mira Ashford",
            "description": description,
            "personality": "",
            "scenario": "",
            "first_mes": "You're blocking the gate line.",
            "mes_example": "",
            "tags": ["scout"],
        }),
        warnings,
    )
    assert "pragmatic" in char["personality"].lower()
    assert "dry" in char["personality"].lower()
    assert "ash-stained coat" in char["appearance"].lower()
    assert "gray-green eyes" in char["appearance"].lower()
    assert "guild-gray scarf" in char["appearance"].lower()
    assert "[mira ashford's personality" not in char["appearance"].lower()
    assert "[mira ashford's personality" not in char["background"].lower()
    assert char["scenario"] == ""
    assert "rim road" in char["background"].lower()
    assert "{{char}}" in char["example_dialogue"]
    assert "Ash-stained coat" in char["example_dialogue"]
    assert "Genre:" not in char["example_dialogue"]
    assert char["speech_style"].lower().startswith("short")
    assert "fantasy" in [t.casefold() for t in char["tags"]]
    assert "adventure" in [t.casefold() for t in char["tags"]]
    assert "magic" in [t.casefold() for t in char["tags"]]
    assert "scout" in [t.casefold() for t in char["tags"]]
    assert char["first_message"]
    assert not warnings


def test_dedicated_card_fields_win_over_description_sheet():
    warnings = []
    char = map_card_to_engine_character(
        parse_card_source({
            "name": "Mira Ashford",
            "description": '[Mira Ashford\'s Personality= "pragmatic"]\n<START>\n{{char}}: From the sheet.',
            "personality": "Already written.",
            "scenario": "Already a scene.",
            "mes_example": "{{char}}: Keep this.",
        }),
        warnings,
    )
    assert char["personality"] == "Already written."
    assert char["scenario"] == "Already a scene."
    assert char["example_dialogue"] == "{{char}}: Keep this."


def test_wpp_description_fills_sheet_fields():
    warnings = []
    char = map_card_to_engine_character(
        parse_card_source({
            "name": "Nyx",
            "description": 'character("Nyx")\npersonality("dry" + "sharp")\nbody("silver hair" + "black coat")',
            "personality": "",
            "scenario": "",
            "mes_example": "",
        }),
        warnings,
    )
    assert "dry" in char["personality"].lower()
    assert "sharp" in char["personality"].lower()
    assert "silver hair" in char["appearance"].lower()
    assert "character(" not in char["background"].lower()
