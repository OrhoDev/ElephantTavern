"""A character lorebook does not fire because someone else is in the room."""

from pathlib import Path

from engine.context.prompt_assemble import _build_turn_retrieval_plan
from engine.nce.compiler import _chunk_entry
from engine.nce.engine import NceEngine
from engine.nce.models import LoreEntry, NceConfig

KIM_BODY = "KIM_GLOW_BODY she runs the downtown glow network."
MAKI_BODY = "MAKI_PRACTICE_BODY she is late to the dojo."
WORLD_BODY = "WORLD_WINTER_BODY a cold city."


def _engine():
    entries = [
        LoreEntry(
            id="kim-glow",
            title="Glow",
            keys=["glow network"],
            content=KIM_BODY,
            source="lorebook:kim",
        ),
        LoreEntry(
            id="maki-practice",
            title="Practice",
            keys=["dojo"],
            content=MAKI_BODY,
            source="lorebook:maki",
            constant=True,
        ),
        LoreEntry(
            id="world-winter",
            title="Winter",
            keys=["winter"],
            content=WORLD_BODY,
            source="world:setting",
            constant=True,
        ),
    ]
    chunks = []
    for entry in entries:
        chunks.extend(_chunk_entry(entry))
    return NceEngine(
        Path("."),
        entries,
        chunks,
        {},
        NceConfig(max_token_budget=800, max_graph_depth=0),
    )


def _run(engine, *, present, mention, extras=None):
    return engine.run_turn(
        history=[],
        scene="Garage",
        extras=extras or [mention],
        present_character_ids=present,
        mention_text=mention,
    )


def _injected(result) -> str:
    return "\n".join(
        part
        for part in (
            result.immediate_block,
            result.world_block,
            result.context_block,
            result.background_block,
        )
        if part
    )


def test_maki_present_does_not_open_kims_book():
    text = _injected(_run(_engine(), present=["maki"], mention="hey"))
    assert KIM_BODY not in text
    assert MAKI_BODY in text
    assert WORLD_BODY in text


def test_user_line_can_open_an_absent_book():
    text = _injected(_run(_engine(), present=["maki"], mention="What is the glow network?"))
    assert KIM_BODY in text


def test_owner_on_roster_and_a_key_hit_includes_the_book():
    text = _injected(_run(_engine(), present=["kim"], mention="Tell me about the glow network"))
    assert KIM_BODY in text
    assert MAKI_BODY not in text


def test_nce_scan_extras_omit_roster_names():
    plan = _build_turn_retrieval_plan(
        {"scene": "Garage", "history": []},
        "hey",
        "",
        [{"name": "Ren Carver", "character_id": "kim"}, {"name": "Guild Officer Kesh", "character_id": "maki"}],
    )
    blob = " ".join(plan["nce_extras"]).lower()
    assert "ren carver" not in blob
    assert "maki" not in blob
    assert "ren carver" in plan["recall_query"].lower()
