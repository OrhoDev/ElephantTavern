"""Extension host: prompt text, commands, narration_done, notebook."""

from engine.chat_commands import handle_command
from engine.context import build_prompt, create_context
from engine.context.runtime import load_session, save_session
from engine.extensions.host import (
    Contribution,
    Extension,
    dispatch_turn,
    extension_prompt_block,
    narration_accepted,
    notebook,
    register,
    reset_for_tests,
)
from engine.state_manager import StateManager


class _Marker(Extension):
    id = "marker"

    def contribute(self, context):
        return [Contribution(
            id="marker",
            text="sword <gone> & river",
            position="in_prompt",
            depth=2,
            role="system",
        )]


def test_contribution_is_escaped_in_the_narrator_prompt():
    reset_for_tests()
    register(_Marker())
    sm = StateManager(world_name="standalone", enable_retriever=False)
    player = {
        "name": "Jordan Reed",
        "character_id": "jordan_reed",
        "is_player": True,
        "state": {"stats": {"hp": 100, "max_hp": 100, "energy": 80, "max_energy": 100}, "inventory": []},
    }
    ctx = create_context(
        state_manager=sm,
        characters=[player],
        user_character="jordan_reed",
        scene="gate",
        mode="api",
    )
    ctx["systems"] = {"analyst": False, "memory": False, "npc_intent": False, "techniques": False}
    prompt = build_prompt(ctx, "I look at the river.")
    assert '<extension_prompt id="marker"' in prompt
    assert "sword &lt;gone&gt; &amp; river" in prompt
    assert "sword <gone>" not in prompt
    reset_for_tests()


def test_summary_command_does_not_touch_hp_or_inventory():
    from engine.extensions.host import ensure_installed

    reset_for_tests()
    ensure_installed()
    calls = []

    def _quiet(instruction, text):
        calls.append((instruction, text))
        return "The river kept the sword."

    character = {
        "name": "Jordan",
        "state": {
            "stats": {"hp": 40, "max_hp": 100},
            "inventory": [{"id": "sword", "name": "Sword", "qty": 1}],
        },
    }
    ctx = {
        "scene": "river",
        "history": [{"role": "player", "content": "I drop the sword."}],
        "characters": [character],
        "systems": {"extension_summary": True},
        "state_manager": type("SM", (), {"config": {}})(),
        "_extension_quiet": _quiet,
        "_turn_narration": "The current takes it.",
    }
    events = []
    handle_command("/summary", ctx, events)
    assert calls
    assert character["state"]["stats"]["hp"] == 40
    assert character["state"]["inventory"][0]["qty"] == 1
    assert notebook(ctx, "summary")["chat"]["text"] == "The river kept the sword."
    assert any("The river kept the sword." in (row.get("text") or "") for row in events)
    block = extension_prompt_block(ctx)
    assert "The river kept the sword." in block
    assert 'id="summary"' in block
    reset_for_tests()


def test_narration_done_does_not_run_when_narration_was_rejected():
    seen = []

    class _Watch(Extension):
        id = "watch"

        def on_turn(self, event, context):
            seen.append(event)

    reset_for_tests()
    register(_Watch())
    ctx = {"history": [], "systems": {}}
    if narration_accepted(early_exit=True, final_output="She nods.", result=None):
        dispatch_turn("narration_done", ctx)
    if narration_accepted(early_exit=False, final_output="", result={"error": "empty"}):
        dispatch_turn("narration_done", ctx)
    if narration_accepted(early_exit=False, final_output="She nods.", result={"error": "cut off"}):
        dispatch_turn("narration_done", ctx)
    assert seen == []
    assert narration_accepted(early_exit=False, final_output="She nods.", result={})
    dispatch_turn("narration_done", ctx)
    assert seen == ["narration_done"]
    reset_for_tests()


def test_summary_interval_skips_until_forced():
    from engine.extensions.summary import SummaryExtension

    ext = SummaryExtension()
    calls = []
    ctx = {
        "systems": {"extension_summary": True},
        "history": [{"role": "narrator", "content": "One line."}],
        "_extension_quiet": lambda _instruction, _text: calls.append(1) or "Later.",
    }
    notebook(ctx, "summary")["settings"]["interval"] = 4
    ext.on_turn("narration_done", ctx)
    assert calls == []
    assert notebook(ctx, "summary")["chat"].get("text") in (None, "")
    ext.on_turn("narration_done", {**ctx, "_turn_narration": "x" * 1})
    # still under the interval: one history row plus this narration is 2
    assert calls == []
    text = ext._write_summary(ctx, force=True)
    assert text == "Later."
    assert calls == [1]


def test_notebook_survives_save_and_load(tmp_path, monkeypatch):
    monkeypatch.setattr("engine.session_store.DB_PATH", tmp_path / "engine.db")
    monkeypatch.setattr("engine.session_store._schema_ready", False)
    ctx = {
        "scene": "kitchen",
        "history": [],
        "turn_count": 1,
        "characters": [],
        "extension_store": {
            "summary": {
                "settings": {"interval": 4},
                "chat": {"text": "The river kept the sword.", "at_len": 2},
                "character": {},
            }
        },
    }
    sid = save_session(ctx, session_id="ext_store_1", label="Test")
    loaded = load_session(sid)
    restored = (loaded or {}).get("context") or {}
    assert restored["extension_store"]["summary"]["chat"]["text"] == "The river kept the sword."


def test_standing_extension_prompt_is_injected_again():
    ctx = {
        "_extension_prompts": {
            "1_memory": {
                "id": "1_memory",
                "text": "[Summary: The river kept the sword.]",
                "position": "in_prompt",
                "depth": 2,
                "role": "system",
                "ephemeral": False,
            }
        }
    }
    first = extension_prompt_block(ctx)
    second = extension_prompt_block(ctx)
    assert 'id="1_memory"' in first
    assert "The river kept the sword." in first
    assert second == first
    assert "1_memory" in ctx["_extension_prompts"]


def test_in_chat_depth_placement_inserts_into_history():
    from engine.extensions.host import split_extension_blocks

    ctx = {
        "_extension_prompts": {
            "in_chat_note": {
                "id": "in_chat_note",
                "text": "[Memory at depth 1]",
                "position": "in_chat",
                "depth": 1,
                "role": "system",
                "ephemeral": False,
            },
            "frame_note": {
                "id": "frame_note",
                "text": "[Standing frame note]",
                "position": "in_prompt",
                "depth": 0,
                "role": "system",
                "ephemeral": False,
            },
        }
    }
    history_text = "Player: Line one.\nNarrator: Line two.\nPlayer: Line three."
    new_hist, frame_block = split_extension_blocks(ctx, history_text)
    hist_lines = new_hist.splitlines()
    assert any('id="in_chat_note"' in ln for ln in hist_lines)
    assert hist_lines[-1] == "Player: Line three."
    assert 'id="frame_note"' in frame_block
    assert 'id="in_chat_note"' not in frame_block
