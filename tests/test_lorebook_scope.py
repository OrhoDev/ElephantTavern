"""A character lorebook does not fire because someone else is in the room."""

from pathlib import Path

from engine.context.prompt_assemble import _build_turn_retrieval_plan
from engine.nce.compiler import _chunk_entry
from engine.nce.engine import NceEngine
from engine.nce.models import LoreEntry, NceConfig

REN_BODY = "REN_GLOW_BODY she runs the crossing glow network."
KESH_BODY = "KESH_PRACTICE_BODY he is late to the gate ledger."
WORLD_BODY = "WORLD_WINTER_BODY a cold city."


def _engine():
    entries = [
        LoreEntry(
            id="ren-glow",
            title="Glow",
            keys=["glow network"],
            content=REN_BODY,
            source="lorebook:ren",
        ),
        LoreEntry(
            id="guild_officer_kesh-practice",
            title="Practice",
            keys=["gate ledger"],
            content=KESH_BODY,
            source="lorebook:guild_officer_kesh",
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


def test_kesh_present_does_not_open_kims_book():
    text = _injected(_run(_engine(), present=["guild_officer_kesh"], mention="hey"))
    assert REN_BODY not in text
    assert KESH_BODY in text
    assert WORLD_BODY in text


def test_user_line_can_open_an_absent_book():
    text = _injected(_run(_engine(), present=["guild_officer_kesh"], mention="What is the glow network?"))
    assert REN_BODY in text


def test_owner_on_roster_and_a_key_hit_includes_the_book():
    text = _injected(_run(_engine(), present=["ren"], mention="Tell me about the glow network"))
    assert REN_BODY in text
    assert KESH_BODY not in text


def test_nce_scan_extras_omit_roster_names():
    plan = _build_turn_retrieval_plan(
        {"scene": "Garage", "history": []},
        "hey",
        "",
        [{"name": "Ren Carver", "character_id": "ren"}, {"name": "Guild Officer Kesh", "character_id": "guild_officer_kesh"}],
    )
    blob = " ".join(plan["nce_extras"]).lower()
    assert "ren carver" not in blob
    assert "guild_officer_kesh" not in blob
    assert "ren carver" in plan["recall_query"].lower()
