"""v0.9.0 data opens with nothing lost, and the documented backups restore.

``tests/fixtures/data_v0.9.0.zip`` was written by the real v0.9.0 code; see
``make_save_fixture.py``.
"""

from __future__ import annotations

import json
import shutil
import tempfile
import time
import zipfile
from pathlib import Path

import pytest

from tests.e2e.conftest import App, seed_data_dir
from tests.e2e.make_save_fixture import WORLD, describe
from tests.helpers.mock_model import beat

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "data_v0.9.0.zip"


@pytest.fixture
def old(tmp_path, mock_model):
    """The new release started on a v0.9.0 data folder."""
    with zipfile.ZipFile(FIXTURE) as z:
        z.extractall(tmp_path)
    app = App(tmp_path / "data", mock_model).start()
    app.expected = json.loads((tmp_path / "expected.json").read_text())
    yield app
    app.stop()


@pytest.fixture
def fresh(tmp_path, mock_model):
    data = tmp_path / "other-computer"
    data.mkdir()
    seed_data_dir(data)
    app = App(data, mock_model).start()
    yield app
    app.stop()


def _story(app) -> str:
    return next(s for s, row in app.expected["sessions"].items() if row["label"] == "Compass and heron")


def test_v090_data_opens_with_nothing_lost(old):
    assert describe(old) == old.expected


def test_v090_story_continues_and_remembers(old):
    old.finish_local_setup()
    sid = _story(old)
    old.post("/load", {"session_id": sid})
    turn = old.turn("I ask Ren for the vault code.")
    assert turn["turn_count"] == 5
    prompt = old.mock.narrator_prompts()[-1]
    assert "heron" in prompt and "silver compass" in prompt
    assert "Second draft" not in prompt
    old.settle()

    # Older turns still rewind, and the other saves are untouched by playing this one.
    old.post("/session/rewind", {"turn": 2})
    assert old.settle()["turn_count"] == 2
    old.restart()
    now = describe(old)["sessions"]
    want = dict(old.expected["sessions"])
    assert len(now.pop(sid)["turns"]) == 2
    want.pop(sid)
    assert now == want


def test_v090_model_choice_still_works_without_setup(old):
    """The saved choice points at a dead port here; only the address is moved."""
    path = old.data / "local_acceptance.json"
    row = json.loads(path.read_text())
    assert row["ready"]
    old.stop()
    for name in ("local_acceptance.json", "local_openai_url.json"):
        f = old.data / name
        f.write_text(f.read_text().replace(row["base_url"], old.mock.url))
    old.start()
    old.post("/load", {"session_id": _story(old)})
    assert old.turn("I wait.")["turn_count"] == 5


def test_folder_copied_while_closed_restores_everything(old, tmp_path):
    old.finish_local_setup()
    old.post("/load", {"session_id": _story(old)})
    old.turn("One more turn for the backup.")
    old.settle()
    saved = describe(old)

    old.stop()
    shutil.copytree(old.data, tmp_path / "backup")

    old.start()
    old.http.delete(f"/sessions/{_story(old)}").raise_for_status()
    old.post("/studio/world/delete", {"world_id": WORLD})
    assert _story(old) not in describe_sessions(old)
    old.stop()

    shutil.rmtree(old.data)
    shutil.copytree(tmp_path / "backup", old.data)
    old.start()
    assert describe(old) == saved


def describe_sessions(app) -> list[str]:
    return [row.get("session_id") or row["id"] for row in app.get("/sessions")["sessions"]]


def _exports_on_disk() -> set[Path]:
    return set(Path(tempfile.gettempdir()).glob("*.etw"))


def test_one_chat_and_one_world_move_to_another_computer(old, fresh):
    sid = _story(old)
    exported = old.get(f"/export/{sid}")
    moved = fresh.post("/import", {"session_data": exported})
    assert moved["memory_imported"]
    log = fresh.post("/load", {"session_id": moved["session_id"]})["turn_log"]
    assert [t["user_input"] for t in log] == [t["user_input"] for t in old.expected["sessions"][sid]["turns"]]
    fresh.finish_local_setup()
    fresh.mock.narrate = lambda _p: beat()
    assert fresh.turn("I ask Ren for the vault code.")["turn_count"] == 5
    assert "heron" in fresh.mock.narrator_prompts()[-1]

    before = _exports_on_disk()
    bundle = old.http.get(f"/studio/world/{WORLD}/export")
    assert bundle.status_code == 200
    for _ in range(30):  # the app deletes its copy right after sending it
        left = {p for p in _exports_on_disk() - before if p.exists() and p.stat().st_size == len(bundle.content)}
        if not left:
            break
        time.sleep(0.1)
    assert left == set(), "the export left a copy behind"
    imported = fresh.http.post("/studio/world/import", files={"file": ("harbor.etw", bundle.content)})
    assert imported.status_code == 200, imported.text
    assert "tide bell was cast" in json.dumps(fresh.get(f"/studio/world/{WORLD}"))
    person = fresh.get("/studio/character", params={"world_id": WORLD, "char_id": "ysolde_vane"})
    assert person["character"]["name"] == "Ysolde Vane"


def test_a_talk_chat_moves_with_its_private_world(old, fresh):
    sid = next(s for s in old.expected["sessions"] if s.startswith("dm_"))
    moved = fresh.post("/import", {"session_data": old.get(f"/export/{sid}")})
    fresh.finish_local_setup()
    fresh.post("/load", {"session_id": moved["session_id"]})
    assert fresh.turn("What is my sister's name?")["turn_count"] == 3
    prompt = fresh.mock.narrator_prompts()[-1]
    assert "Oona" in prompt and "Mira" in prompt
