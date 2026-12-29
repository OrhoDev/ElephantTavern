"""World .etw export/import (IDEAL §4)."""

from __future__ import annotations

import json
import os
import shutil
import zipfile

import pytest

from engine import authoring as authoring_mod
from engine import character_storage as cs
from engine.studio import library_manager
from engine.studio import world_authoring
from engine.studio import world_bundle as wb
from engine.studio.world_bundle import export_world_bundle, import_world_bundle


@pytest.fixture
def isolated_bundle(tmp_path, monkeypatch):
    worlds = tmp_path / "worlds"
    worlds.mkdir(parents=True, exist_ok=True)
    lib = tmp_path / "library"
    lib.mkdir(parents=True, exist_ok=True)
    (lib / "techniques.json").write_text(json.dumps({"flame": {"name": "Flame", "description": "Fire."}}), encoding="utf-8")
    (lib / "items.json").write_text(json.dumps({"potion": {"name": "Potion", "description": "Heal."}}), encoding="utf-8")

    for mod in (authoring_mod, cs, library_manager, world_authoring, wb):
        monkeypatch.setattr(mod, "WORLDS_DIR", worlds)
    from engine import library_io as lib_io
    from engine import library_ops as lo

    monkeypatch.setattr(lo, "WORLDS_DIR", worlds)
    monkeypatch.setattr(lib_io, "WORLDS_DIR", worlds)
    monkeypatch.setattr(lo, "LIBRARY_DIR", lib)
    monkeypatch.setattr(lib_io, "LIBRARY_DIR", lib)
    monkeypatch.setattr(lo, "TECHNIQUES_FILE", lib / "techniques.json")
    monkeypatch.setattr(lib_io, "TECHNIQUES_FILE", lib / "techniques.json")
    monkeypatch.setattr(lo, "ITEMS_FILE", lib / "items.json")
    monkeypatch.setattr(lib_io, "ITEMS_FILE", lib / "items.json")
    monkeypatch.setattr(wb, "TECHNIQUES_FILE", lib / "techniques.json")
    monkeypatch.setattr(wb, "ITEMS_FILE", lib / "items.json")

    wid = "export_me"
    wdir = worlds / wid
    wdir.mkdir()
    (wdir / "config.json").write_text(
        json.dumps({"world_name": "Export Me", "techniques": ["flame"], "items": ["potion"]}),
        encoding="utf-8",
    )
    (wdir / "world.json").write_text(json.dumps({"setting": "A test world."}), encoding="utf-8")
    cs.save_library_character("npc", {"name": "NPC", "personality": "Friendly."})
    library_manager.link_character_to_world(wid, "npc")
    yield tmp_path


def test_export_bundle_structure(isolated_bundle):
    bundle_path = isolated_bundle / "test.etw"
    export_world_bundle("export_me", bundle_path)
    assert bundle_path.is_file()

    with zipfile.ZipFile(bundle_path, "r") as zf:
        names = zf.namelist()
        assert "manifest.json" in names
        assert any(n.startswith("world/") for n in names)
        assert "dependencies/techniques.json" in names
        deps = json.loads(zf.read("dependencies/techniques.json"))
        assert "flame" in deps


def test_import_bundle_merges_dependencies(isolated_bundle):
    bundle_path = isolated_bundle / "roundtrip.etw"
    export_world_bundle("export_me", bundle_path)

    shutil.rmtree(isolated_bundle / "worlds" / "export_me")
    (isolated_bundle / "library" / "techniques.json").write_text("{}", encoding="utf-8")
    (isolated_bundle / "library" / "items.json").write_text("{}", encoding="utf-8")

    out = import_world_bundle(bundle_path, target_world_id="imported_world")
    assert out["status"] == "imported"
    assert out["world_id"] == "imported_world"
    assert (isolated_bundle / "worlds" / "imported_world" / "config.json").is_file()
    tech = json.loads((isolated_bundle / "library" / "techniques.json").read_text(encoding="utf-8"))
    assert "flame" in tech


def test_import_preserves_hyphenated_world_id(isolated_bundle):
    worlds = isolated_bundle / "worlds"
    wid = "my-campaign"
    wdir = worlds / wid
    wdir.mkdir()
    (wdir / "config.json").write_text(
        json.dumps({"world_name": "My Campaign"}),
        encoding="utf-8",
    )
    (wdir / "world.json").write_text(json.dumps({"setting": "Hyphenated."}), encoding="utf-8")

    bundle_path = isolated_bundle / "my-campaign.etw"
    export_world_bundle(wid, bundle_path)
    with zipfile.ZipFile(bundle_path, "r") as zf:
        manifest = json.loads(zf.read("manifest.json"))
    assert manifest["world_id"] == "my-campaign"

    shutil.rmtree(wdir)
    decoy = worlds / "my_campaign"
    decoy.mkdir()
    (decoy / "config.json").write_text(json.dumps({"world_name": "Underscore"}), encoding="utf-8")
    (decoy / "KEEP_ME.txt").write_text("do-not-touch", encoding="utf-8")

    out = import_world_bundle(bundle_path)
    assert out["status"] == "imported"
    assert out["world_id"] == "my-campaign"
    assert out["source_world_id"] == "my-campaign"
    assert (worlds / "my-campaign" / "config.json").is_file()
    assert (worlds / "my-campaign" / "world.json").is_file()
    assert (decoy / "KEEP_ME.txt").read_text(encoding="utf-8") == "do-not-touch"
    assert not (decoy / "world.json").exists()

    explicit = import_world_bundle(bundle_path, target_world_id="other-campaign")
    assert explicit["world_id"] == "other-campaign"
    assert (worlds / "other-campaign" / "config.json").is_file()
    assert not (worlds / "other_campaign").exists()


def test_import_rejects_invalid_target_world_id(isolated_bundle):
    worlds = isolated_bundle / "worlds"
    dest = worlds / "export_me"
    bundle_path = isolated_bundle / "invalid-target.etw"
    export_world_bundle("export_me", bundle_path)
    marker = dest / "KEEP_ME.txt"
    marker.write_text("original-world", encoding="utf-8")

    with pytest.raises(ValueError, match="invalid world id"):
        import_world_bundle(bundle_path, target_world_id="my campaign", overwrite_world=True)

    assert dest.is_dir()
    assert marker.read_text(encoding="utf-8") == "original-world"
    assert not (worlds / "my_campaign").exists()
    assert not (worlds / "my-campaign").exists()


def test_failed_overwrite_keeps_existing_world(isolated_bundle, monkeypatch):
    worlds = isolated_bundle / "worlds"
    dest = worlds / "export_me"
    bundle_path = isolated_bundle / "overwrite.etw"
    export_world_bundle("export_me", bundle_path)

    marker = dest / "KEEP_ME.txt"
    marker.write_text("original-world", encoding="utf-8")
    cfg = dest / "config.json"
    cfg.write_text(cfg.read_text(encoding="utf-8").replace("Export Me", "ORIGINAL"), encoding="utf-8")

    def _assert_original():
        assert dest.is_dir()
        assert marker.is_file()
        assert marker.read_text(encoding="utf-8") == "original-world"
        assert "ORIGINAL" in cfg.read_text(encoding="utf-8")

    real_copytree = shutil.copytree

    def _fail_copy(*_args, **_kwargs):
        raise RuntimeError("copy failed")

    monkeypatch.setattr(shutil, "copytree", _fail_copy)
    with pytest.raises(RuntimeError, match="copy failed"):
        import_world_bundle(bundle_path, overwrite_world=True)
    _assert_original()

    monkeypatch.setattr(shutil, "copytree", real_copytree)

    real_merge = wb._merge_dependency_file

    def _fail_merge(*_args, **_kwargs):
        raise RuntimeError("merge failed")

    monkeypatch.setattr(wb, "_merge_dependency_file", _fail_merge)
    with pytest.raises(RuntimeError, match="merge failed"):
        import_world_bundle(bundle_path, overwrite_world=True)
    _assert_original()

    monkeypatch.setattr(wb, "_merge_dependency_file", real_merge)
    real_replace = os.replace

    def _fail_staging_replace(src, dst):
        if str(src).replace("\\", "/").rstrip("/").endswith(".etw-new"):
            raise OSError("replace failed")
        return real_replace(src, dst)

    monkeypatch.setattr(os, "replace", _fail_staging_replace)
    with pytest.raises(OSError, match="replace failed"):
        import_world_bundle(bundle_path, overwrite_world=True)
    _assert_original()
    assert not (worlds / ".export_me.etw-prev").exists()

    monkeypatch.setattr(os, "replace", real_replace)
    done = import_world_bundle(bundle_path, overwrite_world=True)
    assert done["world_id"] == "export_me"
    assert dest.is_dir()
    assert not marker.exists()
    assert "Export Me" in cfg.read_text(encoding="utf-8")
    assert not (worlds / ".export_me.etw-new").exists()
    assert not (worlds / ".export_me.etw-prev").exists()


def test_import_rejects_zip_slip(isolated_bundle, monkeypatch):
    outside = isolated_bundle / "outside.txt"
    extract_root = isolated_bundle / "extract_root"
    extract_root.mkdir()

    class _FixedTemp:
        def __init__(self, *args, **kwargs):
            self.name = str(extract_root)

        def __enter__(self):
            return self.name

        def __exit__(self, *exc):
            return False

    monkeypatch.setattr("engine.studio.world_bundle.tempfile.TemporaryDirectory", _FixedTemp)

    bundle = isolated_bundle / "slip.etw"
    with zipfile.ZipFile(bundle, "w") as zf:
        zf.writestr(
            "manifest.json",
            json.dumps({"format": "etw", "version": 1, "world_id": "slip"}),
        )
        zf.writestr("world/config.json", json.dumps({"world_name": "Slip"}))
        info = zipfile.ZipInfo("../outside.txt")
        zf.writestr(info, "pwned")

    with pytest.raises(ValueError, match="Unsafe path"):
        import_world_bundle(bundle, target_world_id="slipped_world")
    assert not outside.is_file()
    assert not any(extract_root.rglob("outside.txt"))
    assert not (isolated_bundle / "worlds" / "slipped_world").exists()

    abs_target = isolated_bundle / "abs_outside.txt"
    bundle_abs = isolated_bundle / "slip_abs.etw"
    with zipfile.ZipFile(bundle_abs, "w") as zf:
        zf.writestr(
            "manifest.json",
            json.dumps({"format": "etw", "version": 1, "world_id": "slip"}),
        )
        zf.writestr("world/config.json", json.dumps({"world_name": "Slip"}))
        info = zipfile.ZipInfo(abs_target.resolve().as_posix())
        zf.writestr(info, "pwned")

    with pytest.raises(ValueError, match="Unsafe path"):
        import_world_bundle(bundle_abs, target_world_id="slipped_abs")
    assert not abs_target.is_file()
    assert not (isolated_bundle / "worlds" / "slipped_abs").exists()


def test_etw_upload_rejects_body_over_studio_cap(monkeypatch):
    import asyncio

    from fastapi import HTTPException

    from api.routers import studio as studio_mod

    monkeypatch.setattr(wb, "MAX_WORLD_BUNDLE", 8)
    called = []
    monkeypatch.setattr(
        "engine.studio.world_bundle.import_world_bundle",
        lambda *a, **k: called.append(True),
    )

    class _Upload:
        filename = "world.etw"

        async def read(self, n=-1):
            return b"0123456789"

    async def _go():
        with pytest.raises(HTTPException) as ei:
            await studio_mod.studio_import_world(_Upload())
        assert ei.value.status_code == 413

    asyncio.run(_go())
    assert called == []


def test_a_world_with_music_can_be_imported_again(isolated_bundle, monkeypatch):
    """The export used to succeed and the import refuse anything over 10 MB."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from api.routers import studio as studio_mod

    app = FastAPI()
    app.include_router(studio_mod.router)
    http = TestClient(app)
    prefix = studio_mod.router.prefix
    song = isolated_bundle / "worlds" / "export_me" / "song.mp3"
    song.write_bytes(os.urandom(11 * 1024 * 1024))
    out = http.get(f"{prefix}/world/export_me/export")
    assert out.status_code == 200

    def upload():
        return http.post(
            f"{prefix}/world/import",
            files={"file": ("w.etw", out.content)},
            data={"target_world_id": "again"},
        )

    assert upload().status_code == 200
    assert (isolated_bundle / "worlds" / "again" / "song.mp3").read_bytes() == song.read_bytes()

    monkeypatch.setattr(wb, "MAX_WORLD_BUNDLE", 5 * 1024 * 1024)
    refused = http.get(f"{prefix}/world/export_me/export")
    assert refused.status_code == 413
    assert "not exported" in refused.json()["detail"]


def test_import_works_where_only_a_chat_left_a_folder(isolated_bundle):
    bundle = isolated_bundle / "w.etw"
    export_world_bundle("export_me", bundle)
    shutil.rmtree(isolated_bundle / "worlds" / "export_me")
    cs.world_characters_dir("export_me")  # what opening a chat of a missing world does
    assert import_world_bundle(bundle)["world_id"] == "export_me"
    with pytest.raises(FileExistsError):
        import_world_bundle(bundle)


def test_import_keeps_my_cards_and_gives_the_world_its_own(isolated_bundle):
    lib = isolated_bundle / "library" / "techniques.json"
    cs.save_world_patch("export_me", "npc", "npc", {"home_location": "Mill"})
    bundle = isolated_bundle / "w.etw"
    export_world_bundle("export_me", bundle)
    same = import_world_bundle(bundle, "same")
    assert same["world_copies"] == [] and not any(same["kept"].values())
    assert not cs.load_world_entry("same", "npc").get("is_override")

    cs.save_library_character("npc", {"name": "My NPC", "personality": "Grim."})
    lib.write_text(json.dumps({"flame": {"name": "My Flame"}}), encoding="utf-8")
    out = import_world_bundle(bundle, "other")
    assert out["world_copies"] == ["npc"]
    assert out["kept"]["techniques"] == ["flame"]
    card = cs.load_character("other", "npc")
    assert (card["name"], card["personality"], card["home_location"]) == ("NPC", "Friendly.", "Mill")
    assert cs.load_library_character("npc")["name"] == "My NPC"
    assert cs.load_character("export_me", "npc")["name"] == "My NPC"
    assert json.loads(lib.read_text(encoding="utf-8"))["flame"]["name"] == "My Flame"
