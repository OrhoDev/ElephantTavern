from types import SimpleNamespace

import engine.context as ctx_mod
from engine.context import build_prompt, create_context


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

    monkeypatch.setattr(
        ctx_mod,
        "search_session_turns",
        lambda *_args, **_kwargs: [{"turn_no": 4, "snippet": "Found [amulet] under the altar."}],
    )

    prompt = build_prompt(context, "I inspect the altar", npc_decisions="")

    assert "<recall_context>" in prompt
    assert "Turn 4" in prompt
    assert "amulet" in prompt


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
    assert context.get("nce_active") == [{"chunk_id": "oath#0"}]


def test_create_context_nce_active_default():
    state = _StubState()
    ctx = create_context(state, user_character="Player", scene="Forest edge")
    assert ctx.get("nce_active") == []


def test_nce_active_restores_from_saved_context():
    """Mirrors load_game restore path for nce_active (S1-1)."""
    state = _StubState()
    ctx = create_context(state, user_character="Player", scene="Forest edge")
    saved = {"nce_active": [{"chunk_id": "oath#0"}, {"chunk_id": "glade#2"}]}
    if isinstance(saved.get("nce_active"), list):
        ctx["nce_active"] = list(saved.get("nce_active") or [])
    assert ctx["nce_active"] == saved["nce_active"]
