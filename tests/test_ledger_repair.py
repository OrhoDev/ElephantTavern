"""Ledger-only repair: when to ask, and when a reply is kept."""

from types import SimpleNamespace

from engine.director.promises import record_ledger_promise
from engine.memory.identity import ensure_memory_event_id
from engine.memory_store import create_entity, get_entity_id_by_name
from engine.narration_panels.ledger_commit import commit_narrator_ledger
from engine.narration_panels.ledger_repair import (
    accept_repaired_ledger,
    ledger_repair_reason,
    prepare_repaired_ledger,
    repair_prompt,
)
from engine.narration_panels.ledger_tail import format_closed_ledger
from engine.narration_panels.ledger_tail import peel_ledger_tail
from tests.gauntlets.conftest import wrap_narration
from tests.narrator_stub import stub_narrator_return

ROSTER = [{"name": "Jordan Reed"}, {"name": "Ren Carver"}]
GIFT = "Ren, take this. This silver compass is a gift from my sister."
QUIET = "I look around the apartment."
RAIN = "I sit down and listen to the rain."
WORLD = "ledger-repair-world"


def _ledger(*lines: str) -> dict:
    raw = "<ledger>\n" + "\n".join(lines) + "\n</ledger>"
    _prose, ledger = peel_ledger_tail(raw, roster=ROSTER)
    return ledger


def test_missing_block_repairs_even_on_a_quiet_line():
    assert ledger_repair_reason({}, QUIET, roster=ROSTER) == "absent"
    assert ledger_repair_reason({"closed": False, "rows": []}, GIFT, roster=ROSTER) == "absent"


def test_written_none_is_trusted():
    ledger = _ledger("none")
    assert ledger["explicit_none"] is True
    assert ledger_repair_reason(ledger, GIFT, roster=ROSTER) == ""
    assert ledger_repair_reason(ledger, QUIET, roster=ROSTER) == ""


def test_closed_partial_block_is_trusted():
    ledger = _ledger('item Ren Carver "silver compass" take')
    said = GIFT + " Turns out the spare key is bone."
    assert ledger_repair_reason(ledger, said, roster=ROSTER) == ""
    trust = _ledger("rel Ren Carver Jordan Reed trusts")
    assert ledger_repair_reason(
        trust,
        "I trust you with this. Keep the door locked while I am gone.",
        roster=ROSTER,
    ) == ""


def test_closed_gift_does_not_repair():
    ledger = _ledger(
        'item Ren Carver "silver compass" take',
        'item Jordan Reed "silver compass" drop',
    )
    assert ledger_repair_reason(ledger, GIFT, roster=ROSTER) == ""


def test_repair_skips_when_frozen_or_command():
    assert ledger_repair_reason({}, GIFT, roster=ROSTER, ledger_frozen=True) == ""
    assert ledger_repair_reason({}, GIFT, roster=ROSTER, command_mode=True) == ""
    assert ledger_repair_reason({}, GIFT, roster=ROSTER, display_rollback=True) == ""


def test_repair_keeps_draft_rows():
    draft = _ledger('item Ren Carver "silver compass" take')
    kept = _ledger(
        'item Ren Carver "silver compass" take',
        'fact "spare key" material "bone"',
    )
    dropped = _ledger('fact "spare key" material "bone"')
    assert accept_repaired_ledger(draft, kept) is True
    assert accept_repaired_ledger(draft, dropped) is False
    assert accept_repaired_ledger(draft, {"closed": False, "rows": []}) is False


def _plant_ctx() -> dict:
    ctx = {
        "memory_session_id": "ledger-repair-save",
        "world_name": WORLD,
        "state_manager": SimpleNamespace(world_name=WORLD, items_catalog={}),
        "turn_count": 4,
        "systems": {"inventory": True},
        "user_character": "Jordan Reed",
        "characters": [
            {
                "name": n,
                "state": {"inventory": []},
                **({"is_player": True, "type": "persona"} if n == "Jordan Reed" else {}),
            }
            for n in ("Jordan Reed", "Ren Carver")
        ],
    }
    for name in ("Jordan Reed", "Ren Carver"):
        if not get_entity_id_by_name(name, world_id=WORLD):
            create_entity(name, "character", world_id=WORLD)
    ensure_memory_event_id(ctx)
    return ctx


def _commit_closed(ctx: dict, user: str, narration: str, *lines: str) -> dict:
    block = "\n".join(lines)
    prose, ledger = peel_ledger_tail(
        f"{narration}\n<ledger>\n{block}\n</ledger>", roster=ctx["characters"]
    )
    ctx["_turn_user_input"] = user
    ctx["_turn_narration"] = prose
    return commit_narrator_ledger(ctx, ledger)


def test_restatement_only_repair_closes_as_none(fresh_db):
    ctx = _plant_ctx()
    planted = _commit_closed(
        ctx,
        "Ren, take this silver compass. I will bring back the brass lantern. "
        "Turns out the spare key is bone. I trust you with this.",
        "Ren Carver takes the silver compass. The spare key is bone.",
        'item Ren Carver "silver compass" take',
        'promise Jordan Reed Ren Carver "bring back the brass lantern"',
        'fact "spare key" material "bone"',
        "rel Jordan Reed Ren Carver trusts",
    )
    assert planted["applied"] >= 3, planted
    restated = _ledger(
        'item Ren Carver "silver compass" take',
        'promise Jordan Reed Ren Carver "bring back the brass lantern"',
        'fact "spare key" material "bone"',
        "rel Jordan Reed Ren Carver trusts",
    )
    ctx["_turn_user_input"] = RAIN
    ctx["_turn_narration"] = "Rain ticks on the glass."
    prepared = prepare_repaired_ledger({}, restated, ctx)
    assert prepared is not None
    assert prepared.get("closed") is True
    assert prepared.get("explicit_none") is True
    assert prepared.get("rows") == []
    assert format_closed_ledger(prepared) == "<ledger>\nnone\n</ledger>"
    assert accept_repaired_ledger({}, restated, ctx) is True


def test_mixed_repair_keeps_only_the_new_row(fresh_db):
    ctx = _plant_ctx()
    planted = _commit_closed(
        ctx,
        "Ren, take this silver compass. I will bring back the brass lantern. "
        "Turns out the spare key is bone. I trust you with this.",
        "Ren Carver takes the silver compass. The spare key is bone.",
        'item Ren Carver "silver compass" take',
        'promise Jordan Reed Ren Carver "bring back the brass lantern"',
        'fact "spare key" material "bone"',
        "rel Jordan Reed Ren Carver trusts",
    )
    assert planted["applied"] >= 3, planted
    mixed = _ledger(
        'item Ren Carver "silver compass" take',
        'promise Jordan Reed Ren Carver "bring back the brass lantern"',
        'fact "spare key" material "bone"',
        "rel Jordan Reed Ren Carver trusts",
        "rel Ren Carver Jordan Reed trusts",
    )
    prepared = prepare_repaired_ledger({}, mixed, ctx)
    assert prepared is not None
    assert prepared.get("explicit_none") is False
    lines = [format_closed_ledger(prepared)]
    assert 'rel Ren Carver Jordan Reed trusts' in lines[0]
    assert 'item Ren Carver "silver compass" take' not in lines[0]
    assert "bring back the brass lantern" not in lines[0]
    assert accept_repaired_ledger({}, mixed, ctx) is True


def test_quiet_missing_close_can_still_repair_to_none(fresh_db):
    ctx = _plant_ctx()
    record_ledger_promise(
        ctx,
        who="Jordan Reed",
        other="Ren Carver",
        what="bring back the brass lantern",
        status="open",
    )
    none = _ledger("none")
    assert none["explicit_none"] is True
    assert accept_repaired_ledger({}, none, ctx) is True
    assert ledger_repair_reason({}, RAIN, roster=ROSTER) == "absent"


def test_wrap_narration_still_omits_ledger():
    body = wrap_narration("Ren Carver turns toward the window and waits for a while.")
    assert "<ledger" not in body.lower()
    closed, *_rest = stub_narrator_return("Kesh swings her spear.")
    assert "<ledger>\nnone\n</ledger>" in closed


def test_repair_drops_a_character_fact_this_beat_never_said(fresh_db):
    ctx = _plant_ctx()
    ctx["_turn_user_input"] = RAIN
    ctx["_turn_narration"] = "Rain ticks on the glass."
    invented = _ledger(
        'fact Ren Carver job "locksmith"',
        'fact Ren Carver home "the east loft"',
    )
    prepared = prepare_repaired_ledger({}, invented, ctx)
    assert prepared is not None
    assert prepared.get("explicit_none") is True
    assert prepared.get("rows") == []


def test_repair_keeps_a_character_fact_this_beat_said(fresh_db):
    ctx = _plant_ctx()
    ctx["_turn_user_input"] = "Ren, what did you do before this?"
    ctx["_turn_narration"] = "Ren Carver says she counted cargo for a dockside shipping house."
    spoken = _ledger('fact Ren Carver job "counted cargo"')
    prepared = prepare_repaired_ledger({}, spoken, ctx)
    assert prepared is not None
    assert prepared.get("explicit_none") is False
    assert 'fact Ren Carver job "counted cargo"' in format_closed_ledger(prepared)


def test_repair_prompt_asks_only_for_the_ledger():
    system, prompt = repair_prompt(
        user_input=GIFT,
        narration="Ren Carver takes the compass.",
        roster=ROSTER,
        ledger=_ledger('item Ren Carver "silver compass" take'),
    )
    assert "only one closed <ledger>" in system
    assert "silver compass" in prompt
    assert 'item Ren Carver "silver compass" take' in prompt
    assert "job" in prompt and "home" in prompt
    assert "locksmith" not in prompt and "east loft" not in prompt
    assert "Do not" not in system and "Do not" not in prompt
