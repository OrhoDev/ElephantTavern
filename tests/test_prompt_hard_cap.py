"""Final narrator prompt hard-cap regressions (D11)."""

from engine.prompt_budget import hard_cap_prompt, narrator_user_char_cap


def _prompt(middle: str) -> str:
    return (
        "<context_manifest>\nworld=test\n</context_manifest>\n"
        "<canon>\nThe sky is red.\n</canon>\n"
        f"{middle}\n"
        "<turn_frame>\n"
        "<user_action>\nI open the sealed door.\n</user_action>\n"
        "[DIRECTIVE: RESOLVE STATE]\n"
        "Start immediately with story prose.\n"
        "</turn_frame>\n"
    )


def test_prompt_below_cap_is_unchanged():
    prompt = _prompt("small context")
    capped, debug = hard_cap_prompt(prompt, len(prompt) + 1)

    assert capped == prompt
    assert debug["truncated"] is False
    assert debug["final_chars"] == len(prompt)


def test_oversized_prompt_never_exceeds_hard_cap():
    prompt = _prompt("x" * 50_000)
    capped, debug = hard_cap_prompt(prompt, 2_000)

    assert len(capped) <= 2_000
    assert debug == {
        "cap_chars": 2_000,
        "original_chars": len(prompt),
        "final_chars": len(capped),
        "truncated": True,
        "strategy": "prefix_and_turn_frame",
        "reason": "assembled_prompt_exceeded_cap",
        "omitted_chars": len(prompt) - len(capped),
    }


def test_hard_cap_preserves_manifest_current_action_and_final_directive():
    prompt = _prompt("retrieval and history\n" * 5_000)
    capped, _debug = hard_cap_prompt(prompt, 2_000)

    assert "<context_manifest>" in capped
    assert "I open the sealed door." in capped
    assert "Start immediately with story prose." in capped
    assert "lower-priority context omitted" in capped


def test_pathologically_small_cap_is_still_a_cap():
    prompt = _prompt("x" * 2_000)
    capped, debug = hard_cap_prompt(prompt, 80)

    assert len(capped) <= 80
    assert debug["truncated"] is True
    assert debug["strategy"] in {"turn_frame_split", "critical_tail_only"}


def test_zero_cap_retains_legacy_unlimited_semantics():
    """A stored zero historically meant no configured limit; preserve compatibility."""
    prompt = _prompt("x" * 2_000)
    capped, debug = hard_cap_prompt(prompt, 0)

    assert capped == prompt
    assert debug["truncated"] is False


def _assembled_prompt() -> str:
    return (
        "<context_manifest>\nworld=ashfall_crossing\n</context_manifest>\n"
        "<canon>\nThe caldera glows.\n</canon>\n"
        "<offscene_relations>\nJordan Reed -> Mira Ashford: wary\n</offscene_relations>\n"
        "<active_entities>\nJordan Reed — weary courier\n</active_entities>\n"
        "<logic_constraints>\nemember-lance requires line of sight\n</logic_constraints>\n"
        "<history>\n" + ("old turn prose\n" * 4_000) + "</history>\n"
        "<now>\nPlace: The stall\nJordan Reed carrying the brass key\n</now>\n"
        "<turn_frame>\n"
        "<user_action>\nI open the sealed door.\n</user_action>\n"
        "[DIRECTIVE: RESOLVE STATE]\n"
        "Start immediately with story prose.\n"
        "</turn_frame>\n"
    )


def test_hard_cap_preserves_deterministic_state_over_history():
    prompt = _assembled_prompt()
    capped, debug = hard_cap_prompt(prompt, 2_200)

    assert debug["truncated"] is True
    assert "<now>" in capped
    assert "brass key" in capped
    assert "<logic_constraints>" in capped
    assert "</logic_constraints>" in capped
    assert "<active_entities>" in capped
    assert "</active_entities>" in capped
    assert "I open the sealed door." in capped
    assert capped.count("<active_entities>") == capped.count("</active_entities>")
    assert capped.count("<logic_constraints>") == capped.count("</logic_constraints>")


def test_retrieval_after_history_drops_before_state():
    lore = "<immediate_lore>\n" + ("vow\n" * 3_000) + "</immediate_lore>\n"
    prompt = (
        "<canon>\nThe caldera glows.\n</canon>\n"
        "<active_entities>\nJordan\n</active_entities>\n"
        "<history>\nold\n</history>\n"
        "<now>\nPlace: stall\n</now>\n"
        + lore
        + "<turn_frame>\n<user_action>\nI wait.\n</user_action>\n</turn_frame>\n"
    )
    capped, debug = hard_cap_prompt(prompt, 800)

    assert debug["truncated"] is True
    assert "<canon>" in capped
    assert "<now>" in capped
    assert "I wait." in capped
    assert "<immediate_lore>" not in capped


def test_system_prompt_consumes_the_narrator_window():
    system = "S" * 18_000
    assert narrator_user_char_cap(24_000, system) == 6_000
    assert narrator_user_char_cap(100, "x" * 500) == 1


def test_oversized_turn_frame_drops_whole_blocks_before_slicing():
    bulky = "note " * 800
    prompt = (
        "<turn_frame>\n"
        "<user_action>\nI wait.\n</user_action>\n"
        f"<encounter>\n{bulky}</encounter>\n"
        f"<voice_reference>\n{bulky}</voice_reference>\n"
        f"<ensemble>\n{bulky}</ensemble>\n"
        "[DIRECTIVE: RESOLVE STATE]\n"
        "</turn_frame>\n"
    )
    capped, debug = hard_cap_prompt(prompt, 400)
    assert len(capped) <= 400
    assert "dropped_frame_blocks" in debug
    assert "<encounter>" not in capped
    assert capped.count("<turn_frame>") == capped.count("</turn_frame>")
    assert capped.count("<user_action>") == capped.count("</user_action>")
    assert "<" not in capped[capped.rfind(">") + 1 :] if ">" in capped else True
