"""Correcting a memory through the running app."""

from __future__ import annotations

import sqlite3


def _seed_note(app, turn: int, text: str) -> tuple[int, int]:
    db = sqlite3.connect(next(app.data.rglob("engine.db")))
    with db:
        rows = db.execute("SELECT turn_number, id FROM events WHERE type = 'turn'").fetchall()
        assert turn in dict(rows), rows
        event = dict(rows)[turn]
        note = db.execute(
            "INSERT INTO event_notes (event_id, content, embedding, model, about) VALUES (?, ?, X'', '', 'Ren Carver')",
            (event, text),
        ).lastrowid
    db.close()
    return note, event


def test_a_memory_is_corrected_forgotten_and_kept_over_a_restart(app):
    app.play_world()
    for line in ("I count the carts.", "I wait by the gate."):
        app.turn(line)
        app.settle()
    note, event = _seed_note(app, 2, "Ren Carver was born in Vell.")
    path = f"/memory/remembered?notes={note},999999&scenes={event}"
    assert app.get(path) == {
        "notes": {str(note): {"text": "Ren Carver was born in Vell.", "edited": False}},
        "scenes": {str(event): {"forgotten": False}},
    }
    app._ok(app.http.put(f"/memory/notes/{note}", json={"text": "Ren Carver was born in Orrin."}))
    app._ok(app.http.put(f"/memory/scenes/{event}", json={"forgotten": True}))
    assert app.http.put("/memory/notes/999999", json={"text": "x"}).status_code == 404
    sid = app.post("/save")["session_id"]
    app.restart()
    app.post("/load", {"session_id": sid})
    assert app.get(path) == {
        "notes": {str(note): {"text": "Ren Carver was born in Orrin.", "edited": True}},
        "scenes": {str(event): {"forgotten": True}},
    }


def test_a_reply_is_checked_on_request(app):
    app.play_world()
    for line in ("I count the carts.", "I wait by the gate."):
        app.turn(line)
        app.settle()
    assert app.post("/memory/check", {"turn": 2}) == {"checked": 0, "clashes": []}
    note, _event = _seed_note(app, 2, "Ren Carver was born in Vell.")
    assert app.post("/memory/check", {"turn": 3}) == {"checked": 1, "clashes": []}
    assert app.http.post("/memory/check", json={"turn": 40}).status_code == 404
