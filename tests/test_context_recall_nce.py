from types import SimpleNamespace

from engine.context import build_prompt, create_context
from engine.memory_store import log_event, normalize_memory_event_id


class _StubState:
    def __init__(self, nce_result=None):
        self.world_name = "testworld"
        self.world_rules = {"setting": "Baseline lore"}
        self.techniques = {}
        self.characters = {}
        self._nce_result = nce_result
        self.config = {"system_runtime": {}}

    def retrieve_knowledge(self, *_args, **_kwargs):
        return []

    def get_retrieval_debug(self):
        return {}

    def select_dialogue_exchanges(self, *_args, **_kwargs):
        return []

    def get_dialogue_bank_debug(self):
        return {}

    def run_lore_context(self, *_args, **_kwargs):
        return self._nce_result


def _base_context(state):
    return {
        "state_manager": state,
        "characters": [{"name": "Mira", "state": {"stats": {"hp": 100, "energy": 100}}}],
        "history": [],
        "scene": "Forest edge",
        "important": [],
        "user_character": "Player",
        "max_his_size": 6,
        "turn_count": 0,
        "token_economy": {},
        "memory_session_id": "sess_123",
        "systems": {},
        "rp_style": "balanced",
        "use_inventory": True,
        "session_prefs": {},
    }


def test_recall_context_injected_from_session_search(monkeypatch):
    state = _StubState()
    context = _base_context(state)
    log_event(
        normalize_memory_event_id("sess_123"),
        4,
        "turn",
        "Found amulet under the altar.",
        witnesses=["Mira"],
    )

    monkeypatch.setattr(
        "engine.context.runtime.search_session_turns",
        lambda *_args, **_kwargs: [{"turn_no": 4, "snippet": "Found [amulet] under the altar."}],
    )
    # Keep injectable episodic thin so recall gate still runs (< 2 hits).
    monkeypatch.setattr(
        "engine.memory.retrieval.retrieve_memory_context",
        lambda **_kwargs: [],
    )

    prompt = build_prompt(context, "I inspect the altar", npc_decisions="")

    assert "<recall_context>" in prompt
    assert "Turn 4" in prompt
    assert "amulet" in prompt
    assert context.get("_last_recall_debug", {}).get("skipped") is not True


def test_recall_query_is_the_player_line_not_scene_or_roster(monkeypatch):
    state = _StubState()
    context = _base_context(state)
    context["scene"] = "Ren's stall"
    context["characters"] = [
        {"name": "Jordan Reed", "state": {"stats": {"hp": 100, "energy": 100}}},
        {"name": "Ren Carver", "state": {"stats": {"hp": 100, "energy": 100}}},
    ]
    captured = {}

    def _fake_search(_sid, query, limit=3, **_kwargs):
        captured["query"] = query
        return []

    monkeypatch.setattr("engine.context.runtime.search_session_turns", _fake_search)
    monkeypatch.setattr(
        "engine.memory.retrieval.retrieve_memory_context",
        lambda **_kwargs: [],
    )

    build_prompt(context, 'You cold?\n*I ask, a practiced, doctorly routine.*', npc_decisions="")

    query = captured.get("query") or ""
    assert "You cold?" in query
    assert "Jordan Reed" not in query
    assert "Ren Carver" not in query
    assert "stall" not in query.lower()


def test_recall_drops_hits_already_in_live_history(monkeypatch):
    state = _StubState()
    context = _base_context(state)
    context["turn_count"] = 12
    context["max_his_size"] = 5
    context["history"] = [{"role": "user", "content": f"turn {n}"} for n in range(8, 13)]
    eid = normalize_memory_event_id("sess_123")
    log_event(eid, 3, "turn", "They bought a spare mask at Ember Market.", witnesses=["Mira"])
    log_event(eid, 11, "turn", "Ren stops under the buzzing amber glow.", witnesses=["Mira"])

    monkeypatch.setattr(
        "engine.context.runtime.search_session_turns",
        lambda *_args, **_kwargs: [
            {"turn_no": 11, "snippet": "Ren stops under the buzzing amber glow."},
            {"turn_no": 3, "snippet": "They bought a spare mask at Ember Market."},
        ],
    )
    monkeypatch.setattr(
        "engine.memory.retrieval.retrieve_memory_context",
        lambda **_kwargs: [],
    )

    prompt = build_prompt(context, "You cold?", npc_decisions="")
    selected = (context.get("_last_recall_debug") or {}).get("selected") or []
    turns = [row.get("turn_number") for row in selected]
    assert 11 not in turns
    assert 3 in turns
    assert "Ember Market" in prompt
    assert "buzzing amber glow" not in prompt


def test_recall_skipped_when_episodic_sufficient(monkeypatch):
    state = _StubState()
    context = _base_context(state)
    calls = {"n": 0}

    def _fake_search(*_a, **_k):
        calls["n"] += 1
        return [{"turn_no": 9, "snippet": "should not inject"}]

    monkeypatch.setattr("engine.context.runtime.search_session_turns", _fake_search)
    monkeypatch.setattr(
        "engine.memory.retrieval.retrieve_memory_context",
        lambda **_kwargs: [
            {
                "id": 1,
                "turn_number": 2,
                "type": "turn",
                "source": "bm25",
                "content": "User: hi. Narrator: hello.",
            },
            {
                "id": 2,
                "turn_number": 3,
                "type": "turn",
                "source": "bm25",
                "content": "User: again. Narrator: again.",
            },
        ],
    )

    prompt = build_prompt(context, "I inspect the altar", npc_decisions="")

    assert calls["n"] == 0
    assert "<recall_context>" not in prompt
    dbg = context.get("_last_recall_debug") or {}
    assert dbg.get("skipped") is True
    assert dbg.get("reason") == "episodic_sufficient"


def test_nce_world_and_immediate_lore_are_injected():
    nce_result = SimpleNamespace(
        world_block="## Context\nAncient oath binds this glade.",
        immediate_block="Shards of old vows stir in the roots.",
        next_active=[{"chunk_id": "oath#0"}],
        debug={"path": "nce", "selected": ["oath"]},
    )
    state = _StubState(nce_result=nce_result)
    context = _base_context(state)

    prompt = build_prompt(context, "I ask about the oath", npc_decisions="")

    assert "Ancient oath binds this glade." in prompt
    assert "<immediate_lore>" in prompt
    assert "Shards of old vows" in prompt
    # Picked anew each turn: ahead of <history> it would break the provider's prompt cache.
    assert prompt.find("</history>") < prompt.find("<canon>") < prompt.find("<turn_frame>")
    assert prompt.find("</history>") < prompt.find("<immediate_lore>")
    assert prompt.find("<immediate_lore>") < prompt.find("<turn_frame>")
    assert context.get("nce_active") == [{"chunk_id": "oath#0"}]


def test_create_context_nce_active_default():
    state = _StubState()
    ctx = create_context(state, user_character="Player", scene="Forest edge")
    assert ctx.get("nce_active") == []


def test_nce_active_save_load_roundtrip(tmp_path, monkeypatch):
    """nce_active survives save_session → load_session context_json."""
    from engine.context import create_context, save_session, load_session

    monkeypatch.setattr("engine.session_store.DB_PATH", tmp_path / "engine.db")
    monkeypatch.setattr("engine.session_store._schema_ready", False)

    state = _StubState()
    ctx = create_context(state, user_character="Player", scene="Forest edge")
    ctx["nce_active"] = [{"chunk_id": "oath#0"}, {"chunk_id": "glade#2"}]
    ctx["memory_event_id"] = 4242

    sid = save_session(ctx, session_id="testworld_scene_1", label="Test")
    loaded = load_session(sid)
    assert loaded is not None
    restored = (loaded.get("context") or {}).get("nce_active")
    assert restored == [{"chunk_id": "oath#0"}, {"chunk_id": "glade#2"}]
    assert (loaded.get("context") or {}).get("memory_event_id") == 4242


def test_rewind_restores_nce_active_from_runtime():
    """Timeline merge uses per-turn runtime snapshot including nce_active."""
    import api as api_mod

    live = {
        "scene": "Glade",
        "nce_active": [{"chunk_id": "new#9"}],
        "memory_session_id": "sess",
        "characters": [],
        "history": [],
    }
    snap = {
        "scene": "Glade",
        "nce_active": [{"chunk_id": "oath#0"}],
        "characters": [],
        "turn_count": 2,
    }
    merged = api_mod._merge_snapshot_into_context(live, snap, truncated=[])
    assert merged["nce_active"] == [{"chunk_id": "oath#0"}]


def test_truncate_turn_log_keeps_runtime():
    log = [
        {"turn": 1, "_runtime": {"draft_contexts": [{"nce_active": []}]}},
        {"turn": 2},
    ]
    from engine.timeline_ops import truncate_turn_log

    out = truncate_turn_log(log, 2)
    assert len(out) == 2
    assert "_runtime" in out[0]
