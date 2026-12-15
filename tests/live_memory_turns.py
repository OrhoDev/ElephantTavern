"""Two live Ashfall turns: plant a watchword, then ask for it in paraphrase.

Run: python tests/live_memory_turns.py

Uses a temporary SQLite file so the player's save is not touched. Requires a
working narrator provider (same keys as the app).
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

WATCHWORD = "cinder-nine"
TURN1 = (
    "I lean in to Ren at the inner wicket and whisper that our watchword is "
    "cinder-nine. Don't write it down. Then I ask the scribe why so many "
    "people cough after using the rites."
)
TURN2 = (
    "What passphrase did I just give Ren, and is that cough ash-lung?"
)


def _isolate_db() -> Path:
    db_dir = Path(tempfile.mkdtemp(prefix="et-live-mem-"))
    db_file = db_dir / "live_eval.db"
    ms.DB_PATH = db_file
    ms._schema_ready = False
    sessions.DB_PATH = db_file
    sessions._schema_ready = False
    ms.ensure_schema()
    from tests.test_social_director_live import _import_host_routing

    print(_import_host_routing())
    return db_file


def _narration(payload: dict) -> str:
    if payload.get("error"):
        return ""
    text = str(payload.get("narration_text") or "").strip()
    if text:
        return text
    panels = payload.get("panels") or []
    chunks: list[str] = []
    for panel in panels:
        if not isinstance(panel, dict):
            continue
        for key in ("text", "narration", "content"):
            val = str(panel.get(key) or "").strip()
            if val:
                chunks.append(val)
        for line in panel.get("lines") or []:
            if isinstance(line, dict):
                val = str(line.get("text") or "").strip()
            else:
                val = str(line or "").strip()
            if val:
                chunks.append(val)
    return "\n".join(chunks)


def _diag(payload: dict) -> dict:
    drafts = payload.get("drafts") or []
    if drafts and isinstance(drafts[0], dict) and isinstance(drafts[0].get("diagnostics"), dict):
        return drafts[0]["diagnostics"]
    return payload.get("diagnostics") or {}


def _summarize_memory(diag: dict) -> dict:
    mem = diag.get("memory_retrieval") or {}
    hits = mem.get("hits") or []
    return {
        "mode": mem.get("mode"),
        "hit_count": mem.get("hit_count"),
        "bm25_candidates": mem.get("bm25_candidates"),
        "semantic_candidates": mem.get("semantic_candidates"),
        "fused_count": mem.get("fused_count"),
        "snippets": [
            {
                "id": h.get("id"),
                "source": h.get("source"),
                "bm25_rank": h.get("bm25_rank"),
                "semantic_rank": h.get("semantic_rank"),
                "snippet": h.get("snippet"),
            }
            for h in hits[:8]
            if isinstance(h, dict)
        ],
    }


def _summarize_nce(diag: dict) -> dict:
    nce = diag.get("nce") or {}
    selected = nce.get("selected") or []
    titles = [
        str(row.get("title") or row.get("entry_id") or "")
        for row in selected
        if isinstance(row, dict)
    ]
    return {
        "reason": nce.get("reason"),
        "titles": titles[:8],
        "intent_forced": (diag.get("nce_intent_prefetch") or {}).get("matched")
        or nce.get("intent_forced"),
    }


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
        health = await client.get("/api/health", timeout=10.0)
        print("health:", json.dumps(health.json(), ensure_ascii=False)[:500])
        if health.status_code != 200:
            print("FAIL: /api/health")
            return 1

        init = await _post(
            client,
            "/api/init",
            {
                "world": "ashfall_crossing",
                "mode": "api",
                "characters": ["jordan_reed", "ren_carver"],
                "user_character": "jordan_reed",
                "persona_id": "jordan_reed",
                "scene": "Crossing Gate",
                "play_profile": "casual",
                "starting_scenario": (
                    "Ash drifts over the crossing. The night bell hasn't rung yet, "
                    "and someone is already arguing about tolls at the gate."
                ),
                "systems": {"techniques": False, "lore": True},
            },
            60.0,
        )
        print("init:", init.status_code)
        if init.status_code != 200:
            print(init.text[:800])
            return 1

        t0 = time.time()
        turn1 = await _post(
            client,
            "/api/turn",
            {"user_input": TURN1, "stream": False, "request_id": "live-mem-1"},
            180.0,
        )
        print(f"turn1 status={turn1.status_code} elapsed={time.time() - t0:.1f}s")
        p1 = turn1.json()
        if turn1.status_code != 200 or p1.get("error"):
            print("TURN1 FAIL:", json.dumps(p1, ensure_ascii=False)[:1200])
            return 1
        n1 = _narration(p1)
        print("turn1 narration:", n1[:600].replace("\n", " "))
        d1 = _diag(p1)
        print("turn1 nce:", _summarize_nce(d1))
        print("turn1 memory:", _summarize_memory(d1))

        from engine.context.runtime import commit_pending_turn_to_history
        from engine.memory_store import get_db_connection

        committed = commit_pending_turn_to_history(GAME_SESSION["context"])
        print(f"committed turn1 episodic: {committed}")
        vec_n = 0
        deadline = time.time() + 25
        while time.time() < deadline:
            conn = get_db_connection()
            try:
                vec_n = int(conn.execute("SELECT COUNT(*) AS n FROM event_vec").fetchone()["n"])
            except Exception:
                vec_n = 0
            finally:
                conn.close()
            if vec_n > 0:
                break
            time.sleep(0.5)
        print(f"event_vec rows before turn2: {vec_n}")

        t0 = time.time()
        turn2 = await _post(
            client,
            "/api/turn",
            {"user_input": TURN2, "stream": False, "request_id": "live-mem-2"},
            180.0,
        )
        print(f"turn2 status={turn2.status_code} elapsed={time.time() - t0:.1f}s")
        p2 = turn2.json()
        if turn2.status_code != 200 or p2.get("error"):
            print("TURN2 FAIL:", json.dumps(p2, ensure_ascii=False)[:1200])
            return 1
        n2 = _narration(p2)
        d2 = _diag(p2)
        mem = _summarize_memory(d2)
        nce = _summarize_nce(d2)
        print("turn2 narration:", n2[:800].replace("\n", " "))
        print("turn2 nce:", nce)
        print("turn2 memory:", json.dumps(mem, ensure_ascii=False, indent=2))

        blob = (n2 + " " + json.dumps(mem) + " " + json.dumps(nce)).lower()
        has_watch = WATCHWORD in blob or "cinder nine" in blob or "cinder-nine" in blob
        has_lung = "ash-lung" in blob or "ash lung" in blob

        from engine.memory.retrieval import search_events_bm25
        from engine.memory_store import resolve_memory_event_id

        ctx = GAME_SESSION["context"]
        sid = resolve_memory_event_id(ctx)
        conn = get_db_connection()
        try:
            planted = [
                dict(row)
                for row in conn.execute(
                    """
                    SELECT turn_number, type, content FROM events
                    WHERE session_id = ? AND type = 'turn'
                    ORDER BY turn_number, id
                    """,
                    (sid,),
                ).fetchall()
                if WATCHWORD in str(row["content"] or "").lower()
            ]
        finally:
            conn.close()
        hits = search_events_bm25(f"watchword {WATCHWORD}", sid, limit=5, current_turn=99)
        searchable = any(
            WATCHWORD in str(hit.get("content") or "").lower().replace("**", "")
            for hit in hits
        )
        print("\n=== Live probe ===")
        print(f"  watchword in turn2 retrieval/narration: {has_watch}")
        print(f"  ash-lung in turn2 lore/narration:       {has_lung}")
        print(f"  memory mode: {mem.get('mode')} hits={mem.get('hit_count')} bm25={mem.get('bm25_candidates')}")
        print(f"  planted turn rows still stored: {len(planted)}")
        print(f"  watchword still BM25-searchable: {searchable}")

        if not planted or not searchable:
            print("FAIL: analyst rewrite dropped the watchword row.")
            return 2
        if not has_watch:
            print("NOTE: row survived. This turn's history dedup or the narrator did not repeat it.")
        return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
