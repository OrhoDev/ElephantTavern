"""Quick pre-release sanity checks for ElephantTavern 0.9.

  python scripts/ship_checklist.py
"""

from __future__ import annotations

import json
import re
import subprocess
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
    if setup.is_file():
        _ok(f"Setup.exe present ({setup.stat().st_size // (1024 * 1024)} MB)")
    else:
        _warn("Setup.exe not in dist/installer (rebuild before publish)")
    if portable.is_file():
        _ok(f"portable zip present ({portable.stat().st_size // (1024 * 1024)} MB)")
    else:
        _warn("portable zip not in dist/installer (rebuild before publish)")

    status = subprocess.check_output(["git", "status", "--short"], cwd=ROOT, text=True)
    junk = [
        line
        for line in status.splitlines()
        if re.search(r"(^\?\? data/|^\?\? worlds/(camp|test|patchworld|verifyworld)|pytest_.*\.txt|kobold_child)", line)
    ]
    if junk:
        _warn("untracked junk still present (do not commit):")
        for line in junk[:12]:
            print(f"       {line}")
    else:
        _ok("no known junk untracked")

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
        _ok(f"release draft present ({notes.relative_to(ROOT)})")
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
