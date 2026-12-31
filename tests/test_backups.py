"""Daily backups: what goes in, what stays out, and that a bad day never costs a good copy."""

from __future__ import annotations

import os
import sqlite3
from collections import namedtuple

import pytest

from engine import backups


@pytest.fixture
def data(monkeypatch, tmp_path):
    monkeypatch.setenv("ELEPHANTTAVERN_DATA_DIR", str(tmp_path))
    for rel, text in {
        "worlds/keep/world.json": "{}",
        "worlds/keep/tracks/song.mp3": "la" * 5000,
        "library/characters/ren.json": '{"name": "Ren"}',
        "tts_settings.json": "{}",
        ".env": "GROQ_API_KEY=secret",
        "pairings.json": "{}",
    }.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(text)
    (tmp_path / "saves").mkdir()
    write_story(tmp_path, "one")
    return tmp_path


def write_story(data, name):
    conn = sqlite3.connect(data / backups.DB_REL)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("CREATE TABLE IF NOT EXISTS save_sessions (session_id TEXT, metadata_json TEXT, updated_at TEXT, body TEXT)")
    conn.execute("INSERT INTO save_sessions VALUES (?, '{}', '', ?)", (name, name * 3000))
    conn.commit()
    conn.close()


def stories(path):
    conn = sqlite3.connect(path)
    try:
        return [row[0] for row in conn.execute("SELECT session_id FROM save_sessions ORDER BY rowid")]
    finally:
        conn.close()


def damage(path, start=0):
    raw = bytearray(path.read_bytes())
    raw[start:] = b"\x13" * (len(raw) - start)
    path.write_bytes(raw)


def test_it_holds_what_the_player_made_and_no_keys(data):
    row = backups.make_backup()
    folder = backups.backups_dir() / row["id"]
    assert row["stories"] == 1 and stories(folder / backups.DB_REL) == ["one"]
    assert (folder / "library/characters/ren.json").read_text() == '{"name": "Ren"}'
    names = {p.name for p in folder.rglob("*")}
    assert not names & {".env", "pairings.json"}


def test_turns_still_in_the_side_file_are_in_the_backup(data):
    open_conn = sqlite3.connect(data / backups.DB_REL)
    open_conn.execute("INSERT INTO save_sessions VALUES ('two', '{}', '', '')")
    open_conn.commit()
    assert (data / "saves/engine.db-wal").stat().st_size
    row = backups.make_backup()
    open_conn.close()
    assert row["stories"] == 2


def test_an_unchanged_file_takes_no_new_space_and_an_unchanged_day_no_backup(data):
    first = backups.make_backup()
    assert backups.make_backup()["unchanged"]
    write_story(data, "two")
    second = backups.make_backup()
    song = "worlds/keep/tracks/song.mp3"
    a, b = (os.stat(backups.backups_dir() / row["id"] / song) for row in (first, second))
    assert a.st_ino == b.st_ino
    # The live file is its own: writing into it must not reach the backups.
    (data / song).write_text("new")
    assert (backups.backups_dir() / first["id"] / song).read_text().startswith("la")


def test_only_automatic_ones_are_thinned_out(data):
    mine = backups.make_backup("manual")
    for n in range(backups.KEEP_AUTOMATIC + 2):
        write_story(data, f"s{n}")
        newest = backups.make_backup("daily")
    ids = [row["id"] for row in backups.list_backups()]
    assert len(ids) == backups.KEEP_AUTOMATIC + 1 and mine["id"] in ids and ids[0] == newest["id"]


@pytest.mark.parametrize("start", [0, 8192])
def test_a_damaged_file_is_reported_and_costs_no_good_backup(data, monkeypatch, start):
    for n in range(4):
        write_story(data, f"s{n}")
        backups.make_backup("daily")
    before = backups.list_backups()
    damage(data / backups.DB_REL, start)
    monkeypatch.setattr(backups.shutil, "disk_usage", lambda _p: namedtuple("u", "free")(0))
    assert backups._try_backup("daily") is None
    assert backups.status()["problem"] == "damaged"
    assert backups.list_backups() == before


def test_a_full_disk_is_reported(data, monkeypatch):
    monkeypatch.setattr(backups.shutil, "disk_usage", lambda _p: namedtuple("u", "free")(1000))
    assert backups.backup_if_due() is None
    assert backups.status()["problem"] == "space"
    monkeypatch.undo()
    monkeypatch.setenv("ELEPHANTTAVERN_DATA_DIR", str(data))
    assert backups.backup_if_due() and not backups.status()["problem"]


def test_once_a_day_and_not_when_turned_off(data):
    assert backups.backup_if_due()
    write_story(data, "two")
    assert backups.backup_if_due() is None
    backups._set_state(checked="2020-01-01")
    backups.set_enabled(False)
    assert backups.backup_if_due() is None
    backups.set_enabled(True)
    assert backups.backup_if_due()["stories"] == 2


def test_a_backup_is_made_before_a_new_version_opens_the_data(data, monkeypatch):
    backups.before_the_data_is_opened()
    write_story(data, "two")
    backups.before_the_data_is_opened()
    assert [r["kind"] for r in backups.list_backups()] == ["update"]
    monkeypatch.setattr(backups, "_build_id", lambda: "newer")
    backups.before_the_data_is_opened()
    assert [r["stories"] for r in backups.list_backups()] == [2, 1]


def test_restoring_stories_leaves_the_worlds_and_can_be_undone(data):
    old = backups.make_backup()
    write_story(data, "two")
    (data / "worlds/keep/world.json").write_text('{"newer": 1}')
    backups.ask_for_restore(old["id"], "stories")
    assert stories(data / backups.DB_REL) == ["one", "two"], "nothing happens while the app runs"
    assert backups.apply_pending_restore()
    assert stories(data / backups.DB_REL) == ["one"]
    assert "newer" in (data / "worlds/keep/world.json").read_text()

    undo = next(r for r in backups.list_backups() if r["kind"] == "before_restore")
    backups.ask_for_restore(undo["id"], "all")
    assert backups.apply_pending_restore()
    assert stories(data / backups.DB_REL) == ["one", "two"]
    assert "newer" in (data / "worlds/keep/world.json").read_text(), "that copy holds no worlds, so they stay"


def test_restoring_everything_brings_a_deleted_world_back(data):
    old = backups.make_backup()
    (data / "worlds/keep/world.json").unlink()
    (data / "worlds/new").mkdir()
    (data / "worlds/new/world.json").write_text("{}")
    backups.ask_for_restore(old["id"], "all")
    assert backups.apply_pending_restore()
    assert (data / "worlds/keep/world.json").is_file() and not (data / "worlds/new").exists()
    aside = backups.status()["restored"]["aside"]
    assert (backups.backups_dir() / aside / "worlds/new/world.json").is_file()
    assert (data / ".env").read_text() == "GROQ_API_KEY=secret"


@pytest.mark.parametrize("what", ["stories", "all"])
def test_a_restore_that_fails_puts_everything_back(data, monkeypatch, what):
    old = backups.make_backup()
    write_story(data, "two")
    backups.ask_for_restore(old["id"], what)
    real, seen = backups.os.replace, []

    def replace(src, dst):
        if str(src).endswith(".restoring"):
            seen.append(src)
            if len(seen) == (1 if what == "stories" else 2):
                raise PermissionError("in use")
        return real(src, dst)

    monkeypatch.setattr(backups.os, "replace", replace)
    assert not backups.apply_pending_restore()
    assert stories(data / backups.DB_REL) == ["one", "two"]
    assert (data / "worlds/keep/world.json").is_file()
    assert backups.status()["problem"] == "restore" and not backups.status()["restore"]


def test_a_crash_in_the_middle_is_finished_at_the_next_start(data, monkeypatch):
    old = backups.make_backup()
    write_story(data, "two")
    backups.ask_for_restore(old["id"], "all")
    real = backups._swap_in

    def crash(kept, live, aside):
        real(kept, live, aside)
        if live.name == "worlds":
            raise KeyboardInterrupt

    monkeypatch.setattr(backups, "_swap_in", crash)
    with pytest.raises(KeyboardInterrupt):
        backups.apply_pending_restore()
    monkeypatch.setattr(backups, "_swap_in", real)
    assert backups.apply_pending_restore()
    assert stories(data / backups.DB_REL) == ["one"]
    aside = backups.backups_dir() / backups.status()["restored"]["aside"]
    assert stories(aside / backups.DB_REL) == ["one", "two"]


def test_ids_from_outside_stay_inside_the_folder(data):
    for bad in ("", ".", "..", "../saves", ".making", "nothing", "2026/../.."):
        with pytest.raises(KeyError):
            backups.ask_for_restore(bad)
