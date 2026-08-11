"""Character card PNG/JSON parsing and ingest (no pytest required: python -m unittest tests.test_card_ingest)."""

import base64
import binascii
import json
import shutil
import struct
import unittest
import zlib
from pathlib import Path

from engine.card_ingestor import ingest_card
from engine.card_parser import CardParseError, extract_png_text_chunks, parse_card_source, read_character_card_png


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


class TestCardIngestor(unittest.TestCase):
    def setUp(self):
        self.world = "zz_unittest_card_ingest"
        self.wdir = Path(__file__).resolve().parent.parent / "worlds" / self.world
        if self.wdir.exists():
            shutil.rmtree(self.wdir)

    def tearDown(self):
        if self.wdir.exists():
            shutil.rmtree(self.wdir)

    def test_ingest_v1_dict_writes_files(self):
        card = {
            "name": "Unit",
            "description": "d",
            "personality": "p",
            "scenario": "s",
            "first_mes": "Hi",
            "mes_example": "",
        }
        out = ingest_card(card, self.world)
        self.assertEqual(out["char_id"], "unit")
        # Per-file character storage (worlds/<id>/characters/<cid>.json).
        char_path = self.wdir / "characters" / "unit.json"
        self.assertTrue(char_path.is_file())
        data = json.loads(char_path.read_text(encoding="utf-8"))
        self.assertEqual(data["name"], "Unit")
        self.assertTrue(data.get("is_override"))

    def test_ingest_v2_card_book_preserves_st_fields(self):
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
        out = ingest_card(card, self.world)
        self.assertTrue(out["character"].get("has_lorebook"))
        lb_path = self.wdir / "lorebooks" / f"{out['char_id']}.json"
        self.assertTrue(lb_path.is_file())
        book = json.loads(lb_path.read_text(encoding="utf-8"))
        entries = book["entries"]
        self.assertEqual(len(entries), 1)
        e = entries[0]
        self.assertEqual(e["id"], "fixed-id-1")
        self.assertTrue(e["constant"])
        self.assertEqual(e["insertion_order"], 250)
        self.assertEqual(e["group"], "weapons")
        self.assertEqual(e["comment"], "Crimson Blade")


if __name__ == "__main__":
    unittest.main()
