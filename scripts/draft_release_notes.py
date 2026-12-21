"""Draft unpublished GitHub release notes + launch post paste material.

The generated file is not current product status. Do not treat the launch
copy or `/releases/tag/` URL as live until a GitHub Release exists.

  python scripts/draft_release_notes.py
  python scripts/draft_release_notes.py --version 0.9.0
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _package_version() -> str:
    pkg = json.loads((ROOT / "package.json").read_text(encoding="utf-8"))
    return str(pkg.get("version") or "").strip()


def _existing_notes(version: str) -> str:
    """Keep the Notes block already written in the release draft."""
    path = ROOT / "docs" / "release" / f"v{version}-draft.md"
    if not path.is_file():
        return ""
    text = path.read_text(encoding="utf-8")
    match = re.search(
        r"^### Notes\n(.*?)(?=^### |\Z)",
        text,
        re.MULTILINE | re.DOTALL,
    )
    return (match.group(1).strip() if match else "").strip()


def _build(version: str) -> str:
    tag = f"v{version}"
    base = "https://github.com/OrhoDev/ElephantTavern"
    notes = _existing_notes(version) or "(write the release notes)"
    return f"""# ElephantTavern {tag} (unpublished draft)

This file is maintainer paste material. It is not current product status.
There is no GitHub Release for {tag} until a tag is published and assets are attached.

## GitHub release body (paste into Releases after publish)

**ElephantTavern {tag}** — first public desktop cut.

### Download
- Windows: `ElephantTavern-Setup-x64.exe` (preferred) or `ElephantTavern-portable-x64.zip`
- macOS: build from the Release desktop workflow on this tag (arm64 / x64 dmgs)

### Notes
{notes}

### Own these up front
- Chat is bring-your-own-key (or Ollama). The package ships a small local embedder for memory search only — no story model inside the installer.
- Windows builds may be unsigned. SmartScreen: More info → Run anyway.
- One live session per process.
- Closing the last browser page quits the engine after a few seconds.
- Phone pairing is HTTPS on TCP 8443 (Private firewall rule from Setup). Leave Windows Firewall on.

### Links
- Repo: {base}
- README: {base}#readme
- Installer doc: {base}/blob/main/docs/INSTALLER.md
- User Guide: {base}/blob/main/docs/USER_GUIDE.md

---

## Launch post (Reddit / Discord — paste only after the GitHub Release exists)

Title idea: Local AI roleplay that keeps score in a database (SillyTavern cards import)

Body:

ElephantTavern {tag} is ready to announce once the GitHub Release is published.

It is a local AI roleplay app. You bring your own keys (or Ollama). The model writes the scene; Python keeps inventory, place, relations, and the rest in SQLite so long chats stop depending on the model vaguely remembering.

You can Talk with one character, or Play in a world. SillyTavern PNG/JSON cards and folder import work if you already have a library.

After publish, Windows Setup / portable zip: {base}/releases/tag/{tag}

SmartScreen may complain on unsigned builds (More info → Run anyway). No story model is bundled — only a small local embedder for memory search.

Happy to answer questions.

---

## Human checklist before you hit publish
- [ ] `python scripts/ship_checklist.py` is clean enough
- [ ] Rebuild installer from the commit you will tag (if dist/ is stale)
- [ ] Push `main` to origin
- [ ] Tag `{tag}` and push the tag (Release desktop workflow)
- [ ] Attach / confirm Windows assets on the GitHub Release
- [ ] Paste the release body above
- [ ] Film a short real-app clip yourself (Talk + import or memory sticking)
- [ ] Post the launch text somewhere people already hang out — do not bot-spam
"""


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", default="")
    args = parser.parse_args()
    version = (args.version or _package_version()).lstrip("v")
    if not version:
        raise SystemExit("no version in package.json")
    out_dir = ROOT / "docs" / "release"
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"v{version}-draft.md"
    text = _build(version)
    out.write_text(text + "\n", encoding="utf-8")
    print(f"wrote {out.relative_to(ROOT)}")
    print()
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
