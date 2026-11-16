"""Clean-save probe: Scott's own relationship lines, then a pronoun follow-up.

Run: python tests/live_fact_save.py

Uses a temporary SQLite file so the open Toronto save is not touched.
Requires the same narrator provider as the app.
"""

from __future__ import annotations

import asyncio
import json
import tempfile
import time
from pathlib import Path

import engine.memory_store as ms
import engine.session_store as sessions
import httpx

from engine.keys import load_keys

TURN1 = "Kim, what's the deal with Scott?"
TURN2 = "He's got an ex?"


def _isolate_db() -> Path:
    db_dir = Path(tempfile.mkdtemp(prefix="et-clean-facts-"))
    db_file = db_dir / "clean_save.db"
    ms.DB_PATH = db_file
    ms._schema_ready = False
    sessions.DB_PATH = db_file
    sessions._schema_ready = False
    ms.ensure_schema()
    return db_file


def _narration(payload: dict) -> str:
    text = str(payload.get("narration_text") or "").strip()
    if text:
        return text
    chunks: list[str] = []
    for panel in payload.get("panels") or []:
        if isinstance(panel, dict):
            val = str(panel.get("text") or panel.get("content") or "").strip()
            if val:
                chunks.append(val)
    return "\n".join(chunks)


def _diag(payload: dict) -> dict:
    drafts = payload.get("drafts") or []
    if drafts and isinstance(drafts[0], dict) and isinstance(drafts[0].get("diagnostics"), dict):
        return drafts[0]["diagnostics"]
    return payload.get("diagnostics") or {}


def _facts(diag: dict) -> list[dict]:
    mem = diag.get("memory_retrieval") or {}
    return [row for row in (mem.get("facts") or []) if isinstance(row, dict)]


def _own_records_first(facts: list[dict], owner: str = "Scott Pilgrim") -> bool:
    seen_other = False
    for row in facts:
        text = str(row.get("snippet") or "")
        if text.startswith(owner + " \u2192") or text.startswith(owner + " \u2014"):
            if seen_other:
                return False
        elif text.strip():
            seen_other = True
    return any(
        str(row.get("snippet") or "").startswith(owner + " \u2192")
        or str(row.get("snippet") or "").startswith(owner + " \u2014")
        for row in facts
    )


def _print_turn(label: str, payload: dict) -> dict:
    diag = _diag(payload)
    mem = diag.get("memory_retrieval") or {}
    facts = _facts(diag)
    print(f"\n=== {label} ===")
    print("narration:", _narration(payload)[:700].replace("\n", " | "))
    print(
        "memory:",
        f"hits={mem.get('hit_count')} facts={mem.get('fact_count')} "
        f"bm25={mem.get('bm25_candidates')} sem={mem.get('semantic_candidates')} "
        f"fused={mem.get('fused_count')}",
    )
    print("query:", mem.get("query_preview"))
    print("subjects:", mem.get("fact_subjects"))
    for row in facts:
        print(f"  {row.get('kind')}: {row.get('snippet')}")
    return mem


async def _post(client: httpx.AsyncClient, path: str, body: dict, timeout: float) -> httpx.Response:
    return await client.post(path, json=body, timeout=timeout)


async def main() -> int:
    load_keys()
    db_file = _isolate_db()
    print(f"temp db: {db_file}")

    from api._app_main import GAME_SESSION, app

    GAME_SESSION.clear()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        init = await _post(
            client,
            "/api/init",
            {
                "world": "scott_pilgrim",
                "mode": "api",
                "characters": ["jack_doyle", "kim_pine"],
                "user_character": "jack_doyle",
                "persona_id": "jack_doyle",
                "scene": "Queen Street",
                "play_profile": "casual",
                "starting_scenario": (
                    "Jack's day off. Kim is in the passenger seat of his truck, "
                    "heading toward a show. Scott is not in the truck."
                ),
                "systems": {"techniques": False, "lore": True},
            },
            90.0,
        )
        print("init:", init.status_code)
        if init.status_code != 200:
            print(init.text[:800])
            return 1

        t0 = time.time()
        turn1 = await _post(
            client,
            "/api/turn",
            {"user_input": TURN1, "stream": False, "request_id": "clean-facts-1"},
            180.0,
        )
        print(f"turn1 status={turn1.status_code} elapsed={time.time() - t0:.1f}s")
        if turn1.status_code != 200:
            print(turn1.text[:800])
            return 1
        p1 = turn1.json()
        mem1 = _print_turn("turn 1 (Scott named)", p1)
        facts1 = _facts(_diag(p1))
        blob1 = " ".join(str(row.get("snippet") or "") for row in facts1)
        own_first = _own_records_first(facts1)
        has_knives = "Knives Chau" in blob1 and "Scott Pilgrim \u2192 Knives" in blob1
        has_ramona = "Scott Pilgrim \u2192 Ramona" in blob1 and "Girlfriend" in blob1
        has_seven = "seven evil exes" in blob1

        t0 = time.time()
        turn2 = await _post(
            client,
            "/api/turn",
            {"user_input": TURN2, "stream": False, "request_id": "clean-facts-2"},
            180.0,
        )
        print(f"\nturn2 status={turn2.status_code} elapsed={time.time() - t0:.1f}s")
        if turn2.status_code != 200:
            print(turn2.text[:800])
            return 1
        p2 = turn2.json()
        _print_turn("turn 2 (pronoun)", p2)
        facts2 = _facts(_diag(p2))
        narr2 = _narration(p2).lower()

        print("\n=== Clean save ===")
        print(f"  turn1 Scott's own lines come first: {own_first}")
        print(f"  turn1 includes Knives as his ex:    {has_knives}")
        print(f"  turn1 includes Ramona as girlfriend: {has_ramona}")
        print(f"  turn1 keeps the seven on that line: {has_seven}")
        print(f"  turn1 subjects: {mem1.get('fact_subjects')}")
        print(f"  turn2 subjects: {(_diag(p2).get('memory_retrieval') or {}).get('fact_subjects')}")
        print(f"  turn2 own-lines first: {_own_records_first(facts2)}")
        turn2_subjects = (_diag(p2).get("memory_retrieval") or {}).get("fact_subjects") or []
        turn2_scott = turn2_subjects == ["Scott Pilgrim"] and _own_records_first(facts2)
        print(f"  turn2 stayed on Scott: {turn2_scott}")
        print(f"  turn2 narration says Knives: {'knives' in narr2}")
        print(f"  turn2 narration says Envy: {'envy' in narr2}")
        print(f"  turn2 narration says Ramona: {'ramona' in narr2}")

        if not (own_first and has_knives and has_ramona and has_seven and turn2_scott):
            print("FAIL: fact order on the clean save")
            return 2
        print("PASS: fact order on the clean save")
        return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
