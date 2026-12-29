from engine.context.runtime import (
    commit_pending_turn_to_history,
    save_session,
    set_pending_turn,
)


def _minimal_ctx(**overrides):
    ctx = {
        "scene": "kitchen",
        "history": [],
        "max_his_size": 10,
        "turn_count": 1,
        "characters": [{"name": "Ren", "state": {}}],
        "user_character": "Jordan",
        "systems": {"techniques": False, "inventory": False},
        "rp_style": "balanced",
        "state_manager": type("SM", (), {"config": {"system_runtime": {}}})(),
        "token_economy": {},
        "important": [],
        "world_state": "",
        "global_inventory": [],
    }
    ctx.update(overrides)
    return ctx


def test_pending_turn_not_in_history_until_commit():
    ctx = _minimal_ctx()
    set_pending_turn(ctx, "Go to Crossing Gate.", "Ren shrugs.")
    assert ctx.get("_pending_turn")
    assert not ctx.get("history")

    committed = commit_pending_turn_to_history(ctx)
    assert committed is True
    assert ctx.get("_pending_turn") is None
    assert ctx["history"] == [
        {"role": "player", "content": "Go to Crossing Gate."},
        {"role": "narrator", "content": "Ren shrugs."},
    ]


def test_pending_turn_survives_save_session(tmp_path, monkeypatch):
    monkeypatch.setattr("engine.session_store.DB_PATH", tmp_path / "engine.db")
    monkeypatch.setattr("engine.session_store._schema_ready", False)

    ctx = _minimal_ctx()
    ctx["_last_retrieval_debug"] = {"hits": 9}
    ctx["system"] = "compiled system prompt that must not persist"
    set_pending_turn(ctx, "Open the sealed door.", "The door yields.")

    sid = save_session(ctx, session_id="pending_save_1", label="Test")
    from engine.context.runtime import load_session

    loaded = load_session(sid)
    restored = loaded.get("context") or {}
    assert restored.get("_pending_turn")["narration"] == "The door yields."
    assert restored.get("_pending_turn")["user_input"] == "Open the sealed door."
    assert "_last_retrieval_debug" not in restored
    assert "system" not in restored
    assert restored.get("scene") == "kitchen"


def _edit(ctx, turn, log):
    from engine.context.session_lifecycle import edit_remembered_turn

    edit_remembered_turn(
        ctx, turn, old_narration=log[turn - 1]["text"], narration="Edited.",
        old_user_input=log[turn - 1]["user_input"], turn_log=log,
    )


def test_an_edit_reaches_only_the_history_row_of_that_turn():
    log = [{"turn": n, "user_input": "I wait.", "text": f"Ren: \"Again.\"\n\nBell {n}."} for n in (1, 2, 3)]
    rows = [
        row for n in (1, 2, 3) for row in (
            {"role": "player", "content": "I wait."},
            {"role": "narrator", "content": f"<Ren>Again.</> Bell {n}.\n<ledger>\nnone\n</ledger>"},
        )
    ]
    ctx = _minimal_ctx(history=[dict(r) for r in rows], systems={"memory": False})
    _edit(ctx, 2, log)
    assert [r["content"] for r in ctx["history"]][3] == "Edited."
    assert [r for i, r in enumerate(ctx["history"]) if i != 3] == [r for i, r in enumerate(rows) if i != 3]

    trimmed = _minimal_ctx(history=[dict(r) for r in rows[2:]], systems={"memory": False})
    _edit(trimmed, 1, log)
    assert trimmed["history"] == rows[2:], "turn 1 is no longer there"

    odd = [*rows[:4], {"role": "narrator", "content": "Something else."}, *rows[4:]]
    unsure = _minimal_ctx(history=[dict(r) for r in odd], systems={"memory": False})
    _edit(unsure, 2, log)
    assert unsure["history"] == odd
