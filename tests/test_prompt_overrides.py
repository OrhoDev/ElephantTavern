"""Host prompt-library overrides and the format tails that stay in Python."""

from fastapi.testclient import TestClient

import api as api_mod
from engine.context.prompts.system import (
    _SYSTEM_PROMPT_CACHE,
    compile_system_prompt,
    get_decision_system_prompt,
)
from engine.context import build_decision_prompt, create_context
from engine.intent_plan import acting_npc_specs, intent_json_template_v2
from engine.prompt_overrides import (
    public_payload,
    reset_section,
    save_section,
    section_is_customized,
)
from engine.prompt_prefix_cache import prefix_cache_fingerprint
from engine.state_manager import StateManager


def _fingerprint() -> str:
    return prefix_cache_fingerprint(
        provider="ollama",
        model="test",
        system="system",
        stable_prefix="stable",
    )


def _decision_context():
    player = {
        "name": "Kesh",
        "character_id": "guild_officer_kesh",
        "state": {"stats": {"hp": 50, "max_hp": 50, "energy": 20, "max_energy": 20}, "relationships": {}},
    }
    ctx = create_context(
        state_manager=StateManager(world_name="standalone"),
        characters=[player],
        user_character="guild_officer_kesh",
        scene="Alley",
        mode="api",
    )
    ctx["characters"] = [
        player,
        {
            "name": "Test NPC",
            "personality": "Wary.",
            "goals": ["leave"],
            "enemies": [],
            "state": {"stats": {"hp": 40, "max_hp": 40, "energy": 10, "max_energy": 10}, "relationships": {}},
        },
    ]
    return ctx


def test_override_replaces_style_and_reset_restores_shipped_text():
    before = _fingerprint()
    save_section("style", "UNIQUE_STYLE_SENTENCE for this engine.")
    assert section_is_customized("style")
    compiled = compile_system_prompt("tier2", "Ava", context={}, economy={})
    assert "UNIQUE_STYLE_SENTENCE" in compiled
    assert "Idle roster can stay silent" not in compiled
    assert "Write what these people do next." in compiled
    assert _fingerprint() != before

    reset_section("style")
    assert not section_is_customized("style")
    _SYSTEM_PROMPT_CACHE.clear()
    restored = compile_system_prompt("tier2", "Ava", context={}, economy={})
    assert "Write what these people do next." in restored
    assert "UNIQUE_STYLE_SENTENCE" not in restored


def test_blank_section_is_omitted_and_compact_keeps_a_custom_style():
    save_section("style", "")
    assert section_is_customized("style")
    compiled = compile_system_prompt(
        "tier2",
        "Ava",
        context={},
        economy={"compact_narration_system": True},
    )
    assert "<style_constraints>" not in compiled
    assert "Write what these people do next." in compiled
    assert "Specific, uneven dialogue" not in compiled

    save_section("style", "CUSTOM_COMPACT_STYLE")
    compact = compile_system_prompt(
        "tier2",
        "Ava",
        context={},
        economy={"compact_narration_system": True},
    )
    assert "CUSTOM_COMPACT_STYLE" in compact
    assert "Specific, uneven dialogue" not in compact


def test_narrator_keeps_reply_tags_and_output_contract_when_kernel_is_blank():
    save_section("kernel", "")
    compiled = compile_system_prompt("tier2", "Ava", context={}, economy={})
    assert "PLAYER AUTONOMY" not in compiled
    assert "<prompt_tags>" not in compiled
    assert "<output_contract>" in compiled
    assert "roster element tag" in compiled


def test_decision_system_drops_json_skeleton_and_user_prompt_keeps_template():
    system = get_decision_system_prompt()
    assert "<output_format>" not in system
    assert "target_id" not in system

    ctx = _decision_context()
    prompt = build_decision_prompt(ctx, "What do we do?")
    template = intent_json_template_v2(acting_npc_specs(ctx)).strip()
    assert template in prompt
    assert prompt.rstrip().endswith(template)


def test_saving_the_shipped_text_clears_the_override():
    shipped = next(row["text"] for row in public_payload()["sections"] if row["id"] == "social")
    save_section("social", shipped + " ")
    assert not section_is_customized("social")


def test_prompt_override_routes_are_host_only_and_roundtrip():
    lan = TestClient(api_mod.app, client=("10.0.0.8", 54321))
    assert lan.get("/api/settings/prompt_overrides").status_code == 403

    host = TestClient(api_mod.app, client=("127.0.0.1", 54321))
    listed = host.get("/api/settings/prompt_overrides")
    assert listed.status_code == 200
    body = listed.json()
    kernel = next(row for row in body["sections"] if row["id"] == "kernel")
    assert kernel["format_tail_label"] == "Reply tags"
    assert "user_action" in kernel["format_tail"]
    assert kernel["customized"] is False

    saved = host.post(
        "/api/settings/prompt_overrides",
        json={"section": "prose_craft_authoring", "text": "STUDIO_CRAFT_OVERRIDE"},
    )
    assert saved.status_code == 200
    craft = next(row for row in saved.json()["sections"] if row["id"] == "prose_craft_authoring")
    assert craft["customized"] is True
    assert craft["text"] == "STUDIO_CRAFT_OVERRIDE"
    assert craft["format_tail"] == ""

    reset = host.post(
        "/api/settings/prompt_overrides",
        json={"section": "prose_craft_authoring", "reset": True},
    )
    assert reset.status_code == 200
    craft = next(row for row in reset.json()["sections"] if row["id"] == "prose_craft_authoring")
    assert craft["customized"] is False
