"""A damaged or lost stories file: the app starts, says so, and brings the stories back."""

from __future__ import annotations

import pytest

from tests.helpers.mock_model import beat


def _play(app):
    app.play_world()
    app.mock.narrate = lambda _p: beat("Rain drums on the gate while Ren counts the last coins of the night. " * 4)
    assert app.turn("I greet Ren.")["turn_count"] == 2
    sid = app.settle()["session_id"]
    app.post("/backups")
    return sid


def _ids(app):
    return {row["session_id"] for row in app.get("/sessions")["sessions"]}


@pytest.mark.parametrize("harm", ["damaged", "missing"])
def test_the_stories_come_back(app, harm):
    sid = _play(app)
    app.stop()
    db = app.data / "saves" / "engine.db"
    for tail in ("-wal", "-shm"):
        (app.data / "saves" / f"engine.db{tail}").unlink(missing_ok=True)
    db.write_bytes(b"\x13" * db.stat().st_size) if harm == "damaged" else db.unlink()
    app.start()
    seen = app.get("/backups")
    assert seen["problem"] == harm
    good = next(row for row in seen["backups"] if row["stories"])
    app.post("/backups/restore", {"id": good["id"], "what": "stories"})
    app.restart()
    after = app.get("/backups")
    assert not after["problem"] and after["restored"]["stories"] == good["stories"]
    assert sid in _ids(app)
    app.post("/load", {"session_id": sid})
    assert app.turn("I ask Ren about the rain.")["turn_count"] == 3


def test_a_phone_cannot_see_or_restore_backups(app):
    away = {"x-forwarded-for": "192.168.1.9"}
    assert app.http.get("/backups", headers=away).status_code == 403
    assert app.http.post("/backups/restore", json={"id": "x"}, headers=away).status_code == 403
