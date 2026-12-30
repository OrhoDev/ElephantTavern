"""Social stage: lock the save, not the take."""

from engine.director.promises import apply_social_take, session_commitments_list
from engine.director.stage import (
    build_social_stage,
    format_social_stage_block,
    social_stage_enabled,
)
from engine.director.take import pop_social_take, veto_social_take
from engine.ledger_view import project_play_ledger
from engine.pipeline.dpr import _should_skip_analyst


def _talk_ctx(**extra):
    ctx = {
        "turn_count": 10,
        "_dpr_mode": "social",
        "systems": {"social_stage": True, "analyst": True},
        "user_character": "Alex",
        "characters": [
            {"name": "Alex", "is_player": True},
            {"name": "Ren Carver"},
        ],
    }
    ctx.update(extra)
    return ctx


def test_quiet_talk_omits_stage_block():
    stage = build_social_stage(_talk_ctx(), "Hey. Long day.")
    assert stage["quiet"] is True
    assert format_social_stage_block(stage) == ""


def test_player_vow_makes_offer_legal():
    stage = build_social_stage(_talk_ctx(), "See you Thursday?")
    assert "offer_promise" in stage["legal"]
    assert "none" in stage["legal"]
    block = format_social_stage_block(stage)
    assert block == ""


def test_open_promise_breaks_only_when_the_line_hedges():
    ctx = _talk_ctx(
        session_commitments=[{
            "id": "thursday",
            "who": "Ren Carver",
            "with": "Alex",
            "what": "thursday",
            "status": "open",
            "due_turn": 8,
        }],
    )
    quiet = build_social_stage(ctx, "Hey. Long day.")
    assert "remind" in quiet["legal"]
    assert "let_slide" in quiet["legal"]
    assert "break" not in quiet["legal"]
    assert "due" not in " ".join(quiet["facts"]).lower()
    assert "turn" not in " ".join(quiet["facts"]).lower()
    block = format_social_stage_block(quiet)
    assert "open promise" in block
    assert "legal" not in block
    assert "illegal" not in block
    stage = build_social_stage(ctx, "I don't know if I can do Thursday.")
    assert "remind" in stage["legal"]
    assert "break" in stage["legal"]
    assert "none" in stage["legal"]
    assert "dating" not in stage["legal"]


def test_veto_drops_illegal_and_unknown():
    stage = {"legal": ["none", "remind"]}
    assert veto_social_take("break", stage) == "none"
    assert veto_social_take("dating", stage) == "none"
    assert veto_social_take("remind", stage) == "remind"


def test_pop_social_take_strips_nested_markup():
    raw = (
        "She tugs the tape flat. <social_take>\n"
        "<legal_tag>offer_promise</legal_tag> "
        "<reason>Ren gives an implicit promise.</reason> </social_take>"
    )
    take, cleaned = pop_social_take(raw)
    assert take == "offer_promise"
    assert "social_take" not in cleaned
    assert "legal_tag" not in cleaned
    assert "implicit" not in cleaned
    assert "<" not in cleaned
    assert "tape flat" in cleaned


def test_pop_social_take_strips_from_chat():
    raw = (
        "She doesn't look up.\n"
        "<Ren Carver>You said Thursday.</Ren Carver>\n"
        "<social_take>remind</social_take>"
    )
    take, cleaned = pop_social_take(raw)
    assert take == "remind"
    assert "social_take" not in cleaned
    assert "Thursday" in cleaned


def test_break_promise_clears_only_this_session(fresh_db):
    from engine.memory.attributes import get_active_relations, set_relation
    from engine.memory.identity import create_entity

    ren = create_entity("Ren Carver", "character", world_id="test")
    alex = create_entity("Alex", "character", world_id="test")
    set_relation(
        ren, "promised", alex,
        strength=0.0, session_id=11, source="social_stage", valence="neutral",
        memo="open promise: thursday",
    )
    set_relation(
        ren, "promised", alex,
        strength=0.0, session_id=22, source="social_stage", valence="neutral",
        memo="open promise: thursday",
    )
    ctx = _talk_ctx(
        memory_session_id=11,
        state_manager=type("SM", (), {"world_name": "test"})(),
        session_commitments=[{
            "id": "thursday",
            "who": "Ren Carver",
            "with": "Alex",
            "what": "thursday",
            "status": "open",
        }],
    )
    applied = apply_social_take(ctx, "break", user_input="I can't make Thursday.")
    assert applied and applied["status"] == "broken"

    def _promised(session_id):
        return [
            row for row in get_active_relations(session_id)
            if str(row.get("predicate") or "") == "promised"
        ]

    assert _promised(22)
    assert _promised(11) == []


def test_keep_offer_and_regen_snapshot():
    ctx = _talk_ctx(turn_count=3)
    stage = build_social_stage(ctx, "See you Thursday.")
    assert "offer_promise" in stage["legal"]
    applied = apply_social_take(ctx, "offer_promise", user_input="See you Thursday.")
    assert applied and applied["op"] == "offer_promise"
    rows = session_commitments_list(ctx)
    assert rows and rows[0]["what"] == "thursday"

    ctx2 = _talk_ctx(turn_count=3)
    build_social_stage(ctx2, "See you Thursday.")
    apply_social_take(ctx2, "offer_promise", user_input="See you Thursday.")
    stage_regen = build_social_stage(ctx2, "See you Thursday.", regen=True)
    assert session_commitments_list(ctx2) == []
    assert "offer_promise" in stage_regen["legal"]


def test_combat_disables_stage():
    ctx = _talk_ctx(combat_active=True, _dpr_mode="combat")
    assert social_stage_enabled(ctx) is False
    assert build_social_stage(ctx, "See you Thursday.")["enabled"] is False


def test_analyst_skip_speech_only():
    assert _should_skip_analyst({"analyst": True}, social_speech_only=True) == (
        False,
        "analyst_enabled",
    )
    assert _should_skip_analyst(
        {"analyst": True, "analyst_fast_path": True},
        social_speech_only=True,
    ) == (True, "social_take_speech")
    assert _should_skip_analyst(
        {"analyst": True, "analyst_strict": True},
        social_speech_only=True,
    ) == (False, "analyst_strict")
    assert _should_skip_analyst({"analyst": True}) == (False, "analyst_enabled")


def test_assemble_injects_stage_and_rebuilds_stale():
    from engine.context.runtime import build_prompt, create_context
    from engine.narration_panels.tagged_prose import compose_tagged_prose_output_contract
    from engine.state_manager import StateManager

    sm = StateManager(world_name="standalone")
    ctx = create_context(
        state_manager=sm,
        characters=[
            {"name": "jordan", "is_player": True},
            {"name": "Ren Carver"},
        ],
        user_character="jordan",
        scene="Apartment",
        mode="api",
    )
    ctx["systems"] = {**(ctx.get("systems") or {}), "social_stage": True, "analyst": True}
    ctx["_dpr_mode"] = "social"
    ctx["_social_stage"] = {
        "enabled": True,
        "quiet": False,
        "facts": ["STALE_FACT_XYZ"],
        "legal": ["none"],
        "illegal": [],
        "not_true": [],
    }
    prompt = build_prompt(ctx, "See you Thursday.")
    assert "STALE_FACT_XYZ" not in prompt
    assert "If you X, I will Y" not in prompt
    assert "Close with one <social_take>" not in prompt
    quiet = build_prompt(ctx, "Hey. Long day.")
    assert "<social_stage>" not in quiet
    assert "<social_take>" not in quiet
    contract = compose_tagged_prose_output_contract([{"name": "Ren Carver"}])
    assert "<social_take>" not in contract


def test_ledger_shows_open_promise():
    ctx = _talk_ctx(
        session_commitments=[{
            "id": "thursday",
            "who": "Ren Carver",
            "what": "thursday",
            "status": "open",
            "due_turn": 8,
        }],
        turn_count=12,
    )
    ledger = project_play_ledger(ctx)
    assert ledger["commitments"]
    assert ledger["commitments"][0]["status"] == "open"
    assert "due_turn" not in ledger["commitments"][0]


def test_the_stage_says_how_a_promise_ends_only_while_one_is_open():
    from engine.director.stage import format_social_stage_block

    base = {"enabled": True, "quiet": False}
    promised = format_social_stage_block({**base, "facts": ["Ren Carver has an open promise to Jordan Reed: bring rope."]})
    assert "kept, broken, or dropped" in promised
    assert "dropped" not in format_social_stage_block({**base, "facts": ["Ren Carver is angry."]})
