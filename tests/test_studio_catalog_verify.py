"""Studio catalog-verify API and studio_dirty reload path."""

from __future__ import annotations

import json

from fastapi.testclient import TestClient

import api as api_mod


def _client():
    return TestClient(api_mod.app)


def test_catalog_verify_endpoint(tmp_path, monkeypatch):
    from engine import authoring
    from engine import catalog_resolve as cr
    from engine import library_io as lib_io
    from engine import library_ops as lo
    from engine.studio import world_authoring as wa

    world = "verifyworld"
    lib_dir = tmp_path / "library"
    lib_dir.mkdir()
    wdir = tmp_path / "worlds" / world
    wdir.mkdir(parents=True)
    (wdir / "config.json").write_text(
        json.dumps({"techniques": ["flare"], "mechanics": True}),
        encoding="utf-8",
    )
    (lib_dir / "techniques.json").write_text(
        json.dumps({
            "flare": {
                "id": "flare",
                "name": "Flare",
                "description": "Fire burst. Ignites air.",
            }
        }),
        encoding="utf-8",
    )
    (wdir / "techniques.json").write_text("{}", encoding="utf-8")
    (wdir / "world.json").write_text('{"setting": "test"}', encoding="utf-8")
    (wdir / "items.json").write_text("{}", encoding="utf-8")

    worlds_root = tmp_path / "worlds"
    monkeypatch.setattr(authoring, "WORLDS_DIR", worlds_root)
    monkeypatch.setattr(cr, "WORLDS_DIR", worlds_root)
    monkeypatch.setattr(wa, "WORLDS_DIR", worlds_root)
    monkeypatch.setattr(cr, "TECHNIQUES_FILE", lib_dir / "techniques.json")
    monkeypatch.setattr(lo, "LIBRARY_DIR", lib_dir)
    monkeypatch.setattr(lib_io, "LIBRARY_DIR", lib_dir)
    monkeypatch.setattr(lo, "TECHNIQUES_FILE", lib_dir / "techniques.json")
    monkeypatch.setattr(lib_io, "TECHNIQUES_FILE", lib_dir / "techniques.json")

    r = _client().post(
        f"/api/studio/world/{world}/catalog-verify",
        json={"query": "fire burst ignite", "allowed_techniques": ["flare"], "top_k": 3},
    )
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["resolved_technique_count"] == 1
    assert data["applies_to_runtime"]["retriever_built"] is True
    assert any(h.get("title") == "flare" for h in data.get("retrieval_hits") or [])


def test_technique_patch_api_marks_dirty_and_merges(tmp_path, monkeypatch):
    from engine.studio import world_authoring as wa

    world = "patchapi"
    wdir = tmp_path / "worlds" / world
    wdir.mkdir(parents=True)
    (wdir / "config.json").write_text(json.dumps({"techniques": ["x"]}), encoding="utf-8")
    (wdir / "techniques.json").write_text("{}", encoding="utf-8")
    (wdir / "world.json").write_text("{}", encoding="utf-8")
    (wdir / "items.json").write_text("{}", encoding="utf-8")

    from engine import catalog_patches as cp

    worlds_root = tmp_path / "worlds"
    monkeypatch.setattr(wa, "WORLDS_DIR", worlds_root)
    monkeypatch.setattr(cp, "WORLDS_DIR", worlds_root)

    r = _client().post(
        "/api/studio/world/technique-patches",
        json={
            "world_id": world,
            "patches": {"x": {"description": "Only in this world."}},
        },
    )
    assert r.status_code == 200, r.text
    patch_file = json.loads((wdir / "techniques.json").read_text(encoding="utf-8"))
    assert patch_file["x"]["description"] == "Only in this world."
