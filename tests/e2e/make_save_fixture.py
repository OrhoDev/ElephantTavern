"""Build a data folder with an OLD release, for the upgrade test.

    git archive v0.9.0 | tar x -C /some/empty/dir
    python -m tests.e2e.make_save_fixture /some/empty/dir tests/fixtures/data_v0.9.0.zip

The old code writes every byte of it. ``expected.json`` in the archive is what the
old release itself reported about the data, read back over its own API.
"""

from __future__ import annotations

import base64
import json
import sys
import tempfile
import zipfile
from pathlib import Path

from tests.e2e.conftest import App, seed_data_dir
from tests.helpers.mock_model import MockModel, beat

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
)
WORLD = "salt_harbor"


def _say(app: App, text: str, reply: str, *ledger: str) -> None:
    app.mock.narrate = lambda _p: beat(reply * 6, *ledger)
    result = app.turn(text)
    assert not result.get("error"), result
    app.settle()


def build(app: App) -> None:
    app.finish_local_setup()
    app.use_ollama_mock()

    app.post("/authoring/create-world", {"world_slug": WORLD, "display_name": "Salt Harbor"})
    app.post("/studio/world/save", {
        "world_id": WORLD, "lore_sections": [{"key": "harbor", "text": "The tide bell was cast from a wreck."}],
    })
    app.post("/studio/character/save", {
        "world_id": WORLD, "char_key": "ysolde_vane",
        "character": {"name": "Ysolde Vane", "core_persona": "A harbor pilot who counts bells.", "relationships": []},
    })
    portrait = app.http.post(
        "/studio/portrait", data={"world_id": WORLD, "char_id": "ysolde_vane"},
        files={"file": ("p.png", PNG, "image/png")},
    )
    assert portrait.status_code == 200, portrait.text
    app.post("/library/items", {"id": "tide_key", "name": "Tide Key", "description": "Opens the sluice."})

    app.play_world()
    _say(app, "I hand Ren my silver compass.", "Ren pockets the silver compass. ", 'item Ren Carver "silver compass" take')
    _say(app, "I tell Ren the vault code is heron.", "Ren repeats the word heron under the bell. ")
    app.mock.narrate = lambda _p: beat("Second draft: Ren writes heron on a toll-chit. " * 6)
    app.post("/turn/regenerate", {})
    app.settle()
    app.post("/turn/draft/select", {"draft_index": 0})
    app.settle()
    _say(app, "I walk to the gate.", "The gate rope hums in the ash wind. ")
    app.post("/save", {"label": "Compass and heron"})

    app.post("/init", {
        "world": "ashfall_crossing", "user_character": "sam", "user_character_label": "Sam",
        "characters": [], "chat_mode": "character_dm", "target_character_id": "mira_ashford",
        "target_world_id": "ashfall_crossing", "scene": "Open scene", "play_profile": "adaptive",
    })
    _say(app, "My sister is called Oona.", "Mira says she once met an Oona. ")
    app.post("/save", {"label": "Talk with Mira"})


def describe(app: App) -> dict:
    """Everything a player would notice missing, as the running release reports it."""
    out: dict = {"sessions": {}}
    for row in app.get("/sessions")["sessions"]:
        sid = row.get("session_id") or row["id"]
        log = app.post("/load", {"session_id": sid})["turn_log"]
        live = app.settle()
        out["sessions"][sid] = {
            "label": row.get("label"),
            "turn_count": live["turn_count"],
            "scene": live["scene"],
            "turns": [
                {
                    "user_input": t["user_input"],
                    "active": t.get("active_draft_index"),
                    "drafts": [
                        " ".join(str(p.get("text") or p.get("content") or "") for p in d.get("panels") or [])
                        for d in t.get("drafts") or []
                    ],
                }
                for t in log
            ],
            "people": {
                c["name"]: [i.get("name") or i["id"] for i in (c.get("state") or {}).get("inventory") or []]
                for c in live["characters"]
            },
        }
    character = app.get("/studio/character", params={"world_id": WORLD, "char_id": "ysolde_vane"})["character"]
    out["character"] = {k: character[k] for k in ("name", "core_persona")}
    out["world"] = "tide bell was cast" in json.dumps(app.get(f"/studio/world/{WORLD}"))
    out["item"] = "Tide Key" in json.dumps(app.get("/library/items"))
    portrait = app.http.get("/studio/portrait", params={"world_id": WORLD, "char_id": "ysolde_vane"})
    out["portrait"] = portrait.status_code == 200 and len(portrait.content) > 0
    return out


def main(old_source: str, target: str) -> None:
    mock = MockModel().start()
    with tempfile.TemporaryDirectory() as tmp:
        data = Path(tmp) / "data"
        data.mkdir()
        seed_data_dir(data)
        app = App(data, mock, root=Path(old_source).resolve()).start()
        try:
            build(app)
            app.restart()
            expected = describe(app)
        finally:
            app.stop()
        out = Path(target)
        out.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
            for f in sorted(data.rglob("*")):
                # The cover is 700 KB of repo content the upgrade does not touch.
                if f.is_file() and f.suffix != ".log" and f.name != "cover.png":
                    z.write(f, "data/" + f.relative_to(data).as_posix())
            z.writestr("expected.json", json.dumps(expected, indent=1, sort_keys=True))
    mock.stop()
    print(json.dumps(expected, indent=1)[:6000])


if __name__ == "__main__":
    main(*sys.argv[1:3])
