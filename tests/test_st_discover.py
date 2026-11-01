"""Discovery of SillyTavern extension folders from an install or user-data path."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from engine.extensions.st_discover import StDiscoverError, discover_extensions


def _ext(folder: Path, name: str, *, requires=None, js: str = "index.js") -> None:
    folder.mkdir(parents=True)
    manifest = {"display_name": name, "js": js, "loading_order": 10}
    if requires is not None:
        manifest["requires"] = requires
    (folder / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    if js:
        (folder / js).write_text("export function init() {}\n", encoding="utf-8")


def test_discover_from_user_data_finds_install_and_local(tmp_path: Path):
    user = tmp_path / "SillyTavern" / "data" / "default-user"
    _ext(user / "extensions" / "local-notes", "Local notes")
    _ext(
        tmp_path / "SillyTavern" / "public" / "scripts" / "extensions" / "third-party" / "quick-reply",
        "Quick reply",
    )
    _ext(
        tmp_path / "SillyTavern" / "public" / "scripts" / "extensions" / "regex",
        "Regex builtin",
    )
    _ext(
        tmp_path / "SillyTavern" / "public" / "scripts" / "extensions" / "third-party" / "server-only",
        "Server only",
        requires=["plugin"],
    )

    found = discover_extensions(str(user))
    names = [row["name"] for row in found["extensions"]]
    assert names == ["local-notes", "quick-reply", "server-only"]
    by_name = {row["name"]: row for row in found["extensions"]}
    assert by_name["quick-reply"]["runnable"] is True
    assert by_name["server-only"]["runnable"] is False
    assert "plugin" in by_name["server-only"]["reason"].lower() or "server" in by_name["server-only"]["reason"].lower()
    assert "regex" not in names


def test_discover_single_extension_folder(tmp_path: Path):
    folder = tmp_path / "my-ext"
    _ext(folder, "Mine")
    found = discover_extensions(str(folder))
    assert len(found["extensions"]) == 1
    assert found["extensions"][0]["display_name"] == "Mine"
    assert found["extensions"][0]["runnable"] is True


def test_discover_rejects_missing_folder(tmp_path: Path):
    with pytest.raises(StDiscoverError):
        discover_extensions(str(tmp_path / "nope"))
