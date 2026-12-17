"""Optional prompt XML blocks must omit empty tag pairs entirely."""

from __future__ import annotations

import re

from engine.analyst.context import assemble_analyst_turn_message
from engine.context import build_decision_prompt, build_prompt, create_context
from engine.player_suggest import build_suggest_prompt, snapshot_suggest_context
from engine.prompt_markup import prompt_xml_block
from engine.state_manager import StateManager
from tests.helpers.prompt_ctx import ashfallish_ctx as _ashfallish_ctx

_EMPTY_XML_PAIR_RE = re.compile(
    r"<\s*([a-zA-Z_][\w-]*)\s*>\s*</\s*\1\s*>",
    re.IGNORECASE,
)


def assert_no_empty_xml_pairs(text: str, *, label: str = "") -> None:
    hits = _EMPTY_XML_PAIR_RE.findall(str(text or ""))
    assert not hits, f"{label} empty XML pairs: {hits}"


def test_prompt_xml_block_omits_empty_body():
    assert prompt_xml_block("encounter", "") == ""
    assert prompt_xml_block("encounter", "   ") == ""
    out = prompt_xml_block("encounter", "Ren arrives.", trailing_newlines=0)
    assert out == "<encounter>\nRen arrives.\n</encounter>"
    assert prompt_xml_block("", "x") == ""
    named = prompt_xml_block(
        "character",
        "**Psychology:** Dry.",
        attrs={"name": 'Ren "Pine"'},
        trailing_newlines=0,
    )
    assert named.startswith('<character name="Ren &quot;Pine&quot;">')
    assert "**Psychology:** Dry." in named


def test_narrator_turn_zero_starting_scenario_no_empty_pairs():
    ctx = _ashfallish_ctx(combat=False)
    ctx["turn_count"] = 0
    prompt = build_prompt(ctx, "I step toward the gate.")
    assert "<starting_scenario>" in prompt
    assert "Toll argument" in prompt or "Ash drifts" in prompt
    assert_no_empty_xml_pairs(prompt, label="narrator_t0")


def test_narrator_turn_five_keeps_active_starting_scenario():
    ctx = _ashfallish_ctx(combat=False)
    ctx["turn_count"] = 5
    prompt = build_prompt(ctx, "I step toward the gate.")
    assert "<starting_scenario>" in prompt
    assert "Toll argument" in prompt or "Ash drifts" in prompt
    assert_no_empty_xml_pairs(prompt, label="narrator_t5")


def test_narrator_whitespace_npc_decisions_no_empty_resolved_tag():
    ctx = _ashfallish_ctx(combat=True)
    prompt = build_prompt(ctx, "I hold.", npc_decisions="   \n  ")
    assert_no_empty_xml_pairs(prompt, label="narrator_whitespace_decisions")
    assert not re.search(
        r"<\s*resolved_npc_actions\s*>\s*</\s*resolved_npc_actions\s*>",
        prompt,
        re.IGNORECASE,
    )


def test_intent_prompt_empty_scene_no_empty_scene_tag():
    sm = StateManager(world_name="standalone", enable_retriever=False)
    player = {
        "name": "Jordan Reed",
        "character_id": "jordan_reed",
        "is_player": True,
        "speech_style": "Dry.",
        "state": {"stats": {"hp": 100, "max_hp": 100}, "relationships": {}, "inventory": []},
    }
    mira = {
        "name": "Mira Ashford",
        "character_id": "mira_ashford",
        "speech_style": "Low.",
        "state": {"stats": {"hp": 100, "max_hp": 100}, "relationships": {}, "inventory": []},
    }
    ctx = create_context(
        state_manager=sm,
        characters=[player, mira],
        user_character="jordan_reed",
        scene="",
        mode="api",
    )
    ctx["characters"] = [player, mira]
    ctx["_dpr_mode"] = "social"
    prompt = build_decision_prompt(ctx, "I ask about the toll.")
    assert "<scene>" not in prompt
    assert_no_empty_xml_pairs(prompt, label="intent_empty_scene")


def test_suggest_prompt_minimal_snapshot_no_empty_pairs():
    snap = snapshot_suggest_context(
        {
            "user_character_label": "Ren",
            "scene": "",
            "history": [],
            "characters": [{"name": "Ren", "is_player": True}],
        }
    )
    prompt = build_suggest_prompt(snap, "")
    assert "<player_style>" not in prompt
    assert_no_empty_xml_pairs(prompt, label="suggest_minimal")


def test_analyst_message_early_session_no_empty_pairs():
    ctx = _ashfallish_ctx(combat=False)
    ctx["turn_count"] = 0
    msg = assemble_analyst_turn_message(
        "Jordan Reed",
        "I nod at the gate.",
        "Mira watches the queue.",
        context=ctx,
    )
    assert_no_empty_xml_pairs(msg, label="analyst_early")
