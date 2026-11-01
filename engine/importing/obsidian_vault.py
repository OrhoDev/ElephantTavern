"""Read an Obsidian vault folder into NCE lore entries.

The vault is a directory of markdown on this computer. Obsidian does not have
to be running. Notes become lorebook entries. They are prompt material, not
simulation truth.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Tuple

_SKIP_DIRS = frozenset({
    ".obsidian",
    ".trash",
    ".git",
    "node_modules",
})
_WIKILINK_RE = re.compile(r"\[\[([^\[\]|#]+)(?:#[^\[\]|]*)?(?:\|([^\[\]]*))?\]\]")
_TAG_INLINE_RE = re.compile(r"(?<!\w)#([A-Za-z][\w/-]{1,40})")
_MAX_NOTES = 400
_MAX_CONTENT = 6000
_MAX_KEYS = 24


class ObsidianVaultError(ValueError):
    pass


def _clean_key(raw: str) -> str:
    text = str(raw or "").replace("_", " ").replace("-", " ").strip()
    text = re.sub(r"\s+", " ", text)
    return text[:80]


def _split_frontmatter(text: str) -> Tuple[str, str]:
    if not text.startswith("---"):
        return "", text
    end = text.find("\n---", 3)
    if end < 0:
        return "", text
    raw = text[4:end]
    body = text[end + 4:]
    if body.startswith("\n"):
        body = body[1:]
    return raw, body


def _yaml_list(block: str, key: str) -> List[str]:
    """Pull a simple tags/aliases list. Inline [a, b] or a dashed block."""
    out: List[str] = []
    inline = re.search(rf"(?m)^{re.escape(key)}\s*:\s*\[([^\]]*)\]\s*$", block)
    if inline:
        for part in inline.group(1).split(","):
            item = part.strip().strip("\"'")
            if item:
                out.append(item)
        return out
    lines = block.splitlines()
    grabbing = False
    for line in lines:
        if not grabbing:
            if re.match(rf"^{re.escape(key)}\s*:\s*$", line):
                grabbing = True
            continue
        if re.match(r"^\S", line):
            break
        item = re.sub(r"^\s*-\s*", "", line).strip().strip("\"'")
        if item:
            out.append(item)
    return out


def _note_keys(stem: str, front: str, body: str) -> List[str]:
    keys: List[str] = []
    seen = set()

    def add(raw: str) -> None:
        key = _clean_key(raw)
        low = key.lower()
        if not key or low in seen or len(keys) >= _MAX_KEYS:
            return
        seen.add(low)
        keys.append(key)

    add(stem)
    for item in _yaml_list(front, "aliases") + _yaml_list(front, "tags"):
        add(item)
    for match in _WIKILINK_RE.finditer(body):
        add(match.group(1))
    for match in _TAG_INLINE_RE.finditer(body):
        add(match.group(1).replace("/", " "))
    return keys


def _iter_notes(root: Path):
    for path in sorted(root.rglob("*.md")):
        if any(part in _SKIP_DIRS or part.startswith(".") for part in path.relative_to(root).parts[:-1]):
            continue
        if path.name.startswith("."):
            continue
        yield path


def _resolve_vault(path: str) -> Path:
    raw = str(path or "").strip().strip('"')
    if not raw:
        raise ObsidianVaultError("Paste the path to an Obsidian vault folder.")
    root = Path(raw).expanduser()
    try:
        root = root.resolve()
    except OSError as ex:
        raise ObsidianVaultError(f"Cannot read that folder: {ex}") from ex
    if not root.is_dir():
        raise ObsidianVaultError("That path is not a folder.")
    return root


def scan_obsidian_vault(path: str) -> Dict[str, Any]:
    root = _resolve_vault(path)
    notes: List[Dict[str, str]] = []
    for md in _iter_notes(root):
        if len(notes) >= _MAX_NOTES:
            break
        try:
            text = md.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        front, body = _split_frontmatter(text)
        title = _clean_key(md.stem) or md.stem
        if not body.strip() and not front.strip():
            continue
        notes.append({
            "title": title,
            "path": str(md.relative_to(root)).replace("\\", "/"),
        })
    if not notes:
        raise ObsidianVaultError("No markdown notes in that folder.")
    return {
        "root": str(root),
        "counts": {"notes": len(notes)},
        "notes": notes[:40],
        "truncated": len(notes) >= _MAX_NOTES,
    }


def import_obsidian_vault(path: str, *, world_id: str = "standalone") -> Dict[str, Any]:
    preview = scan_obsidian_vault(path)
    root = Path(preview["root"])
    wid = str(world_id or "standalone").strip().lower() or "standalone"
    from engine.authoring import WORLDS_DIR

    world_dir = WORLDS_DIR / wid
    if not world_dir.is_dir():
        raise ObsidianVaultError(f"World {wid!r} does not exist.")

    entries: List[Dict[str, Any]] = []
    for md in _iter_notes(root):
        if len(entries) >= _MAX_NOTES:
            break
        try:
            text = md.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        front, body = _split_frontmatter(text)
        content = body.strip()
        if not content:
            continue
        if len(content) > _MAX_CONTENT:
            content = content[:_MAX_CONTENT].rsplit(" ", 1)[0].strip()
        title = _clean_key(md.stem) or md.stem
        keys = _note_keys(md.stem, front, body)
        entries.append({
            "id": f"obsidian:{md.relative_to(root).as_posix()}",
            "comment": title,
            "keys": keys or [title],
            "content": content,
            "enabled": True,
            "constant": False,
            "insertion_order": 100,
        })
    if not entries:
        raise ObsidianVaultError("Those notes had no text to import.")

    lb_dir = world_dir / "lorebooks"
    lb_dir.mkdir(parents=True, exist_ok=True)
    dest = lb_dir / "obsidian.json"
    payload = {
        "character_key": "obsidian",
        "name": "Obsidian vault",
        "source_path": str(root),
        "entries": entries,
    }
    dest.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    from engine.importing.card_ingestor import _recompile_nce_index

    _recompile_nce_index(wid)
    return {
        "world_id": wid,
        "path": str(dest),
        "counts": {"notes": len(entries)},
        "source": str(root),
    }
