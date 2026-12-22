"""Ledger-callback analyst promises: grounded, callback-only, same store."""

from __future__ import annotations

import json
from types import SimpleNamespace

from engine.analyst import execute_analyst_pipeline, parse_analyst_extraction
from engine.director.promises import record_ledger_promise, session_commitments_list
from engine.memory.identity import ensure_memory_event_id
from engine.memory_store import create_entity, get_entity_id_by_name

WORLD = "callback-promise-world"
ROSTER = ["Jordan Reed", "Ren Carver"]
DOOR = "keep the door locked while I am gone"


def _ctx() -> dict:
    ctx = {
        "memory_session_id": "callback-promise-save",
        "world_name": WORLD,
        "state_manager": SimpleNamespace(world_name=WORLD, items_catalog={}),
        "turn_count": 5,
        "systems": {"analyst": True, "inventory": True},
        "user_character": "Jordan Reed",
        "_dpr_mode": "social",
        "characters": [
            {
                "name": n,
                "state": {"inventory": []},
                **({"is_player": True, "type": "persona"} if n == "Jordan Reed" else {}),
            }
            for n in ROSTER
        ],
        "_turn_user_input": "I trust you with this. Keep the door locked while I am gone.",
        "_turn_narration": "Ren Carver nods. He will keep the door locked while Jordan is gone.",
    }
    for name in ROSTER:
        if not get_entity_id_by_name(name, world_id=WORLD):
            create_entity(name, "character", world_id=WORLD)
    ensure_memory_event_id(ctx)
    return ctx


def _ask(payload: str):
    def ask_fn(prompt, system="", **kw):
        if "Extract durable" in str(prompt or ""):
            return payload, 0, 0, ""
        return '{"validations":[]}', 0, 0, ""

    return ask_fn


def _proposal(what: str = DOOR, status: str = "open") -> str:
    return json.dumps(
        {
            "changes": [
                {
                    "type": "promise",
                    "who": "Ren Carver",
                    "with": "Jordan Reed",
                    "what": what,
                    "status": status,
                    "confidence": 1.0,
                }
            ]
        }
    )


def test_callback_records_a_spoken_grounded_promise(fresh_db):
    ctx = _ctx()
    ctx["_ledger_callback"] = "absent"
    parsed = parse_analyst_extraction(
        _proposal(),
        known_entities=ROSTER,
        social_mode=True,
        context=ctx,
    )
    assert parsed and parsed[0]["type"] == "promise"
    out = execute_analyst_pipeline(
        "Keep the door locked while I am gone.",
        ctx,
        _ask(_proposal()),
        persist_changes=False,
    )
    assert out["status"] == "success"
    assert (out.get("callback_promises") or {}).get("recorded") == 1
    rows = session_commitments_list(ctx)
    assert [(r["who"], r["with"], r["what"], r["status"]) for r in rows] == [
        ("Ren Carver", "Jordan Reed", DOOR, "open")
    ]


def test_ordinary_analyst_turn_does_not_record_a_promise(fresh_db):
    ctx = _ctx()
    parsed = parse_analyst_extraction(
        _proposal(),
        known_entities=ROSTER,
        social_mode=True,
        context=ctx,
    )
    assert parsed == []
    out = execute_analyst_pipeline(
        "Keep the door locked while I am gone.",
        ctx,
        _ask(_proposal()),
        persist_changes=False,
    )
    assert session_commitments_list(ctx) == []
    assert int((out.get("callback_promises") or {}).get("recorded") or 0) == 0


def test_callback_refuses_wording_this_beat_did_not_speak(fresh_db):
    ctx = _ctx()
    ctx["_ledger_callback"] = "cut"
    out = execute_analyst_pipeline(
        "Keep the door locked while I am gone.",
        ctx,
        _ask(_proposal("marry him in spring")),
        persist_changes=False,
    )
    assert session_commitments_list(ctx) == []
    assert (out.get("callback_promises") or {}).get("refused") == 1
    assert (out.get("callback_promises") or {}).get("recorded") == 0


def test_callback_can_close_an_open_promise_as_kept(fresh_db):
    ctx = _ctx()
    record_ledger_promise(
        ctx,
        who="Ren Carver",
        other="Jordan Reed",
        what=DOOR,
        status="open",
    )
    ctx["_ledger_callback"] = "partial"
    ctx["_turn_user_input"] = "You kept the door locked."
    ctx["_turn_narration"] = "Ren Carver kept the door locked while Jordan was gone."
    out = execute_analyst_pipeline(
        "You kept the door locked.",
        ctx,
        _ask(_proposal(DOOR, "kept")),
        persist_changes=False,
    )
    assert (out.get("callback_promises") or {}).get("recorded") == 1
    assert session_commitments_list(ctx)[0]["status"] == "kept"
