"""Shared builders and LLM/embedding stubs for offline systems gauntlets.

These tests use real SQLite FTS rows and Python mechanics. Semantic ranking is
caller-supplied. Narrator/referee/intent/analyst LLM calls are mocked.
"""

from __future__ import annotations

import copy
from contextlib import ExitStack, contextmanager
from typing import Any, Callable, Iterable, Optional
from unittest.mock import AsyncMock, patch

import pytest

from engine.chat import process_play_turn, process_turn
from engine.context import create_context
from engine.memory.identity import ensure_memory_event_id
from engine.memory_store import get_db_connection
from engine.state_manager import StateManager
from engine.witness_utils import event_is_witnessed_by
from tests.narrator_stub import stub_narrator_body, stub_narrator_return

NARRATION = stub_narrator_body("The beat lands.")

LOCATIONS = [
    {"id": "ember-market", "name": "Ember Market", "parent": ""},
    {"id": "apartment", "name": "Apartment", "parent": ""},
    {"id": "living-room", "name": "Living Room", "parent": "Apartment"},
    {"id": "kitchen", "name": "Kitchen", "parent": "Apartment"},
    {"id": "gatehouse", "name": "The Gatehouse", "parent": ""},
]

WORLD_ROSTER = {
    "clerk": {
        "character_id": "clerk",
        "name": "Cafe Clerk",
        "location": "Ember Market",
        "state": {"stats": {"hp": 30, "max_hp": 30}},
    },
    "ren_carver": {
        "character_id": "ren_carver",
        "name": "Ren Carver",
        "location": "Apartment",
        "state": {"stats": {"hp": 50, "max_hp": 50, "energy": 40, "max_energy": 40}},
    },
    "tollkeep_vane": {
        "character_id": "tollkeep_vane",
        "name": "Tollkeep Vane",
        "location": "The Gatehouse",
        "state": {"stats": {"hp": 40, "max_hp": 40}},
    },
    "mira_ashford": {
        "character_id": "mira_ashford",
        "name": "Mira Ashford",
        "location": "Apartment",
        "state": {"stats": {"hp": 40, "max_hp": 40}},
    },
}

EMBER = {
    "id": "ember-lance",
    "name": "Ember Lance",
    "mechanics": {
        "energy_cost": 15,
        "cooldown": 2,
        "applies_status": "Ash Lung",
    },
}

ASH_LUNG = {
    "id": "ash-lung",
    "name": "Ash Lung",
    "mechanics": {
        "tick": {"mode": "lose", "amount": 4, "stat": "hp"},
        "duration_default": 3,
        "auto_expire": True,
    },
}

STUNNED = {
    "id": "stunned",
    "name": "Stunned",
    "mechanics": {
        "block_techniques": True,
        "duration_default": 2,
        "auto_expire": True,
    },
}


def pytest_configure(config):
    config.addinivalue_line(
        "markers",
        "gauntlet: offline hard systems gauntlets (memory, combat, firewalls)",
    )


def player_jordan():
    return {
        "name": "Jordan Reed",
        "character_id": "jordan",
        "type": "persona",
        "is_player": True,
        "base_techniques": ["ember-lance"],
        "state": {
            "stats": {"hp": 100, "max_hp": 100, "energy": 40, "max_energy": 40},
            "cooldowns": {},
            "status_effects": {},
            "conditions": [],
            "unlocked_techniques": [],
        },
    }


def rook():
    return {
        "name": "Rook",
        "character_id": "rook",
        "base_techniques": ["ember-lance"],
        "state": {
            "stats": {"hp": 80, "max_hp": 80, "energy": 50, "max_energy": 50},
            "cooldowns": {},
            "status_effects": {},
            "conditions": [],
            "unlocked_techniques": [],
        },
    }


def mira_stunned():
    return {
        "name": "Mira",
        "character_id": "mira",
        "base_techniques": ["ember-lance"],
        "state": {
            "stats": {"hp": 60, "max_hp": 60, "energy": 40, "max_energy": 40},
            "cooldowns": {},
            "status_effects": {"Stunned": 2},
            "conditions": [],
            "unlocked_techniques": [],
        },
    }


def _base_sm():
    sm = StateManager(world_name="standalone")
    sm.locations = copy.deepcopy(LOCATIONS)
    sm.characters = copy.deepcopy(WORLD_ROSTER)
    sm.techniques_catalog = {"ember-lance": copy.deepcopy(EMBER)}
    sm.techniques = {"ember-lance": "Ember Lance"}
    if not isinstance(sm.config, dict):
        sm.config = {}
    return sm


def mira_mini_context():
    """Jordan + Ren + Mira in the apartment. Memory on, combat off."""
    sm = _base_sm()
    ren = copy.deepcopy(WORLD_ROSTER["ren_carver"])
    mira = copy.deepcopy(WORLD_ROSTER["mira_ashford"])
    ctx = create_context(
        state_manager=sm,
        characters=[player_jordan(), ren, mira],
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
    ctx["token_economy"] = te
    ensure_memory_event_id(ctx)
    return ctx


def ashfall_mini_context(*, scene="Ember Market", characters=None, **system_overrides):
    """Cafe → gatehouse cast with Ember Lance. Mechanics on."""
    sm = _base_sm()
    if characters is None:
        characters = [
            player_jordan(),
            copy.deepcopy(WORLD_ROSTER["clerk"]),
            copy.deepcopy(WORLD_ROSTER["ren_carver"]),
        ]
    ctx = create_context(
        state_manager=sm,
        characters=characters,
        user_character="jordan",
        scene=scene,
        mode="api",
    )
    systems = {
        "encounters": True,
        "techniques": True,
        "inventory": True,
        "rules_validation": False,
        "analyst": False,
        "memory": False,
        "npc_intent": False,
    }
    systems.update(system_overrides)
    ctx["systems"] = systems
    return ctx


def present_names(ctx):
    return [c.get("name") for c in (ctx.get("characters") or [])]


def char_by(ctx, name):
    needle = str(name or "").strip().lower()
    for c in ctx.get("characters") or []:
        if str(c.get("name") or "").strip().lower() == needle:
            return c
        if str(c.get("character_id") or "").strip().lower() == needle:
            return c
    return None


def wrap_narration(
    text: str,
    *,
    mood: str = "downtime",
    scene_update: str | None = None,
    present: str | None = None,
) -> str:
    _ = mood  # legacy kwarg; mood is engine-derived on the turn payload
    return stub_narrator_body(text, scene_update=scene_update, present=present)


@contextmanager
def offline_embeddings():
    """Keep retrieval off live embedders."""
    with ExitStack() as stack:
        stack.enter_context(patch("engine.memory.retrieval.get_embedding", return_value=None))
        stack.enter_context(patch("engine.memory.retrieval._embed_and_store_event", return_value=None))
        stack.enter_context(patch("engine.embedding.embed_text", return_value=None))
        stack.enter_context(
            patch("engine.embedding.embed_text_with_meta", return_value=(None, "offline"))
        )
        stack.enter_context(patch("engine.embedding._cached_ollama_reachable", return_value=False))
        yield


@contextmanager
def stub_semantic_ranks(rows: Iterable[dict]):
    """``search_events_semantic`` returns a caller-supplied rank list (session-scoped)."""
    supplied = [dict(r) for r in rows if isinstance(r, dict)]

    def _semantic(query, session_id=None, limit=5, config=None, **kwargs):
        out = []
        for row in supplied:
            if session_id is not None:
                try:
                    if int(row.get("session_id") or 0) != int(session_id):
                        continue
                except (TypeError, ValueError):
                    continue
            out.append(dict(row))
        cap = max(1, int(limit or 5))
        return out[:cap]

    def _witnessed(query, session_id, witness_name, limit=5, config=None, **kwargs):
        cap = max(1, int(limit or 5))
        hits = _semantic(query, session_id=session_id, limit=64, config=config, **kwargs)
        return [
            row
            for row in hits
            if event_is_witnessed_by(row.get("witnesses_json"), witness_name)
        ][:cap]

    with (
        patch("engine.memory.retrieval.search_events_semantic", side_effect=_semantic),
        patch("engine.memory.retrieval.search_events_semantic_witnessed", side_effect=_witnessed),
    ):
        yield


def run_turn(
    ctx,
    user_input: str,
    narration: str | None = None,
    *,
    play: bool = False,
    side_effect: Callable | None = None,
    extras: Optional[dict] = None,
):
    """Run ``process_turn`` / ``process_play_turn`` with ``engine.pipeline.llm_ask`` mocked."""
    with patch("engine.pipeline.llm_ask", new_callable=AsyncMock) as mock_ask:
        if side_effect is not None:
            mock_ask.side_effect = side_effect
        else:
            text = narration if narration is not None else NARRATION
            mock_ask.return_value = (text, 24, 10, "ok")
        fn = process_play_turn if play else process_turn
        result = fn(user_input, ctx)
        if extras is not None:
            extras["mock_ask"] = mock_ask
    return result


def event_ids_for_session(session_id: int) -> list[int]:
    conn = get_db_connection()
    try:
        rows = conn.execute(
            "SELECT id FROM events WHERE session_id = ? ORDER BY id",
            (int(session_id),),
        ).fetchall()
        return [int(r["id"]) for r in rows]
    finally:
        conn.close()


def count_turn_events(session_id: int) -> int:
    conn = get_db_connection()
    try:
        row = conn.execute(
            "SELECT COUNT(*) AS n FROM events WHERE session_id = ? AND type = 'turn'",
            (int(session_id),),
        ).fetchone()
        return int(row["n"] if row is not None else 0)
    finally:
        conn.close()


def hit_ids(hits: list[dict], k: int = 8) -> list[int]:
    out: list[int] = []
    for row in hits[:k]:
        try:
            out.append(int(row["id"]))
        except (TypeError, ValueError):
            continue
    return out


def hit_rank(hits: list[dict], needle_id: int, *, cap: int = 20) -> int | None:
    for i, eid in enumerate(hit_ids(hits, cap), start=1):
        if eid == needle_id:
            return i
    return None


def semantic_row(
    event_id: int,
    *,
    session_id: int,
    turn_number: int,
    content: str,
    witnesses_json: Any = None,
) -> dict:
    return {
        "id": int(event_id),
        "turn_number": int(turn_number),
        "type": "turn",
        "content": content,
        "session_id": int(session_id),
        "memory_tier": "episodic",
        "witnesses_json": witnesses_json,
        "score": 0.99,
    }
