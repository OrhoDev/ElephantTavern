"""Quick pre-release sanity checks for ElephantTavern 0.9.

  python scripts/ship_checklist.py
"""

from __future__ import annotations

import json
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _ok(msg: str) -> None:
    print(f"OK   {msg}")


def _bad(msg: str) -> None:
    print(f"FAIL {msg}")


def _warn(msg: str) -> None:
    print(f"WARN {msg}")


def main() -> int:
    fails = 0

    pkg = json.loads((ROOT / "package.json").read_text(encoding="utf-8"))
    version = str(pkg.get("version") or "")
    if version:
        _ok(f"package.json version={version}")
    else:
        _bad("package.json missing version")
        fails += 1

    remote = subprocess.check_output(
        ["git", "remote", "get-url", "origin"],
        cwd=ROOT,
        text=True,
    ).strip()
    if "ElephantTavern" in remote:
        _ok(f"origin={remote}")
    else:
        _bad(f"origin still old name: {remote}")
        fails += 1

    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    if "github.com/OrhoDev/ElephantTavern" in readme:
        _ok("README points at ElephantTavern")
    else:
        _bad("README still has old repo links")
        fails += 1
    hero = ROOT / "docs" / "media" / "elephanttavern-hero.png"
    if hero.is_file():
        _ok(f"hero image present ({hero.stat().st_size} bytes)")
    else:
        _bad("missing docs/media/elephanttavern-hero.png")
        fails += 1

    dist_index = ROOT / "frontend" / "dist" / "index.html"
    if dist_index.is_file():
        _ok("frontend/dist/index.html shipped for source play")
    else:
        _bad("missing frontend/dist/index.html (rebuild UI before publish)")
        fails += 1

    icon = ROOT / "frontend" / "public" / "icon.png"
    mark = ROOT / "frontend" / "public" / "icon-mark.png"
    ico = ROOT / "frontend" / "public" / "favicon.ico"
    for path in (icon, mark, ico):
        if path.is_file():
            _ok(f"{path.relative_to(ROOT)}")
        else:
            _bad(f"missing {path.relative_to(ROOT)}")
            fails += 1

    setup = ROOT / "dist" / "installer" / "ElephantTavern-Setup-x64.exe"
    portable = ROOT / "dist" / "installer" / "ElephantTavern-portable-x64.zip"
    head_unix = int(
        subprocess.check_output(
            ["git", "log", "-1", "--format=%ct"],
            cwd=ROOT,
            text=True,
        ).strip()
        or "0"
    )

    def _bundle_status(path: Path, label: str) -> None:
        if not path.is_file():
            _warn(f"{label} not in dist/installer (rebuild before publish)")
            return
        size_mb = path.stat().st_size // (1024 * 1024)
        built = datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc)
        if head_unix and path.stat().st_mtime + 1 < head_unix:
            _warn(
                f"{label} is older than HEAD "
                f"({built.strftime('%Y-%m-%d %H:%M UTC')}; rebuild before publish)"
            )
            return
        _ok(f"{label} present ({size_mb} MB)")

    _bundle_status(setup, "Setup.exe")
    _bundle_status(portable, "portable zip")

    status = subprocess.check_output(["git", "status", "--short"], cwd=ROOT, text=True)
    junk = [
        line
        for line in status.splitlines()
        if re.search(
            r"(^\?\? data/|^\?\? worlds/(camp|test|patchworld|verifyworld|session)|"
            r"^\?\? worlds/standalone/(characters|lorebooks)|"
            r"^\?\? library/portraits/|"
            r"^\?\? library/characters/(seraphina|user_default)\.json|"
            r"pytest_.*\.txt|kobold_child)",
            line,
        )
    ]
    if junk:
        _warn("untracked junk still present (do not commit):")
        for line in junk[:12]:
            print(f"       {line}")
    else:
        _ok("no known junk untracked")

    leftover_paths = [
        "library/characters/seraphina.json",
        "library/characters/user_default.json",
        "library/portraits",
        "worlds/session",
        "worlds/standalone/characters",
        "worlds/standalone/lorebooks",
    ]
    unignored = []
    for rel in leftover_paths:
        path = ROOT / rel
        if not path.exists():
            continue
        ignored = subprocess.run(
            ["git", "check-ignore", "-q", rel],
            cwd=ROOT,
        ).returncode == 0
        if not ignored:
            unignored.append(rel)
    if unignored:
        _bad("personal library/world leftovers are not gitignored (do not commit):")
        for rel in unignored:
            print(f"       {rel}")
        fails += 1
    else:
        _ok("personal library/world leftovers are gitignored")

    ahead = subprocess.check_output(
        ["git", "rev-list", "--count", "origin/main..HEAD"],
        cwd=ROOT,
        text=True,
    ).strip()
    if ahead == "0":
        _ok("local main matches origin/main")
    else:
        _warn(f"local is {ahead} commits ahead of origin/main (push before tag)")

    notes = ROOT / "docs" / "release" / f"v{version}-draft.md"
    if notes.is_file():
        draft = notes.read_text(encoding="utf-8")
        if "### Notes" in draft and "(write the release notes)" not in draft:
            _ok(f"release draft present ({notes.relative_to(ROOT)})")
        else:
            _warn(f"release draft is missing notes ({notes.relative_to(ROOT)})")
    else:
        _warn("release draft missing (python scripts/draft_release_notes.py)")

    print()
    if fails:
        print(f"Checklist failed ({fails}).")
        return 1
    print("Checklist passed (warnings are fine until publish).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
