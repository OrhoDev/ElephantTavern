"""Memory-reliability gauntlet: long campaigns, planted facts, common failures.

Offline. Real SQLite FTS rows and Python gates; no model is called. This scores
the deterministic half of memory: does a planted fact still reach the prompt
after many turns. It does not judge what a model writes. That needs a live key.
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import patch

import pytest

from engine.context.session_persist import seed_session_roster_locations
from engine.director.promises import session_commitments_list
from engine.memory.retrieval import filter_episodic_hits_for_prompt, retrieve_memory_context
from engine.memory_store import log_event
from engine.pipeline.dpr import _turn_has_material_state_signal
from engine.story_objects import ensure_item_card, render_story_objects_block, sync_pocket_card
from tests.gauntlets.conftest import (
    mira_mini_context,
    offline_embeddings,
    run_turn,
    wrap_narration,
)

pytestmark = pytest.mark.gauntlet

SESSION = 20001
WITNESS = ["Jordan Reed", "Ren Carver"]

# (turn, kind, planted line, natural probe the player might type later)
PLANTS = [
    (
        5,
        "promise",
        "Jordan swore to Tessa that he would bring back the brass lantern before the festival.",
        "Did I bring back the brass lantern I swore to Tessa about?",
    ),
    (
        8,
        "gift",
        "Ren pressed a silver compass into Jordan's palm. It was a gift from his late sister Mara.",
        "What did Ren say about the silver compass from his sister Mara?",
    ),
    (
        11,
        "correction",
        "The bell tower key turns out to be bone, not iron, and Jordan realised the smith lied.",
        "Is the bell tower key bone or iron?",
    ),
    (
        14,
        "secret",
        "Ren whispered that the watchword at the east wicket is cinder-nine.",
        "What is the watchword at the east wicket?",
    ),
]

CHATTER = (
    "They walked the market lanes and bargained over bread, rope and lamp oil "
    "while the crowd pressed past the stalls on beat {n}."
)


def _plant_campaign(total_turns: int) -> None:
    planted = {t: line for t, _k, line, _p in PLANTS}
    for turn in range(1, total_turns + 1):
        text = planted.get(turn) or CHATTER.format(n=turn)
        log_event(SESSION, turn, "turn", text, witnesses=WITNESS)


def _recalls(probe: str, needle_turn: int, *, at_turn: int) -> bool:
    hits = retrieve_memory_context(
        probe,
        session_id=SESSION,
        limit_per_source=5,
        total_limit=5,
        include_graph=False,
        config={"memory_retrieval_mode": "rrf"},
        current_turn=at_turn,
    )
    return needle_turn in filter_episodic_hits_for_prompt(hits)


@pytest.mark.parametrize("probe_turn", [20, 50, 100])
def test_planted_facts_survive_a_long_campaign(fresh_db, probe_turn):
    """Every planted fact stays retrievable from a natural player line."""
    _plant_campaign(probe_turn)
    with offline_embeddings():
        found = {
            kind: _recalls(probe, turn, at_turn=probe_turn)
            for turn, kind, _line, probe in PLANTS
        }
    score = sum(found.values()) / len(found)
    print(f"recall@{probe_turn}: {score:.2f} {found}")
    assert score >= 0.75, found


def test_plain_chatter_still_skips():
    hit, reason = _turn_has_material_state_signal(
        user_input="I look around the market.",
        narration=(
            "Stalls line both sides of the lane, and the smell of bread and lamp oil "
            "hangs in the air while a cart creaks past toward the river road and the "
            "crowd drifts on without paying them any mind."
        ),
        context={},
    )
    assert hit is False
    assert reason == "stable_turn"


def test_ledger_lines_commit_through_a_play_turn(fresh_db):
    ctx = mira_mini_context()
    ctx["systems"]["inventory"] = True
    # Play does this at session start; without it no line can name a holder.
    seed_session_roster_locations(ctx)
    body = wrap_narration(
        "Ren Carver takes the silver compass and nods. The spare key is bone."
    )
    block = (
        '\n<ledger>\nitem Ren Carver "silver compass" take\n'
        'promise Jordan Reed Ren Carver "bring back the brass lantern"\n'
        'fact "spare key" material "bone"\n</ledger>'
    )
    extras: dict = {}
    with offline_embeddings():
        result = run_turn(
            ctx,
            "Here is my silver compass. I will bring back the brass lantern.",
            body + block,
            play=True,
            extras=extras,
        )
    assert "error" not in result, result.get("error")
    call = extras["mock_ask"].call_args_list[0]
    # Ledger law is system <output_contract> only — not restated in the turn frame.
    assert "Close with the <ledger> block" not in call.args[1]
    system = call.kwargs["system"]
    assert "Every reply ends with one <ledger>" in system
    assert 'item Ren Carver "silver compass" take' in system
    assert "<ledger>\nnone\n</ledger>" in system
    # Play UI stays ledger-free; pending history keeps the closed block.
    assert "<ledger" not in str(result.get("narration_text") or "")
    pending = ctx.get("_pending_turn") or {}
    assert "<ledger>" in str(pending.get("narration") or "")
    assert 'item Ren Carver "silver compass" take' in str(pending.get("narration") or "")
    tail = (result.get("diagnostics") or {}).get("ledger_tail") or {}
    assert tail.get("status") == "applied", tail
    assert tail.get("applied") == 3, tail
    assert session_commitments_list(ctx)[0]["what"] == "bring back the brass lantern"
    story = render_story_objects_block(ctx, "What is the spare key made of?")
    assert "bone" in story and "Silver Compass" in story


@pytest.mark.parametrize(
    "line",
    [
        "Ren, take this. This silver compass is a gift from my sister.",
        "I look around the apartment.",
    ],
)
def test_turn_with_no_ledger_block_asks_for_the_ledger(fresh_db, line):
    ctx = mira_mini_context()
    ctx["systems"]["analyst"] = True
    seed_session_roster_locations(ctx)
    empty = {"extractions": [], "ese_ledger": {"applied_ops": []}, "vitals_applied": {}}
    body = wrap_narration("Ren Carver turns toward the window and waits for a while.")
    with offline_embeddings(), patch(
        "engine.pipeline.execute_analyst_pipeline", return_value=empty
    ):
        result = run_turn(ctx, line, body, play=True)
    assert "error" not in result, result.get("error")
    assert (result.get("diagnostics") or {}).get("ledger_repair", {}).get("attempted") is True


def test_repair_ledger_on_the_second_ask_commits_the_gift(fresh_db):
    ctx = mira_mini_context()
    ctx["systems"]["analyst"] = True
    ctx["systems"]["inventory"] = True
    seed_session_roster_locations(ctx)
    empty = {"extractions": [], "ese_ledger": {"applied_ops": []}, "vitals_applied": {}}
    body = wrap_narration("Ren Carver takes the silver compass and turns it over.")
    gift = "Ren, take this. This silver compass is a gift from my sister."

    async def _asks(task, prompt, *args, **kwargs):
        if "Record this beat's lasting changes" in str(prompt or ""):
            return (
                '<ledger>\nitem Ren Carver "silver compass" take\n'
                'item Jordan Reed "silver compass" drop\n</ledger>',
                12,
                8,
                "ok",
            )
        return (body, 24, 10, "ok")

    with offline_embeddings(), patch(
        "engine.pipeline.execute_analyst_pipeline", return_value=empty
    ) as analyst:
        result = run_turn(ctx, gift, play=True, side_effect=_asks)
    assert "error" not in result, result.get("error")
    repair = (result.get("diagnostics") or {}).get("ledger_repair") or {}
    assert repair.get("accepted") is True, repair
    tail = (result.get("diagnostics") or {}).get("ledger_tail") or {}
    assert tail.get("status") == "applied", tail
    # The take saved the pocket. Alias and material were not bound, so the
    # gift beat still calls the Analyst.
    assert analyst.called is True, result["diagnostics"].get("analyst_skip")
    assert tail.get("callback") is True, tail
    story = render_story_objects_block(ctx, "silver compass")
    assert "Silver Compass" in story or "silver compass" in story.lower()


def _card_ctx(scene: list[str]) -> dict:
    return {
        "memory_session_id": "bench-save",
        "world_name": "bench-world",
        "state_manager": SimpleNamespace(world_name="bench-world", items_catalog={}),
        "turn_count": 60,
        "characters": [{"name": n, "state": {"inventory": []}} for n in scene],
    }


def test_prop_held_by_someone_present_stays_in_view(fresh_db):
    ctx = _card_ctx(["Jordan Reed", "Ren Carver"])
    sync_pocket_card(
        ctx,
        holder={"name": "Ren Carver"},
        catalog_id="silver-compass",
        label="Silver compass",
        held=True,
        turn_number=8,
    )
    block = render_story_objects_block(ctx, "I look around.", current_turn=60)
    assert "Silver compass" in block and "Ren Carver" in block
    away = _card_ctx(["Jordan Reed"])
    assert "Silver compass" not in render_story_objects_block(
        away, "I look around.", current_turn=60
    )


def test_open_promise_card_stays_in_view(fresh_db):
    ctx = _card_ctx(["Jordan Reed", "Tessa"])
    ensure_item_card(
        ctx,
        slug="promise-lantern",
        label="Promise: return the brass lantern",
        kind="concept",
        turn_number=5,
    )
    block = render_story_objects_block(ctx, "I greet Tessa.", current_turn=60)
    assert "Promise: return the brass lantern" in block
