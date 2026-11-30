"""Studio/API world list should expose display names, not only slugs."""

from __future__ import annotations


def test_list_world_entries_includes_display_name(tmp_path, monkeypatch):
    import json

    import engine.authoring as authoring
    import engine.studio.media_manager as mm

    worlds = tmp_path / "worlds"
    wid = "ashfall_crossing"
    root = worlds / wid
    root.mkdir(parents=True)
    (root / "config.json").write_text(
        json.dumps({"world_name": "Ashfall Crossing"}),
        encoding="utf-8",
    )

    monkeypatch.setattr(authoring, "WORLDS_DIR", worlds)
    monkeypatch.setattr(mm, "WORLDS_DIR", worlds)

    rows = authoring.list_world_entries()
    assert rows == [
        {
            "id": "ashfall_crossing",
            "display_name": "Ashfall Crossing",
            "cover_image": "",
        }
    ]


def test_list_worlds_api_returns_entries(tmp_path, monkeypatch):
    import json

    import api._app_main as api
    import engine.authoring as authoring
    import engine.studio.media_manager as mm
    from fastapi.testclient import TestClient

    worlds = tmp_path / "worlds"
    wid = "scott_pilgrim"
    root = worlds / wid
    root.mkdir(parents=True)
    (root / "config.json").write_text(
        json.dumps({"world_name": "Scott Pilgrim's Toronto"}),
        encoding="utf-8",
    )

    monkeypatch.setattr(authoring, "WORLDS_DIR", worlds)
    monkeypatch.setattr(mm, "WORLDS_DIR", worlds)

    client = TestClient(api.app)
    res = client.get("/api/worlds")
    assert res.status_code == 200
    body = res.json()
    assert body["worlds"] == ["scott_pilgrim"]
    assert body["entries"][0]["display_name"] == "Scott Pilgrim's Toronto"
