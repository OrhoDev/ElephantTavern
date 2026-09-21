"""Character card PNG/JSON parsing and Studio persist."""

import base64
import binascii
import json
import struct
import unittest
import zlib

from engine.card_parser import CardParseError, extract_png_text_chunks, parse_card_source, read_character_card_png
from engine import character_storage as cs
from engine.card_ingestor import _ensure_world_scaffold
from engine.studio.studio_character_import import import_sillytavern_card_bytes
from tests.test_character_import import _patch_worlds_dir


def _png_chunk(tag: bytes, data: bytes) -> bytes:
    crc = binascii.crc32(tag + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)


def _minimal_png_with_ztxt_chara() -> bytes:
    inner = {
        "spec": "chara_card_v2",
        "spec_version": "2.0",
        "data": {
            "name": "ZtxtBot",
            "description": "A test bot",
            "personality": "calm",
            "scenario": "Lab",
            "first_mes": "Hello.",
            "mes_example": "",
        },
    }
    b64 = base64.b64encode(json.dumps(inner).encode("utf-8")).decode("ascii")
    zpayload = b"chara\x00\x00" + zlib.compress(b64.encode("ascii"))
    ihdr = struct.pack(">IIBBBBB", 1, 1, 8, 6, 0, 0, 0)
    raw_scanline = b"\x00" + b"\x00\x00\x00\x00"
    comp = zlib.compress(raw_scanline)
    sig = b"\x89PNG\r\n\x1a\n"
    return (
        sig
        + _png_chunk(b"IHDR", ihdr)
        + _png_chunk(b"zTXt", zpayload)
        + _png_chunk(b"IDAT", comp)
        + _png_chunk(b"IEND", b"")
    )


class TestCardParserPng(unittest.TestCase):
    def test_extract_ztxt_chara(self):
        png = _minimal_png_with_ztxt_chara()
        chunks = extract_png_text_chunks(png)
        self.assertIn("chara", chunks)
        self.assertTrue(chunks["chara"].startswith("eyJ"))  # base64 json

    def test_read_character_card_ztxt(self):
        png = _minimal_png_with_ztxt_chara()
        obj = read_character_card_png(png)
        self.assertEqual(obj.get("spec"), "chara_card_v2")
        self.assertEqual(obj["data"]["name"], "ZtxtBot")

    def test_parse_card_source_v1_dict(self):
        raw = {
            "name": "V1",
            "description": "d",
            "personality": "p",
            "scenario": "s",
            "first_mes": "",
            "mes_example": "",
        }
        norm = parse_card_source(raw)
        self.assertEqual(norm["name"], "V1")
        self.assertEqual(norm["_raw_card"], raw)

    def test_empty_bytes_rejected(self):
        with self.assertRaises(CardParseError):
            parse_card_source(b"")


def test_studio_persist_v1_json_writes_library_and_world_link(tmp_path, monkeypatch):
    worlds = tmp_path / "worlds"
    worlds.mkdir()
    _patch_worlds_dir(monkeypatch, worlds)
    world = "zz_unittest_card_ingest"
    _ensure_world_scaffold(world)
    card = {
        "name": "Unit",
        "description": "d",
        "personality": "p",
        "scenario": "s",
        "first_mes": "Hi",
        "mes_example": "",
    }
    out = import_sillytavern_card_bytes(json.dumps(card).encode("utf-8"), world)
    assert out["char_id"] == "unit"
    lib = cs.load_library_character("unit")
    assert lib is not None
    assert lib["name"] == "Unit"
    entry = cs.load_world_entry(world, "unit")
    assert entry is not None


def test_studio_persist_v2_card_book_preserves_st_fields(tmp_path, monkeypatch):
    worlds = tmp_path / "worlds"
    worlds.mkdir()
    _patch_worlds_dir(monkeypatch, worlds)
    world = "zz_unittest_card_ingest"
    _ensure_world_scaffold(world)
    card = {
        "spec": "chara_card_v2",
        "spec_version": "2.0",
        "data": {
            "name": "Lorist",
            "description": "d",
            "personality": "p",
            "scenario": "s",
            "first_mes": "Hi",
            "mes_example": "",
            "character_book": {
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
        },
    }
    out = import_sillytavern_card_bytes(json.dumps(card).encode("utf-8"), world)
    assert out["character"].get("has_lorebook")
    lb_path = worlds / world / "lorebooks" / f"{out['char_id']}.json"
    assert lb_path.is_file()
    book = json.loads(lb_path.read_text(encoding="utf-8"))
    entries = book["entries"]
    assert len(entries) == 1
    e = entries[0]
    assert e["id"] == "fixed-id-1"
    assert e["constant"] is True
    assert e["insertion_order"] == 250
    assert e["group"] == "weapons"
    assert e["comment"] == "Crimson Blade"


if __name__ == "__main__":
    unittest.main()
