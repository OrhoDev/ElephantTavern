"""Replies a 3B model really sent, with square brackets where the format asks for angle tags."""

from __future__ import annotations

import pytest

from engine.narration_panels.square_tags import angle_block_tags, angle_speaker_tags

LEDGER = '<ledger>\nitem Jordan Reed "silver compass" drop\n</ledger>'
REPLIES = {
    "speaker, present and ledger": (
        "<scene_update>Crossing Gate</scene_update>\n\n[Ren Carver] Four a sack. Wait, you taking two? Seven then, before the fog turns.\n\n"
        "<Ren Carver>Don't look at the seam like that, it's double-stitched, I did it myself.\n\n[Present]Ren Carver\n\n[" + LEDGER + "]",
        ["Seven then, before the fog turns.", "it's double-stitched, I did it myself."],
    ),
    "heading and a name with no words": (
        "# Ashfall Crossing\nThe sun struggles to rise over the ash-choked caldera, casting a pale glow over the busy stalls.\n\n[Ren Carver] Hold on, hold on, let me count. Six and a half, you're short a half-chit.\n"
        "[Ren Carver]\n<scene_update>Crossing Gate</scene_update>\n<Ren Carver>\n" + LEDGER,
        ["The sun struggles to rise", "you're short a half-chit."],
    ),
}


@pytest.mark.parametrize("name", list(REPLIES))
def test_no_tag_is_shown_and_the_speaker_is_known(app, name):
    reply, words = REPLIES[name]
    app.play_world()
    app.mock.narrate = lambda _prompt: reply
    turn = app.turn("I greet Ren.")
    assert "panels" in turn, turn
    panels = turn["panels"]
    shown = "\n".join(str(p.get("text") or "") for p in panels)
    for text in words:
        assert text in shown
    assert not any(mark in shown for mark in "[]<>#"), shown
    spoken = " ".join(p["text"] for p in panels if p.get("type") == "dialogue" and p.get("speaker") == "Ren Carver")
    assert words[-1] in spoken


def test_the_story_s_own_brackets_stay():
    roster = [{"name": "Ren Carver"}, {"name": "Jordan Reed", "is_player": True}]
    for text in (
        "The sign reads [CLOSED].",
        "[STATUS] Level 4\n[Quest updated]",
        "Ren points at the word [Ren Carver] on the ledger.",
        "[Jordan Reed] Hello.",
    ):
        assert angle_speaker_tags(angle_block_tags(text), roster) == text


def test_an_empty_present_line_does_not_clear_the_scene():
    assert "present" not in angle_block_tags("Rain falls.\n[Present]\n").lower()


def test_a_chapter_heading_stays(app):
    app.play_world()
    app.mock.narrate = lambda _prompt: "# Chapter One\nRain falls on the gate, and the queue shuffles forward a step."
    turn = app.turn("I wait.")
    assert "Chapter One" in str(turn.get("panels") or turn)
