"""Path helpers and production UI mount."""

from __future__ import annotations

import json
from pathlib import Path

from engine.paths import data_root, ensure_data_layout, resource_root


def test_data_root_matches_repo_in_dev(tmp_path, monkeypatch):
    monkeypatch.delenv("ELEPHANTTAVERN_DATA_DIR", raising=False)
    root = data_root()
    assert root == resource_root()
    assert (root / "engine").is_dir() or (root / "api").is_dir()


def test_data_root_override(monkeypatch, tmp_path):
    monkeypatch.setenv("ELEPHANTTAVERN_DATA_DIR", str(tmp_path))
    assert data_root() == tmp_path.resolve()
    ensure_data_layout()
    assert (tmp_path / "saves").is_dir()
    assert (tmp_path / "worlds").is_dir()


def test_frozen_seed_fills_missing_techniques_without_overwrite(monkeypatch, tmp_path):
    from engine import paths as paths_mod

    bundle = tmp_path / "bundle"
    dest = tmp_path / "data"
    src_world = bundle / "worlds" / "ashfall_crossing"
    src_world.mkdir(parents=True)
    (src_world / "world.json").write_text('{"seed": true}', encoding="utf-8")
    (src_world / "techniques.json").write_text('{"ash-veil": {}}', encoding="utf-8")
    live = dest / "worlds" / "ashfall_crossing"
    live.mkdir(parents=True)
    (live / "world.json").write_text('{"keep": true}', encoding="utf-8")
    monkeypatch.setattr(paths_mod, "is_frozen", lambda: True)
    monkeypatch.setattr(paths_mod, "resource_root", lambda: bundle)
    monkeypatch.setattr(paths_mod, "data_root", lambda: dest)
    monkeypatch.setattr(paths_mod, "_SEED_WORLDS", ("ashfall_crossing",))
    paths_mod.ensure_data_layout()
    assert (live / "world.json").read_text(encoding="utf-8") == '{"keep": true}'
    assert (live / "techniques.json").read_text(encoding="utf-8") == '{"ash-veil": {}}'


def test_env_path_tracks_data_dir(monkeypatch, tmp_path):
    from engine import keys as keys_mod

    monkeypatch.setenv("ELEPHANTTAVERN_DATA_DIR", str(tmp_path))
    assert Path(keys_mod.ENV_PATH).resolve() == (tmp_path / ".env").resolve()


def test_prompt_library_lives_under_resource_root():
    path = resource_root() / "engine" / "prompts" / "library.yaml"
    assert path.is_file()


def test_create_app_mounts_spa_when_dist_present(monkeypatch, tmp_path):
    dist = tmp_path / "frontend" / "dist"
    dist.mkdir(parents=True)
    (dist / "index.html").write_text("<html>ok</html>", encoding="utf-8")
    assets = dist / "assets"
    assets.mkdir()
    (assets / "app.js").write_text("console.log(1)", encoding="utf-8")

    monkeypatch.setenv("ELEPHANTTAVERN_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr("engine.paths.frontend_dist_dir", lambda: dist)

    # Load api/app.py by path — sys.modules['api'] may be aliased to _app_main.
    import importlib.util

    app_py = Path(__file__).resolve().parent.parent / "api" / "app.py"
    spec = importlib.util.spec_from_file_location("et_api_app_under_test", app_py)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    app = mod.create_app()
    paths = {getattr(r, "path", None) for r in app.routes}
    assert "/" in paths
    assert any(getattr(r, "path", "") == "/{full_path:path}" for r in app.routes)


def test_desktop_disables_openapi(monkeypatch, tmp_path):
    monkeypatch.setenv("ELEPHANTTAVERN_DESKTOP", "1")
    monkeypatch.setenv("ELEPHANTTAVERN_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(
        "engine.paths.frontend_dist_dir",
        lambda: tmp_path / "missing-dist",
    )

    import importlib.util

    app_py = Path(__file__).resolve().parent.parent / "api" / "app.py"
    spec = importlib.util.spec_from_file_location("et_api_app_desktop_openapi", app_py)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    app = mod.create_app()
    paths = {getattr(r, "path", None) for r in app.routes}
    assert "/docs" not in paths
    assert "/redoc" not in paths
    assert "/openapi.json" not in paths


def _demo_install(monkeypatch, tmp_path):
    """The bundle a desktop build carries, and an empty data folder next to it."""
    import shutil

    from engine import library_io, paths

    repo = resource_root()
    bundle, data = tmp_path / "bundle", tmp_path / "data"
    shutil.copytree(repo / "library", bundle / "library")
    shutil.copytree(repo / "worlds" / "ashfall_crossing", bundle / "worlds" / "ashfall_crossing")
    shutil.copy2(repo / "elephantavern.json", bundle)
    monkeypatch.setattr(paths, "is_frozen", lambda: True)
    monkeypatch.setattr(paths, "resource_root", lambda: bundle)
    monkeypatch.setattr(paths, "data_root", lambda: data)
    for name, rel in {
        "META_FILE": "elephantavern.json",
        "WORLDS_DIR": "worlds",
        "LIBRARY_DIR": "library",
        "TECHNIQUES_FILE": "library/techniques.json",
        "TRACKS_DIR": "library/tracks",
        "TRACKS_META_FILE": "library/tracks/metadata.json",
        "ITEMS_FILE": "library/items.json",
        "STATUS_FILE": "library/status.json",
    }.items():
        monkeypatch.setattr(library_io, name, data / rel)
    return data


def _demo_list(data):
    return json.loads((data / "worlds/ashfall_crossing/config.json").read_text(encoding="utf-8"))["techniques"]


def test_first_desktop_launch_keeps_the_demo_techniques(monkeypatch, tmp_path):
    from engine.library.bulk_import import run_library_migration

    data = _demo_install(monkeypatch, tmp_path)
    ensure_data_layout()
    run_library_migration()
    assert _demo_list(data) == ["ember-lance", "ash-veil", "rite-of-unbinding", "caldera-sprint"]


def test_a_0_9_install_gets_its_demo_techniques_back_once(monkeypatch, tmp_path):
    from engine.library.bulk_import import repair_demo_techniques, run_library_migration

    data = _demo_install(monkeypatch, tmp_path)
    ensure_data_layout()
    library = data / "library" / "techniques.json"
    entries = json.loads(library.read_text(encoding="utf-8"))
    for entry in entries.values():  # as 0.9 shipped them
        entry.get("mechanics", {}).pop("impact_severity", None)
    entries["ash-veil"]["description"] = "My own veil."
    library.write_text(json.dumps(entries), encoding="utf-8")
    (data / "elephantavern.json").unlink()
    run_library_migration()
    assert _demo_list(data) == ["ember-lance-2"], "the damage"

    repair_demo_techniques()
    ids = _demo_list(data)
    assert {"ember-lance", "ash-veil", "caldera-sprint", "ember-lance-2"} == set(ids)
    entries = json.loads(library.read_text(encoding="utf-8"))
    assert entries["ash-veil"]["description"] == "My own veil."
    assert "impact_severity" not in entries["ash-veil"]["mechanics"]
    assert entries["caldera-sprint"]["mechanics"]["impact_severity"] == "none"

    config = data / "worlds/ashfall_crossing/config.json"
    cfg = json.loads(config.read_text(encoding="utf-8"))
    cfg["techniques"] = ["ash-veil"]
    config.write_text(json.dumps(cfg), encoding="utf-8")
    repair_demo_techniques()
    assert _demo_list(data) == ["ash-veil"], "the player's own choice from here on"


def test_the_desktop_bundle_carries_the_library_marker():
    source = (resource_root() / "desktop" / "pyi_common.py").read_text(encoding="utf-8")
    assert '"elephantavern.json"' in source
