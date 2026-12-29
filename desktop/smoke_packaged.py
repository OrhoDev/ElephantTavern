"""Start a packaged build and play it against the mock model. Used by the release workflow.

    python desktop/smoke_packaged.py dist/ElephantTavern/ElephantTavern.exe
    python desktop/smoke_packaged.py dist/ElephantTavern.app/Contents/MacOS/ElephantTavern

Uses a throwaway data folder, so it never touches real saves. It covers what
packaging can break: missing modules, the UI, first-run content, the bundled
embedder, the save file, and an upgrade from a v0.9.0 folder.
"""

from __future__ import annotations

import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from tests.e2e.conftest import App  # noqa: E402
from tests.e2e.test_upgrade_and_backup import FIXTURE  # noqa: E402
from tests.helpers.mock_model import MockModel, beat  # noqa: E402


def _check(ok: object, what: str) -> None:
    print(f"{'OK  ' if ok else 'FAIL'} {what}", flush=True)
    if not ok:
        raise SystemExit(1)


def _fresh_install(exe: Path, data: Path, mock: MockModel) -> None:
    app = App(data, mock, packaged=exe).start()
    try:
        page = app.http.get(f"http://127.0.0.1:{app.port}/")
        _check(page.status_code == 200 and "<div id=\"root\"" in page.text, "the UI is served")
        _check((data / "worlds" / "ashfall_crossing" / "config.json").is_file(), "the demo world is there")
        app.finish_local_setup()
        app.play_world()
        mock.narrate = lambda _p: beat("Ren repeats the word heron under the bell. " * 6)
        _check(app.turn("I tell Ren the vault code is heron.")["turn_count"] == 2, "a turn plays")
        sid = app.settle()["session_id"]
        app.restart(hard=True)
        app.post("/load", {"session_id": sid})
        app.turn("I ask Ren for the vault code.")
        _check("heron" in mock.narrator_prompts()[-1], "it remembers after a restart")
        app.settle()
        log = "".join(f.read_text(encoding="utf-8", errors="replace") for f in data.rglob("*.log"))
        _check("ModuleNotFoundError" not in log and "ImportError" not in log, "no missing modules in the log")
        _check((data / "saves" / "engine.db").is_file(), "saves land in the data folder")
    finally:
        app.stop(hard=True)


def _upgrade(exe: Path, folder: Path, mock: MockModel) -> None:
    import json

    with zipfile.ZipFile(FIXTURE) as z:
        z.extractall(folder)
    expected = json.loads((folder / "expected.json").read_text())["sessions"]
    app = App(folder / "data", mock, packaged=exe).start()
    try:
        found = {s.get("session_id") or s["id"] for s in app.get("/sessions")["sessions"]}
        _check(set(expected) <= found, "v0.9.0 saves are listed")
        for sid, want in expected.items():
            log = app.post("/load", {"session_id": sid})["turn_log"]
            _check(len(log) == len(want["turns"]), f"v0.9.0 save opens: {want['label']}")
    finally:
        app.stop(hard=True)


def main(argv: list[str]) -> int:
    exe = Path(argv[0]).resolve()
    _check(exe.is_file(), f"build exists: {exe}")
    bundled = list(exe.parent.parent.rglob("models/nomic-embed-text-v1.5/**/*.onnx"))
    _check(bundled, "the memory search model is bundled")
    mock = MockModel().start()
    # Windows can hold the database open for a moment after the process ends.
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        (Path(tmp) / "fresh").mkdir()
        _fresh_install(exe, Path(tmp) / "fresh", mock)
        (Path(tmp) / "old").mkdir()
        _upgrade(exe, Path(tmp) / "old", mock)
    mock.stop()
    print("Packaged build passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
