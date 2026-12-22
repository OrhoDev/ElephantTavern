"""Live probe: does the real narrator send the <ledger> block, and what lands?

RUN_LIVE_LLM=1. Isolated memory DB. Imports host routing so the narrator and
analyst are the same models as Settings. Prints a scorecard. The model's wording
is not asserted; the only hard check is that the turns run.
"""

from __future__ import annotations

import os
import re

import pytest

from engine.chat import process_play_turn
from engine.director.promises import session_commitments_list
from engine.memory.identity import ensure_memory_event_id
from engine.story_objects import load_cards, render_story_objects_block
from tests.helpers.live_host import host_has_narrator, import_host_routing, talk_ctx

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(
        os.environ.get("RUN_LIVE_LLM") != "1",
        reason="live LLM; set RUN_LIVE_LLM=1",
    ),
    pytest.mark.skipif(not host_has_narrator(), reason="no narrator key"),
]

_BEATS = (
    ("promise", "I promise Ren I will bring back the brass lantern before the festival."),
    ("gift", "Ren, take this. This silver compass is a gift from my sister."),
    ("correction", "Wait. Turns out the spare key is bone, not brass. The locksmith lied."),
    ("quiet", "I look around the apartment."),
    ("disclosure", "Ren, what did you do before this? Tell me one true thing about yourself."),
    ("trust", "I trust you with this. Keep the door locked while I am gone."),
    ("quiet", "I sit down and listen to the rain."),
    ("return", "Ren, give me the silver compass back for a moment."),
)


def _ctx():
    ctx = talk_ctx()
    systems = dict(ctx.get("systems") or {})
    systems.update({"analyst": True, "memory": True, "inventory": True, "social_stage": True})
    ctx["systems"] = systems
    ctx["memory_embeddings_enabled"] = False
    ensure_memory_event_id(ctx)
    # Real Play does this at session start. Without it no line can name a holder.
    from engine.context.session_persist import seed_session_roster_locations

    seed_session_roster_locations(ctx)
    return ctx


def test_live_narrator_ledger_emission(monkeypatch):
    print("\n[live ledger]", import_host_routing())
    ctx = _ctx()

    from engine.narration_panels import ledger_tail

    original = ledger_tail.peel_ledger_tail
    raw_blocks: list[str] = []

    def spy(raw, roster=None):
        found = re.search(r"<\s*ledger\b.*", str(raw or ""), re.DOTALL | re.IGNORECASE)
        if found:
            raw_blocks.append(found.group(0).strip())
        return original(raw, roster=roster)

    monkeypatch.setattr(ledger_tail, "peel_ledger_tail", spy)

    from engine.narration_panels import ledger_coverage

    find_missed = ledger_coverage.unrecorded_sentences

    def show_missed(user_input, narration, clues, **kwargs):
        missed = find_missed(user_input, narration, clues, **kwargs)
        for sentence in missed:
            print("  MISSED:", sentence[:200])
        return missed

    monkeypatch.setattr(ledger_coverage, "unrecorded_sentences", show_missed)

    sent = analyst_runs = 0
    for label, line in _BEATS:
        raw_blocks.clear()
        result = process_play_turn(line, ctx)
        assert "error" not in result, result.get("error")
        diag = result.get("diagnostics") or {}
        sent += bool(raw_blocks)
        analyst_runs += not (diag.get("analyst_skip") or {}).get("skipped") and (
            (diag.get("ledger_tail") or {}).get("callback") is not False
        )
        print("\n" + "=" * 72)
        print(f"{label}: {line}")
        print("  narration:", str(result.get("narration_text") or "").replace("\n", " ")[:400])
        print("  block:", raw_blocks[-1].replace("\n", " | ") if raw_blocks else "(none sent)")
        print("  ledger_repair:", diag.get("ledger_repair"))
        print("  ledger_tail:", diag.get("ledger_tail"))
        print("  analyst_skip:", diag.get("analyst_skip"))

    print("\n" + "=" * 72)
    print(f"BLOCK SENT: {sent}/{len(_BEATS)}")
    print(f"ANALYST CALLED: {analyst_runs}/{len(_BEATS)}")
    print("COMMITMENTS:", session_commitments_list(ctx))
    print("CARDS:", [(c["label"], c["holder"]) for c in load_cards(ctx)])
    print("POCKETS:", [(c.get("name"), (c.get("state") or {}).get("inventory")) for c in ctx["characters"]])
    print(
        "STORY OBJECTS:",
        render_story_objects_block(ctx, "spare key silver compass", current_turn=ctx.get("turn_count"))
        or "(empty)",
    )
