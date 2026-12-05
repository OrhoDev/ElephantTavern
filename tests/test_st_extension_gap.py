"""Gap report and port checklist for a SillyTavern extension folder."""

from __future__ import annotations

import json
import os
import stat
from pathlib import Path

from engine.extensions.st_gap import (
    FACADE_EXPORTS,
    classify_gap,
    port_checklist,
    scan_extension_dir,
)


def test_facade_files_export_the_names_the_scanner_expects():
    root = Path("frontend/public")

    def facade_file(key: str) -> Path:
        if key == "script.js":
            return root / "script.js"
        if key == "eventemitter.js":
            return root / "lib" / "eventemitter.js"
        if key == "shared.js":
            return root / "scripts" / "extensions" / "shared.js"
        if key == "macro-system.js":
            return root / "scripts" / "macros" / key
        if key.startswith("SlashCommand"):
            return root / "scripts" / "slash-commands" / key
        return root / "scripts" / key

    for key, names in FACADE_EXPORTS.items():
        text = facade_file(key).read_text(encoding="utf-8")
        for name in names:
            assert name in text, f"{key} is missing {name}"


def test_scan_lists_missing_exports_and_writes_a_checklist(tmp_path):
    ext = tmp_path / "sample-ext"
    ext.mkdir()
    (ext / "manifest.json").write_text(json.dumps({"display_name": "Sample", "js": "index.js"}), encoding="utf-8")
    (ext / "index.js").write_text(
        "\n".join([
            "import { setExtensionPrompt, missingHook } from '../../../script.js';",
            "import { saveWorldInfo } from '../../world-info.js';",
            "import { callGenericPopup, Popup } from '../../popup.js';",
            "import { PopupUtils } from '../../popup.js';",
            "import { localHelper } from './helper.js';",
        ]),
        encoding="utf-8",
    )
    (ext / "helper.js").write_text("export function localHelper() { return 1; }\n", encoding="utf-8")

    report = scan_extension_dir(str(ext))
    resolved = {(row.get("export"), row["specifier"]) for row in report["resolved"]}
    assert ("setExtensionPrompt", "../../../script.js") in resolved
    assert ("callGenericPopup", "../../popup.js") in resolved
    assert ("Popup", "../../popup.js") in resolved
    assert any(row.get("via") == "helper.js" for row in report["resolved"])

    missing = {(row.get("export"), row["kind"]) for row in report["missing"]}
    assert ("missingHook", "hook") in missing or ("missingHook", "page") in missing
    assert ("saveWorldInfo", "ledger") in missing
    assert ("PopupUtils", "page") in missing
    assert "Port this extension" in report["checklist"]
    assert "simulation state" in report["checklist"] or "authored lore" in report["checklist"]
    assert classify_gap("../../world-info.js", "saveWorldInfo") == "ledger"
    text = port_checklist(report["missing"])
    assert "Do not write it from the extension" in text


def test_unknown_extension_url_serves_the_public_stub_not_the_last_install(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from api.app import create_app
    from api.routers import st_ext

    other = tmp_path / "third-party" / "st-stepped-thinking"
    other.mkdir(parents=True)
    (other / "index.js").write_text("export const FROM_OTHER = true;\n", encoding="utf-8")
    monkeypatch.setattr(st_ext, "_st_ext_data_dir", lambda: tmp_path)
    monkeypatch.setattr(st_ext, "_mounted", other)

    client = TestClient(create_app())
    response = client.get("/scripts/extensions/quick-reply/index.js")
    assert response.status_code == 200
    assert "FROM_OTHER" not in response.text
    assert "quickReplyApi" in response.text


def test_git_reinstall_replaces_a_read_only_husk(tmp_path, monkeypatch):
    from api.routers import st_ext

    monkeypatch.setattr(st_ext, "_st_ext_data_dir", lambda: tmp_path)
    monkeypatch.setattr(st_ext, "require_localhost", lambda _request: None)
    locked = tmp_path / "third-party" / "demo-ext" / ".git" / "objects" / "pack"
    locked.parent.mkdir(parents=True)
    locked.write_text("old", encoding="utf-8")
    os.chmod(locked, stat.S_IREAD)

    def fake_clone(args, **_kwargs):
        dest = Path(args[-1])
        assert not dest.exists()
        dest.mkdir()
        (dest / "manifest.json").write_text(
            json.dumps({"display_name": "Demo", "js": "index.js"}),
            encoding="utf-8",
        )
        (dest / "index.js").write_text("export const demo = 1;\n", encoding="utf-8")

        class _Proc:
            returncode = 0
            stdout = ""
            stderr = ""

        return _Proc()

    monkeypatch.setattr(st_ext.subprocess, "run", fake_clone)
    entry = st_ext.st_extension_install({"url": "https://github.com/example/demo-ext"}, None)
    assert entry["name"] == "demo-ext"
    installed = tmp_path / "third-party" / "demo-ext"
    assert (installed / "manifest.json").is_file()
    assert not (installed / ".git").exists()


def test_known_facade_export_is_not_missing(tmp_path):
    ext = tmp_path / "quiet"
    ext.mkdir()
    (ext / "manifest.json").write_text("{}", encoding="utf-8")
    (ext / "index.js").write_text(
        "import { generateQuietPrompt } from '/script.js';\n",
        encoding="utf-8",
    )
    report = scan_extension_dir(str(ext))
    assert report["missing"] == []
    assert report["resolved"][0]["export"] == "generateQuietPrompt"


def test_st_extension_registry_st_extra_and_route_collisions(tmp_path, monkeypatch):
    from api.app import create_app
    from api.routers import st_ext
    from api.state import GAME_SESSION

    monkeypatch.setattr(st_ext, "_st_ext_data_dir", lambda: tmp_path)

    ext = tmp_path / "my-ext"
    ext.mkdir()
    (ext / "manifest.json").write_text(
        json.dumps({"display_name": "My Ext", "js": "index.js", "loading_order": 5, "generate_interceptor": "myHook"}),
        encoding="utf-8",
    )
    (ext / "index.js").write_text("import { getContext } from '/scripts/extensions.js';\n", encoding="utf-8")

    entry = st_ext._register_extension_folder(ext, enabled=True)
    assert entry["name"] == "my-ext"
    assert entry["generate_interceptor"] == "myHook"
    loaded_reg = st_ext.load_registry()
    assert len(loaded_reg) == 1 and loaded_reg[0]["name"] == "my-ext"

    prev_ctx = GAME_SESSION.get("context")
    prev_log = GAME_SESSION.get("turn_log")
    try:
        GAME_SESSION["context"] = {
            "history": [{"role": "player", "content": "Hello"}],
            "characters": [{"name": "Ren Carver"}],
            "user_character": "Jordan",
        }
        GAME_SESSION["turn_log"] = [{"turn": 1, "user_input": "Hello"}]
        st_ext.st_facade_notebook({
            "id": "st-facade",
            "section": "chat",
            "patch": {"st_extra": [{"index": 0, "extra": {"memory": "saved summary"}}], "chat_metadata": {"k": "v"}},
        })
        assert GAME_SESSION["turn_log"][-1]["st_extra"][0]["extra"]["memory"] == "saved summary"
        ctx_out = st_ext.st_facade_context()
        assert ctx_out["chat"][0]["extra"]["memory"] == "saved summary"
        assert ctx_out["chat_metadata"]["k"] == "v"
    finally:
        if prev_ctx is None:
            GAME_SESSION.pop("context", None)
        else:
            GAME_SESSION["context"] = prev_ctx
        if prev_log is None:
            GAME_SESSION.pop("turn_log", None)
        else:
            GAME_SESSION["turn_log"] = prev_log

    app = create_app()
    seen_routes = set()
    duplicates = []
    for route in app.routes:
        methods = tuple(sorted(getattr(route, "methods", None) or ()))
        path = getattr(route, "path", None)
        if not path or not methods:
            continue
        for m in methods:
            key = (m, path)
            if key in seen_routes:
                duplicates.append(key)
            seen_routes.add(key)
    assert duplicates == []
