"""Narrator <ledger> tail: peel, apply, and Analyst callback gate."""

from engine.narration_panels.ledger_commit import commit_narrator_ledger
from engine.narration_panels.ledger_coverage import (
    ledger_needs_analyst,
    line_clues,
    unrecorded_sentences,
)
from engine.narration_panels.ledger_tail import (
    format_closed_ledger,
    ledger_analyst_gate,
    peel_ledger_tail,
)
from engine.pipeline.narration import _strip_auxiliary_narrator_tags


def _quiet_memory(monkeypatch):
    monkeypatch.setattr("engine.memory_store.world_id_from_context", lambda ctx: "test-world")
    monkeypatch.setattr(
        "engine.memory_store.get_entity_id_by_name",
        lambda name, **k: {"Mara": 1, "Jon": 2}.get(name),
    )
    monkeypatch.setattr("engine.memory_store.get_non_character_entities", lambda **k: {})
    monkeypatch.setattr(
        "engine.memory_store.resolve_entity_attributes_for_context",
        lambda ids, ctx: {},
    )
    monkeypatch.setattr("engine.memory_store.get_active_relations", lambda *a, **k: [])


def _cast():
    return {"characters": [{"name": "Mara"}, {"name": "Jon"}], "turn_count": 4}


_ROSTER = [{"name": "Jordan Reed"}, {"name": "Ren Carver"}]


def test_rel_matches_roster_names_and_drops_trailing_words():
    raw = (
        "She nods.\n"
        "<ledger>\n"
        "rel Jordan Reed Ren Carver trusts with apartment key\n"
        "</ledger>"
    )
    prose, ledger = peel_ledger_tail(raw, roster=_ROSTER)
    assert prose == "She nods."
    assert ledger["closed"] is True
    assert ledger["rejected_form"] == 0
    assert ledger["rows"] == [{
        "kind": "rel",
        "subject": "Jordan Reed",
        "object": "Ren Carver",
        "predicate": "trusts",
    }]
    assert "apartment" not in str(ledger)
    assert ledger_analyst_gate(ledger, "") == "suppress"


def test_item_matches_roster_name_and_one_catalog_token():
    raw = "<ledger>\nitem Ren Carver lantern take\n</ledger>"
    _, ledger = peel_ledger_tail(raw, roster=_ROSTER)
    assert ledger["closed"] is True
    assert ledger["rejected_form"] == 0
    assert ledger["rows"] == [{
        "kind": "item",
        "entity": "Ren Carver",
        "item_id": "lantern",
        "op": "take",
    }]
    assert ledger_analyst_gate(ledger, "") == "suppress"


def test_digit_only_item_id_is_rejected():
    raw = "<ledger>\nitem Ren Carver 12345 take\n</ledger>"
    _, ledger = peel_ledger_tail(raw, roster=_ROSTER)
    assert ledger["closed"] is False
    assert ledger["rows"] == []
    assert ledger["rejected_form"] == 1


def test_fact_alias_line_parses():
    raw = '<ledger>\nfact "sister gift" alias "the gift"\n</ledger>'
    _, ledger = peel_ledger_tail(raw, roster=_ROSTER)
    assert ledger["closed"] is True
    assert ledger["rejected_form"] == 0
    assert ledger["rows"] == [{
        "kind": "fact",
        "subject": "sister gift",
        "topic": "alias",
        "value": "the gift",
        "character": False,
    }]
    from engine.narration_panels.ledger_tail import ledger_changes

    changes = ledger_changes(ledger["rows"])
    assert changes[0]["attribute"] == "alias.gift"
    assert changes[0]["new_value"] == "the gift"


def test_character_alias_line_writes_alias_key():
    raw = '<ledger>\nfact Ren Carver alias "the locksmith"\n</ledger>'
    _, ledger = peel_ledger_tail(raw, roster=_ROSTER)
    assert ledger["closed"] is True
    assert ledger["rows"] == [{
        "kind": "fact",
        "subject": "Ren Carver",
        "topic": "alias",
        "value": "the locksmith",
        "character": True,
    }]
    from engine.narration_panels.ledger_tail import ledger_changes

    changes = ledger_changes(ledger["rows"])
    assert changes[0]["attribute"] == "alias.locksmith"
    assert changes[0]["new_value"] == "the locksmith"
    assert changes[0]["entity"] == "Ren Carver"


def test_item_phrase_is_not_a_catalog_id():
    raw = "<ledger>\nitem Ren Carver apartment key take\n</ledger>"
    _, ledger = peel_ledger_tail(raw, roster=_ROSTER)
    assert ledger["closed"] is False
    assert ledger["force_callback"] is True
    assert ledger["rows"] == []
    assert ledger["rejected_form"] == 1
    assert "apartment" not in str(ledger)


def test_rel_without_roster_names_stays_illegal():
    raw = "<ledger>\nrel Jordan Reed Ren Carver trusts with apartment key\n</ledger>"
    _, ledger = peel_ledger_tail(raw, roster=[{"name": "Mara"}])
    assert ledger["closed"] is False
    assert ledger["force_callback"] is True
    assert ledger["rows"] == []
    assert "apartment" not in str(ledger)


def test_peel_parses_grammar_and_hides_the_block():
    raw = (
        'She sets it down.\n'
        '<ledger>\n'
        'REL  "Mara"   Jon   trusts\n'
        'item Mara lantern take\n'
        '</ledger>'
    )
    prose, ledger = peel_ledger_tail(raw)
    assert "<ledger" not in prose.lower()
    assert "trusts" not in prose
    assert "lantern" not in prose
    assert ledger["closed"] is True
    assert ledger["rows"][0] == {
        "kind": "rel",
        "subject": "Mara",
        "object": "Jon",
        "predicate": "trusts",
    }
    assert ledger["rows"][1]["op"] == "take"
    assert ledger_analyst_gate(ledger, "") == "suppress"
    visible = _strip_auxiliary_narrator_tags(raw)
    assert "<ledger" not in visible.lower()
    assert "trusts" not in visible


def test_malformed_line_is_wiped_and_mixed_block_keeps_legal_rows():
    raw = (
        "She nods.\n"
        "<ledger>\n"
        "They became friends forever.\n"
        "rel Mara Jon trusts\n"
        "</ledger>"
    )
    prose, ledger = peel_ledger_tail(raw)
    assert prose == "She nods."
    assert "became" not in prose
    assert "friends" not in prose
    assert ledger["rejected_form"] == 1
    assert ledger["closed"] is True
    assert "They became" not in str(ledger)
    assert ledger_analyst_gate(ledger, "stable_turn") == "suppress"


def test_bad_block_forces_callback_and_missing_block_keeps_today():
    prose, bad = peel_ledger_tail("She nods.\n<ledger>\nThey became friends.\n</ledger>")
    assert prose == "She nods."
    assert "became" not in prose
    assert bad["closed"] is False
    assert bad["force_callback"] is True
    assert bad["rows"] == []
    assert ledger_analyst_gate(bad, "stable_turn") == "force"
    assert ledger_analyst_gate(bad, "ledger_frozen") == "keep"
    assert ledger_analyst_gate(bad, "command_mode") == "keep"

    prose, missing = peel_ledger_tail("She nods.")
    assert prose == "She nods."
    assert missing["closed"] is False
    assert missing["force_callback"] is False
    assert ledger_analyst_gate(missing, "stable_turn") == "keep"

    _, cut = peel_ledger_tail("She nods.\n<ledger>\nrel Mara Jon trusts")
    assert cut["force_callback"] is True
    assert cut["rows"] == []
    assert "trusts" not in peel_ledger_tail("She nods.\n<ledger>\nrel Mara Jon trusts")[0]


def test_empty_and_none_are_closed():
    _, empty = peel_ledger_tail("She nods.\n<ledger>\n</ledger>")
    assert empty["closed"] is True
    assert empty["explicit_none"] is True
    assert ledger_analyst_gate(empty, "") == "suppress"
    _, none = peel_ledger_tail("<ledger>\nnone\n</ledger>")
    assert none["explicit_none"] is True
    assert ledger_analyst_gate(none, "") == "suppress"
    assert format_closed_ledger(none) == "<ledger>\nnone\n</ledger>"
    assert format_closed_ledger({"closed": False, "rows": []}) == ""


def test_legal_rel_applies_and_does_not_ask_for_analyst(monkeypatch):
    _quiet_memory(monkeypatch)
    applied = {}

    def fake_apply(changes, context, **kwargs):
        applied["changes"] = changes
        return {}

    monkeypatch.setattr("engine.ese_apply.apply_ese_ops", fake_apply)
    _, ledger = peel_ledger_tail("She nods.\n<ledger>\nrel Mara Jon trusts\n</ledger>")
    ctx = _cast()
    ctx["_turn_narration"] = "Mara trusts Jon."
    summary = commit_narrator_ledger(ctx, ledger)
    assert summary["status"] == "applied"
    assert applied["changes"][0]["type"] == "relation"
    assert applied["changes"][0]["predicate"] == "trusts"
    assert ledger_analyst_gate(ledger, "") == "suppress"


def test_ledger_rel_commits_without_prose_echo(monkeypatch):
    """A narrator <ledger> bond is asserted; it does not need the prose to say trusts."""
    _quiet_memory(monkeypatch)
    called = {"n": 0}

    def fake_apply(*args, **kwargs):
        called["n"] += 1
        return {}

    monkeypatch.setattr("engine.ese_apply.apply_ese_ops", fake_apply)
    _, ledger = peel_ledger_tail("She nods.\n<ledger>\nrel Mara Jon trusts\n</ledger>")
    ctx = _cast()
    ctx["_turn_narration"] = "She nods."
    summary = commit_narrator_ledger(ctx, ledger)
    assert summary["status"] == "applied"
    assert called["n"] == 1
    assert ledger_analyst_gate(ledger, "") == "suppress"


def test_item_without_narration_is_dropped_and_a_named_item_applies(monkeypatch):
    _quiet_memory(monkeypatch)
    monkeypatch.setattr(
        "engine.narration_panels.ledger_commit._resolved_item_id",
        lambda context, token: "lantern" if str(token).lower() == "lantern" else "",
    )
    calls = []

    def fake_apply(changes, context, **kwargs):
        calls.append([dict(row) for row in changes])
        return {}

    monkeypatch.setattr("engine.ese_apply.apply_ese_ops", fake_apply)
    _, ledger = peel_ledger_tail("<ledger>\nitem Mara lantern take\n</ledger>")
    quiet = _cast()
    quiet["_turn_narration"] = "She nods."
    dropped = commit_narrator_ledger(quiet, ledger)
    assert dropped["status"] == "dropped"
    assert calls == []

    named = _cast()
    named["_turn_narration"] = "Mara takes the lantern off the hook."
    applied = commit_narrator_ledger(named, ledger)
    assert applied["status"] == "applied"
    assert calls[0][0]["attribute"] == "inventory.lantern"
    assert calls[0][0]["new_value"] is True


def test_ledger_does_not_auto_clean_a_low_confidence_relation(monkeypatch):
    _quiet_memory(monkeypatch)
    from engine.narration_panels.ledger_tail import ledger_changes as real_changes

    def low(rows):
        changes = real_changes(rows)
        for row in changes:
            row["confidence"] = 0.7
        return changes

    monkeypatch.setattr("engine.narration_panels.ledger_commit.ledger_changes", low)
    called = {"n": 0}

    def fake_apply(*args, **kwargs):
        called["n"] += 1
        return {}

    monkeypatch.setattr("engine.ese_apply.apply_ese_ops", fake_apply)
    _, ledger = peel_ledger_tail("<ledger>\nrel Mara Jon trusts\n</ledger>")
    ctx = _cast()
    ctx["_turn_narration"] = "Mara trusts Jon."
    summary = commit_narrator_ledger(ctx, ledger)
    # Ledger-asserted relations stay clean even if confidence is patched down.
    assert summary["status"] == "applied"
    assert called["n"] == 1


def test_unknown_item_is_dropped_without_analyst(monkeypatch):
    _quiet_memory(monkeypatch)
    called = {"n": 0}

    def fake_apply(*args, **kwargs):
        called["n"] += 1
        return {}

    monkeypatch.setattr("engine.ese_apply.apply_ese_ops", fake_apply)
    _, ledger = peel_ledger_tail(
        "<ledger>\nitem Mara not_a_real_item take\n</ledger>"
    )
    summary = commit_narrator_ledger(_cast(), ledger)
    assert ledger["closed"] is True
    assert summary["status"] == "dropped"
    assert summary["refused"] >= 1
    assert called["n"] == 0
    assert "not_a_real_item" not in str(summary)
    assert ledger_analyst_gate(ledger, "") == "suppress"


def test_regen_take_replaces_the_previous_tail(monkeypatch):
    _quiet_memory(monkeypatch)
    calls = []

    def fake_apply(changes, context, **kwargs):
        calls.append([dict(row) for row in changes])
        return {}

    monkeypatch.setattr("engine.ese_apply.apply_ese_ops", fake_apply)
    _, first = peel_ledger_tail("<ledger>\nrel Mara Jon trusts\n</ledger>")
    earned = _cast()
    earned["_turn_narration"] = "Mara trusts Jon."
    assert commit_narrator_ledger(earned, first)["status"] == "applied"
    # A regenerate seeds from the pre-turn context after the old take is purged.
    # The new completion's tail is the only proposal.
    _, second = peel_ledger_tail("<ledger>\nnone\n</ledger>")
    summary = commit_narrator_ledger(_cast(), second)
    assert summary["status"] == "none"
    assert len(calls) == 1
    assert calls[0][0]["predicate"] == "trusts"


def test_closed_ledger_does_not_call_the_analyst_for_an_uncovered_cue():
    ledger = {"closed": True}
    clues = line_clues([{"type": "relation", "predicate": "wary"}], [], ["Mara", "Jon"])
    missed = unrecorded_sentences("Mara trusts Jon.", "Rain falls.", clues)
    assert missed == ["Mara trusts Jon."]
    assert ledger_needs_analyst(ledger, signal="material_cue", missed=missed) is False


def test_closed_ledger_reopens_when_a_prop_was_not_bound():
    from engine.narration_panels.ledger_coverage import ledger_bound_prop, prop_bind_cue

    ledger = {"closed": True}
    assert prop_bind_cue("Ren, take this. This silver compass is a gift from my sister.", "")
    assert ledger_needs_analyst(
        ledger, signal="material_cue", missed=[], prop_unbound=True
    ) is True
    assert ledger_bound_prop([{"attribute": "alias.gift"}]) is True
    assert ledger_bound_prop([{"attribute": "inventory.sister_gift"}]) is False
    assert ledger_needs_analyst(
        ledger, signal="material_cue", missed=[], prop_unbound=False
    ) is False


def test_none_without_a_cue_does_not_call_the_analyst():
    ledger = {"closed": True, "explicit_none": True, "rows": []}
    missed = unrecorded_sentences("I wait.", "Rain ticks on the glass.", [])
    assert ledger_needs_analyst(ledger, signal="stable_turn", missed=missed) is False


def test_combat_calls_the_analyst_even_with_every_sentence_recorded():
    ledger = {"closed": True}
    assert ledger_needs_analyst(ledger, signal="combat_mode", missed=[]) is True


def test_unresolved_fear_becomes_knowledge_and_a_retarget_is_refused():
    from engine.analyst.validate_ops import ValidateCtx, _validate_relation

    def _ctx(ext, user=""):
        return ValidateCtx(
            ext=ext,
            idx=0,
            results=[],
            context={"_turn_user_input": user},
            persist_changes=False,
            dm_firewall=None,
            world_id="w",
            agenda_allowlist=set(),
            char_entities={1: "Jordan Reed", 2: "Ren Carver"},
            session_id=None,
            turn_number=1,
            turn_witnesses=[],
            validation_status_for=lambda _idx, _ext: "clean",
            message="",
            target_entities={1: "Jordan Reed", 2: "Ren Carver"},
            db_state={"Jordan Reed": {}},
            place_names=set(),
            resolve_offcast_arrival_location=lambda *args, **kwargs: None,
        )

    outsider = {
        "type": "relation",
        "subject": "Jordan Reed",
        "predicate": "fears",
        "object": "landlord",
        "confidence": 0.9,
    }
    ctx = _ctx(outsider)
    _validate_relation(ctx)
    assert outsider["attribute"] == "knowledge.fear"
    assert outsider["new_value"] == "landlord"
    assert outsider["committed"] is True

    retarget = {
        "type": "relation",
        "subject": "Jordan Reed",
        "predicate": "fears",
        "object": "Ren Carver",
        "confidence": 0.9,
    }
    refused = _ctx(retarget, user="I am afraid of the landlord, not of her.")
    _validate_relation(refused)
    assert retarget["committed"] is False
    assert retarget["flag"] == "relation_retarget"
    from engine.analyst.validate_ops import outsider_bond_notes

    assert outsider_bond_notes(
        "I am afraid of the landlord, not of her.",
        ["Jordan Reed", "Ren Carver"],
    ) == [("fear", "the landlord")]

    held = {
        "type": "relation",
        "subject": "Ren Carver",
        "predicate": "holds",
        "object": "Jordan Reed",
        "confidence": 0.9,
    }
    pocket = _ctx(held)
    _validate_relation(pocket)
    assert held["committed"] is False
    assert held["flag"] == "holds_is_pocket"


def test_prose_fallback_rolls_back_a_ledger_peeled_from_the_failed_parse():
    import asyncio
    from unittest.mock import AsyncMock, MagicMock

    from engine.pipeline.turn import TurnContextState
    from engine.pipeline.turn_narration_stage import NarrationStages

    long_ok = (
        "Ren finishes the stall count and nods at Mira. The Crossing Gate settles into a "
        "low murmur of traders while Kesh checks the toll ledger and stamps the last chit. "
        "Ash drifts over the booths; the crowd breathes; the night feels "
        "wide open beyond the wall."
    )
    raw = f"{long_ok}\n<ledger>\nrel Mara Jon trusts\n</ledger>"
    tc = TurnContextState(
        user_input="hello",
        context={
            "characters": [{"name": "Mara"}, {"name": "Jon"}],
            "turn_count": 1,
            "session_prefs": {"narration_verbosity": "normal"},
        },
        diagnostics={},
    )
    tc.response = raw
    host = MagicMock()
    host.tc = tc
    host.stream_events = None
    stage = NarrationStages.__new__(NarrationStages)
    stage.__dict__.update(host.__dict__)
    stage._emit_stream_event = AsyncMock()

    async def fake_llm(_prompt, _system, _kw):
        tc.response = raw
        stage._adopt_tagged_prose(raw)
        return raw, ""

    stage._narrator_llm_call = fake_llm
    from unittest.mock import patch

    with patch(
        "engine.narration_quality.narration_turn_acceptance",
        return_value=(False, "tagged_format_unparsed"),
    ):
        accepted, reason = asyncio.run(
            stage._narrator_with_quality_gate("prompt", "sys", {}, 8192)
        )
    assert accepted is True
    assert reason == ""
    assert tc.diagnostics.get("narration_display_fallback") == "prose"
    assert "Ren finishes the stall" in tc.final_output
    ledger = tc.context.get("_narrator_ledger") or {}
    assert ledger.get("rows") == []
    assert ledger.get("closed") is False
    assert tc.diagnostics.get("ledger_display_rollback") == "prose_fallback"


def test_prose_fallback_shows_the_stripped_beat_not_the_conflicting_tail():
    import asyncio
    from unittest.mock import AsyncMock, MagicMock, patch

    from engine.pipeline.turn import TurnContextState
    from engine.pipeline.turn_narration_stage import NarrationStages

    kept = (
        "Ren finishes the stall count and nods at Mira. The Crossing Gate settles into a "
        "low murmur of traders while the scale stays on the crate."
    )
    raw = (
        "<scene_update>Ember Market</scene_update>\n"
        f"{kept}\n"
        "<scene_update>Crossing Gate</scene_update>\n"
        "At the gate, Guild Officer Kesh came up the lane with the ledger."
    )
    tc = TurnContextState(
        user_input="hello",
        context={
            "characters": [{"name": "Ren Carver"}],
            "turn_count": 1,
            "scene": "Home",
            "session_prefs": {"narration_verbosity": "normal"},
        },
        diagnostics={},
    )
    tc.response = raw
    host = MagicMock()
    host.tc = tc
    host.stream_events = None
    stage = NarrationStages.__new__(NarrationStages)
    stage.__dict__.update(host.__dict__)
    stage._emit_stream_event = AsyncMock()

    async def fake_llm(_prompt, _system, _kw):
        tc.response = raw
        stage._adopt_tagged_prose(raw)
        return raw, ""

    stage._narrator_llm_call = fake_llm
    with patch(
        "engine.narration_quality.narration_turn_acceptance",
        return_value=(False, "tagged_format_unparsed"),
    ):
        accepted, reason = asyncio.run(
            stage._narrator_with_quality_gate("prompt", "sys", {}, 8192)
        )
    assert accepted is True
    assert reason == ""
    assert "finishes the stall" in tc.final_output
    assert "came up the lane" not in tc.final_output
    assert "Guild Officer Kesh" not in tc.final_output


def test_committed_trust_covers_a_trust_cue_and_not_an_item():
    clues = line_clues([{"type": "relation", "predicate": "trusts"}], [], ["Mara", "Jon"])
    said = "<Mara>I trust you, Jon.</> \"She handed him the lantern.\""
    assert unrecorded_sentences("", said, clues) == ["She handed him the lantern."]


SCENE = (
    "Rain came down on the sacks in flat gray sheets.\n\n<Ren Carver>Six chits, if the load pays.</Ren Carver>\n\n"
    "He flicked the scale on the rail with two fingers.\n\n<ledger>\nnone\n</ledger>"
)


def test_a_model_that_starts_over_shows_the_scene_once():
    roster = [{"name": "Ren Carver"}]
    once, _ = peel_ledger_tail(SCENE, roster=roster)
    for raw in (SCENE + "<scene_update>Gate</scene_update>\n" + SCENE * 3, SCENE + "\n" + SCENE[:90]):
        prose, ledger = peel_ledger_tail(raw, roster=roster)
        assert prose == once and ledger["closed"] is True


def test_a_scene_that_goes_on_after_an_early_ledger_is_kept():
    prose, _ = peel_ledger_tail(SCENE + "\n\nThen the bell rang, and the whole queue turned to look at the gate.", roster=[{"name": "Ren Carver"}])
    assert "Six chits" in prose and "the bell rang" in prose


def test_the_time_it_has_become():
    from engine.narration_panels.ledger_tail import format_closed_ledger, ledger_changes, peel_ledger_tail

    def rows(*lines):
        return peel_ledger_tail("Prose.\n<ledger>\n" + "\n".join(lines) + "\n</ledger>", [{"name": "Ren Carver"}])[1]

    assert rows("time evening")["rows"] == [{"kind": "time", "band": "evening", "days": 0}]
    assert rows('time "late night" 3 days')["rows"] == [{"kind": "time", "band": "late_night", "days": 3}]
    assert rows("time Morning +1")["rows"] == [{"kind": "time", "band": "morning", "days": 1}]
    for wrong in ("time", "time soon", "time 14:00", "time evening and rain"):
        assert rows(wrong)["rejected_form"] == 1, wrong
    change = ledger_changes(rows("time dusk")["rows"])[0]
    assert (change["type"], change["band"], change["day_delta"]) == ("time_skip", "dusk", 0)
    # Replayed in <history>, the next reply would copy it.
    assert format_closed_ledger(rows("time evening")) == "<ledger>\nnone\n</ledger>"
