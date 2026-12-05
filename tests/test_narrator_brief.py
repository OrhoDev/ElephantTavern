"""Narrator orders: system_directive + legacy narrator_style fold into one brief."""

from engine.context.runtime import compose_narrator_brief, compile_system_prompt


def test_compose_joins_distinct_parts():
    assert compose_narrator_brief({
        "system_directive": "Track HP and inventory.",
        "narrator_style": "Short sentences under fire.",
    }) == "Track HP and inventory.\n\nShort sentences under fire."


def test_compose_skips_duplicate_and_empty():
    assert compose_narrator_brief({
        "system_directive": "Same text.",
        "narrator_style": "Same text.",
    }) == "Same text."
    assert compose_narrator_brief({
        "system_directive": "Only this.",
        "narrator_style": "  ",
    }) == "Only this."
    assert compose_narrator_brief({}) == ""
    assert compose_narrator_brief(None) == ""


def test_compile_injects_narrator_brief_as_world_orders():
    prompt = compile_system_prompt(
        "tier3",
        "Ren",
        context={
            "_dpr_mode": "social",
            "narrator_brief": "Bryan Lee O'Malley cadence. Deadpan punchlines.",
        },
    )
    assert "Bryan Lee O'Malley cadence" in prompt
    assert "<world_narrator_orders>" in prompt
    assert "storyteller" in prompt.lower()
    assert prompt.lower().index("storyteller") < prompt.index("</world_narrator_orders>")
    assert "<style_constraints>" not in prompt
    assert prompt.index("</world_narrator_orders>") < prompt.index("<output_contract>")
