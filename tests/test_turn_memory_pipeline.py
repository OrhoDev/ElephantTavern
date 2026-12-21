"""Full TurnPipeline turns that write SQLite episodic memory, then recall it.

An accepted narration is an episodic row immediately. ``process_play_turn``
moves the previous pending beat into ``<history>`` before the next input.
"""

from __future__ import annotations

import copy
from contextlib import ExitStack, contextmanager
from unittest.mock import AsyncMock, patch

from engine.chat import process_play_turn, process_turn
from engine.context import build_prompt, create_context
from engine.memory.retrieval import retrieve_memory_context
from engine.memory_store import (
    ensure_memory_event_id,
    get_db_connection,
    log_event,
    resolve_memory_event_id,
)
from engine.state_manager import StateManager

WATCHWORD = "cinderwatch ninefold"
PRIVATE_TOKEN = "solitaryobsidian"
RECALL_QUERY = "Ren whisper watchword cinderwatch ninefold"

_LOCATIONS = [
    {"id": "apartment", "name": "Apartment", "parent": ""},
    {"id": "living-room", "name": "Living Room", "parent": "Apartment"},
]


def _player():
    return {
        "name": "Jordan Reed",
        "character_id": "jordan",
        "type": "persona",
        "is_player": True,
        "state": {
            "stats": {"hp": 100, "max_hp": 100, "energy": 40, "max_energy": 40},
            "cooldowns": {},
            "status_effects": {},
            "conditions": [],
            "unlocked_techniques": [],
        },
    }


def _ren():
    return {
        "character_id": "ren_carver",
        "name": "Ren Carver",
        "location": "Apartment",
        "state": {"stats": {"hp": 50, "max_hp": 50}},
    }


def _memory_context():
    sm = StateManager(world_name="standalone")
    sm.locations = copy.deepcopy(_LOCATIONS)
    sm.characters = {"ren_carver": copy.deepcopy(_ren())}
    if not isinstance(sm.config, dict):
        sm.config = {}
    ctx = create_context(
        state_manager=sm,
        characters=[_player(), copy.deepcopy(_ren())],
        user_character="jordan",
        scene="Apartment",
        mode="api",
    )
    ctx["systems"] = {
        "encounters": False,
        "techniques": False,
        "inventory": False,
        "rules_validation": False,
        "analyst": False,
        "memory": True,
        "npc_intent": False,
    }
    ctx["memory_embeddings_enabled"] = False
    te = dict(ctx.get("token_economy") or {})
    te["memory_top_k"] = 8
    te["recall_top_k"] = 3
    te["max_history_turns"] = 3
    ctx["token_economy"] = te
    ensure_memory_event_id(ctx)
    return ctx


@contextmanager
def _offline_embeddings():
    """Keep retrieval on BM25. Live embedders would stall mocked pipeline tests."""
    with ExitStack() as stack:
        stack.enter_context(patch("engine.memory.retrieval.get_embedding", return_value=None))
        stack.enter_context(patch("engine.memory.retrieval._embed_and_store_event", return_value=None))
        stack.enter_context(patch("engine.embedding.embed_text", return_value=None))
        stack.enter_context(
            patch("engine.embedding.embed_text_with_meta", return_value=(None, "offline"))
        )
        stack.enter_context(patch("engine.embedding._cached_ollama_reachable", return_value=False))
        yield


from tests.narrator_stub import stub_narrator_return


def _narration(text: str) -> str:
    return stub_narrator_return(text)[0]


def _run(ctx, user_input: str, narration: str, *, play: bool = True):
    with patch("engine.pipeline.llm_ask", new_callable=AsyncMock) as mock_ask:
        mock_ask.return_value = (_narration(narration), 24, 10, "ok")
        fn = process_play_turn if play else process_turn
        result = fn(user_input, ctx)
    assert "error" not in result
    return result


def _episodic_turns(ctx):
    eid = resolve_memory_event_id(ctx)
    conn = get_db_connection()
    try:
        rows = conn.execute(
            """
            SELECT id, turn_number, type, content, witnesses_json
            FROM events
            WHERE session_id = ? AND type = 'turn'
            ORDER BY turn_number, id
            """,
            (eid,),
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def _history_blob(ctx) -> str:
    bits = []
    for row in ctx.get("history") or []:
        if isinstance(row, dict):
            bits.append(str(row.get("content") or ""))
        else:
            bits.append(str(row or ""))
    return "\n".join(bits)


def test_accepted_narration_writes_episodic_row_before_history():
    ctx = _memory_context()
    with _offline_embeddings():
        _run(
            ctx,
            f"I whisper to Ren that our watchword is {WATCHWORD}.",
            f"Ren nods and locks {WATCHWORD} behind her teeth.",
            play=False,
        )
    assert ctx.get("_pending_turn")
    assert WATCHWORD not in _history_blob(ctx)
    rows = _episodic_turns(ctx)
    assert len(rows) == 1
    assert int(rows[0]["turn_number"]) == 1
    assert WATCHWORD in str(rows[0].get("content") or "")


def test_pipeline_builds_episodic_corpus_then_recalls_watchword():
    ctx = _memory_context()
    plant_line = f"I whisper to Ren that our watchword is {WATCHWORD}."
    plant_narr = f"Ren nods. She locks {WATCHWORD} behind her teeth and will not write the watchword down."

    with _offline_embeddings():
        _run(ctx, plant_line, plant_narr)
        accepted = _episodic_turns(ctx)
        assert len(accepted) == 1
        assert int(accepted[0]["turn_number"]) == 1
        assert WATCHWORD in str(accepted[0].get("content") or "")
        assert WATCHWORD in str((ctx.get("_pending_turn") or {}).get("narration") or "")

        for i in range(6):
            _run(
                ctx,
                f"I watch the rain on the market stalls, beat {i}.",
                f"Rain hammers the market stalls. Nobody mentions a passphrase. Beat {i}.",
            )

        planted = _episodic_turns(ctx)
        assert planted, "commit-on-advance should have written the whisper before later turns"
        plant_blob = "\n".join(str(r.get("content") or "") for r in planted)
        assert WATCHWORD in plant_blob
        plant_turn = next(
            int(r["turn_number"]) for r in planted if WATCHWORD in str(r.get("content") or "")
        )
        assert plant_turn == 1

        hist = _history_blob(ctx)
        assert WATCHWORD not in hist, "the whisper must have aged out of the visible history window"

        sid = resolve_memory_event_id(ctx)
        scene_names = [
            str(c.get("name") or "").strip()
            for c in (ctx.get("characters") or [])
            if isinstance(c, dict) and str(c.get("name") or "").strip()
        ]
        hits = retrieve_memory_context(
            RECALL_QUERY,
            session_id=sid,
            limit_per_source=8,
            total_limit=8,
            include_graph=False,
            scene_names=scene_names,
        )
        hit_blob = " ".join(str(h.get("content") or "") for h in hits)
        assert WATCHWORD in hit_blob
        assert any(int(h.get("turn_number") or 0) == plant_turn for h in hits)

        milestone_id = log_event(
            sid,
            plant_turn,
            "milestone",
            "core pointer cinderwatch ninefold",
            witnesses=scene_names,
        )
        assert milestone_id
        pointer_hits = retrieve_memory_context(
            "cinderwatch ninefold watchword",
            session_id=sid,
            limit_per_source=8,
            total_limit=8,
            include_graph=False,
            scene_names=scene_names,
        )
        pointer_blob = " ".join(str(h.get("content") or "") for h in pointer_hits)
        assert WATCHWORD in pointer_blob
        assert "core pointer" not in pointer_blob
        assert all(str(h.get("type") or "") != "milestone" for h in pointer_hits)

        log_event(
            sid,
            99,
            "turn",
            f"Jordan hid the {PRIVATE_TOKEN} coin when Ren was gone.",
            witnesses=["Jordan Reed"],
        )
        private_hits = retrieve_memory_context(
            PRIVATE_TOKEN,
            session_id=sid,
            limit_per_source=8,
            total_limit=8,
            include_graph=False,
            scene_names=scene_names,
        )
        private_blob = " ".join(str(h.get("content") or "") for h in private_hits)
        assert PRIVATE_TOKEN not in private_blob

        prompt = build_prompt(ctx, RECALL_QUERY)
        assert "<memory_context>" in prompt
        assert prompt.find("</history>") < prompt.find("<memory_context>")
        assert WATCHWORD in prompt
        assert PRIVATE_TOKEN not in prompt

        result = _run(
            ctx,
            RECALL_QUERY,
            "Ren taps her temple. She still has the watchword.",
        )
        mem = (result.get("diagnostics") or {}).get("memory_retrieval") or {}
        snippets = " ".join(str(h.get("snippet") or "") for h in (mem.get("hits") or []))
        assert mem.get("hit_count", 0) >= 1
        assert WATCHWORD in snippets or WATCHWORD in (prompt + snippets)
        assert int(mem.get("bm25_candidates") or 0) >= 1
        assert PRIVATE_TOKEN not in snippets
