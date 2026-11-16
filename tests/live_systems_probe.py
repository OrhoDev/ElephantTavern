"""Live DeepSeek systems probe on a clean Scott/Kim save.

Covers named-person facts, pronoun follow-up, continuation packet memory,
dialogue panels (no leaked wire tags), occupancy, and a short episodic callback.

Run: python tests/live_systems_probe.py

Uses a temporary SQLite file — does not touch the open Toronto save.
"""

from __future__ import annotations

import asyncio
import json
import re
import tempfile
import time
from pathlib import Path

import engine.memory_store as ms
import engine.session_store as sessions
import httpx

from engine.keys import load_keys

TURN_SCOTT = "Kim, what's the deal with Scott?"
TURN_EX = "He's got an ex?"
TURN_CONTINUE = "__continue_scene__"
TURN_PLANT = (
    'I tell Kim, quiet so the heater covers it: "If we get separated, '
    'the meet code is plum-wire. Don\'t write it down."'
)
TURN_RECALL = "What meet code did I just give you?"


def _isolate_db() -> Path:
    db_dir = Path(tempfile.mkdtemp(prefix="et-live-systems-"))
    db_file = db_dir / "probe.db"
    ms.DB_PATH = db_file
    ms._schema_ready = False
    sessions.DB_PATH = db_file
    sessions._schema_ready = False
    ms.ensure_schema()
    return db_file


def _diag(payload: dict) -> dict:
    drafts = payload.get("drafts") or []
    if drafts and isinstance(drafts[0], dict) and isinstance(drafts[0].get("diagnostics"), dict):
        return drafts[0]["diagnostics"]
    return payload.get("diagnostics") or {}


def _narration(payload: dict) -> str:
    text = str(payload.get("narration_text") or "").strip()
    if text:
        return text
    chunks = []
    for panel in payload.get("panels") or []:
        if isinstance(panel, dict):
            val = str(panel.get("text") or "").strip()
            if val:
                chunks.append(val)
    return "\n".join(chunks)


def _facts(diag: dict) -> list[dict]:
    mem = diag.get("memory_retrieval") or {}
    return [row for row in (mem.get("facts") or []) if isinstance(row, dict)]


def _panel_summary(payload: dict) -> dict:
    panels = [p for p in (payload.get("panels") or []) if isinstance(p, dict)]
    kinds = [str(p.get("type") or "") for p in panels]
    dialogue = [p for p in panels if p.get("type") == "dialogue"]
    # Display panels must not show wire tags. narration_text may still keep them.
    blob = " ".join(str(p.get("text") or "") for p in panels)
    return {
        "panel_count": len(panels),
        "kinds": kinds,
        "dialogue_count": len(dialogue),
        "dialogue_speakers": [str(p.get("speaker") or "") for p in dialogue],
        "leaked_open_tag": bool(re.search(r"<[A-Za-z][^>]{0,40}>", blob)),
        "leaked_bare_close": "</>" in blob or "&</>" in blob,
        "has_kim_dialogue": any(
            "kim" in str(p.get("speaker") or "").lower() for p in dialogue
        ),
    }


def _print_turn(label: str, payload: dict) -> dict:
    diag = _diag(payload)
    mem = diag.get("memory_retrieval") or {}
    facts = _facts(diag)
    panels = _panel_summary(payload)
    occ = (diag.get("occupancy") or {}) if isinstance(diag.get("occupancy"), dict) else {}
    nce = diag.get("nce") or {}
    print(f"\n=== {label} ===")
    print("narration:", _narration(payload)[:500].replace("\n", " | "))
    print(
        "memory:",
        f"hits={mem.get('hit_count')} facts={mem.get('fact_count')} "
        f"bm25={mem.get('bm25_candidates')} sem={mem.get('semantic_candidates')} "
        f"fused={mem.get('fused_count')}",
    )
    print("query:", mem.get("query_preview"))
    print("subjects:", mem.get("fact_subjects"))
    for row in facts[:12]:
        print(f"  {row.get('kind')}: {row.get('snippet')}")
    print(
        "panels:",
        f"n={panels['panel_count']} dialogue={panels['dialogue_count']} "
        f"speakers={panels['dialogue_speakers']} "
        f"leak_tag={panels['leaked_open_tag']} leak_close={panels['leaked_bare_close']}",
    )
    present = occ.get("present") or occ.get("here") or []
    print("occupancy:", occ.get("scene") or occ.get("location"), "present=", present)
    selected = nce.get("selected") or []
    titles = [
        str(row.get("title") or row.get("entry_id") or "")
        for row in selected
        if isinstance(row, dict)
    ][:6]
    print("nce:", nce.get("reason"), titles)
    return {
        "mem": mem,
        "facts": facts,
        "panels": panels,
        "diag": diag,
        "narration": _narration(payload),
    }


async def _post(client: httpx.AsyncClient, path: str, body: dict, timeout: float) -> httpx.Response:
    return await client.post(path, json=body, timeout=timeout)


async def main() -> int:
    load_keys()
    from engine.model_config import FallbackChain, ModelAssignment, save_task_config

    db_file = _isolate_db()
    print(f"temp db: {db_file}")
    # model_config lives in the same SQLite file — pin after isolate.
    deepseek = FallbackChain(
        [ModelAssignment("deepseek", "deepseek-flash", max_tokens=0, temperature=0.75)]
    )
    save_task_config("narrator", deepseek)
    save_task_config("analyst", deepseek)
    print("narrator pinned: deepseek/deepseek-flash")

    from api._app_main import GAME_SESSION, app

    GAME_SESSION.clear()
    transport = httpx.ASGITransport(app=app)
    checks: dict[str, bool] = {}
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
                "scene": "Driveway",
                "play_profile": "casual",
                "starting_scenario": (
                    "Jack is driving. Kim Pine is in the passenger seat. "
                    "Scott is not in the truck."
                ),
                "systems": {"techniques": False, "lore": True, "memory": True},
            },
            90.0,
        )
        print("init:", init.status_code)
        if init.status_code != 200:
            print(init.text[:800])
            return 1

        async def turn(label: str, user_input: str, request_id: str) -> dict:
            t0 = time.time()
            res = await _post(
                client,
                "/api/turn",
                {"user_input": user_input, "stream": False, "request_id": request_id},
                180.0,
            )
            print(f"\n{label} status={res.status_code} elapsed={time.time() - t0:.1f}s")
            if res.status_code != 200:
                print(res.text[:800])
                raise SystemExit(1)
            payload = res.json()
            if payload.get("error"):
                print("ERROR:", json.dumps(payload, ensure_ascii=False)[:800])
                raise SystemExit(1)
            return _print_turn(label, payload)

        r1 = await turn("turn1 Scott named", TURN_SCOTT, "sys-1")
        facts_blob = " ".join(str(row.get("snippet") or "") for row in r1["facts"])
        subjects1 = r1["mem"].get("fact_subjects") or []
        checks["t1_scott_subject"] = subjects1 == ["Scott Pilgrim"] or (
            isinstance(subjects1, list) and "Scott Pilgrim" in subjects1 and len(subjects1) <= 2
        )
        checks["t1_knives"] = "Knives Chau" in facts_blob and "Scott Pilgrim" in facts_blob
        checks["t1_ramona"] = "Ramona" in facts_blob
        checks["t1_seven"] = "seven evil exes" in facts_blob.lower()
        checks["t1_panels_clean"] = (
            r1["panels"]["dialogue_count"] > 0
            and not r1["panels"]["leaked_open_tag"]
            and not r1["panels"]["leaked_bare_close"]
        )

        r2 = await turn("turn2 pronoun ex", TURN_EX, "sys-2")
        subjects2 = r2["mem"].get("fact_subjects") or []
        checks["t2_scott_subject"] = "Scott Pilgrim" in (
            subjects2 if isinstance(subjects2, list) else []
        )
        checks["t2_facts"] = int(r2["mem"].get("fact_count") or 0) > 0
        checks["t2_panels_clean"] = (
            r2["panels"]["dialogue_count"] > 0
            and not r2["panels"]["leaked_open_tag"]
            and not r2["panels"]["leaked_bare_close"]
        )

        r3 = await turn("turn3 continue", TURN_CONTINUE, "sys-3")
        subjects3 = r3["mem"].get("fact_subjects") or []
        checks["t3_continue_keeps_scott"] = "Scott Pilgrim" in (
            subjects3 if isinstance(subjects3, list) else []
        ) or int(r3["mem"].get("fact_count") or 0) > 0
        checks["t3_panels_clean"] = not r3["panels"]["leaked_open_tag"] and not r3["panels"][
            "leaked_bare_close"
        ]

        await turn("turn4 plant code", TURN_PLANT, "sys-4")
        from engine.context.runtime import commit_pending_turn_to_history
        from engine.memory_store import get_db_connection

        committed = commit_pending_turn_to_history(GAME_SESSION["context"])
        print(f"committed plant episodic: {committed}")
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
            await asyncio.sleep(0.4)
        print(f"event_vec rows before recall: {vec_n}")
        checks["episodic_indexed"] = vec_n > 0

        r5 = await turn("turn5 recall code", TURN_RECALL, "sys-5")
        recall_blob = (
            r5["narration"]
            + " "
            + json.dumps(r5["mem"], ensure_ascii=False)
            + " "
            + " ".join(str(h.get("snippet") or "") for h in (r5["mem"].get("hits") or []) if isinstance(h, dict))
        ).lower()
        checks["recall_plum_wire"] = "plum-wire" in recall_blob or "plum wire" in recall_blob
        checks["t5_memory_hits"] = int(r5["mem"].get("hit_count") or 0) > 0 or int(
            r5["mem"].get("fused_count") or 0
        ) > 0
        checks["t5_panels_clean"] = not r5["panels"]["leaked_open_tag"] and not r5["panels"][
            "leaked_bare_close"
        ]

    print("\n=== SYSTEMS PROBE ===")
    failed = []
    for key, ok in checks.items():
        mark = "PASS" if ok else "FAIL"
        print(f"  {mark} {key}")
        if not ok:
            failed.append(key)
    if failed:
        print("FAILED:", ", ".join(failed))
        return 2
    print("ALL CHECKS PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
