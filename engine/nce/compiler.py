"""
NCE Compiler - load LoreEntry from disk, chunk, build adjacency graph.

Sources:
- `worlds/<id>/lorebooks/*.json` (ST-style entries from card import).
- `worlds/<id>/world.json` sections (synthetic entries marked constant).
- `worlds/<id>/world_lore.json` (optional future authored bundle).

Output: a serialisable `nce_index.json` artifact containing entries + chunks +
adjacency. The FTS5 search index itself is rebuilt in-memory at load time
(see `engine.nce.index`) and is NOT persisted.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any, Dict, Iterable, List, Tuple

from engine.nce.models import GraphEdge, GraphNode, LoreChunk, LoreEntry

PARAGRAPH_SPLIT = re.compile(r"\n\n+")
INDEX_FORMAT_VERSION = 2


def _stable_id(prefix: str, payload: str) -> str:
    h = hashlib.sha1(payload.encode("utf-8", errors="ignore")).hexdigest()[:10]
    return f"{prefix}::{h}"


def _estimate_tokens(text: str) -> int:
    """Rough char-based token estimate. ~4 chars per token average for English."""
    if not text:
        return 0
    return max(1, len(text) // 4)


def _chunk_entry(entry: LoreEntry) -> List[LoreChunk]:
    parts = [p.strip() for p in PARAGRAPH_SPLIT.split(entry.content or "") if p.strip()]
    if not parts:
        return []
    chunks: List[LoreChunk] = []
    for i, para in enumerate(parts):
        chunks.append(
            LoreChunk(
                chunk_id=f"{entry.id}#{i}",
                parent_entry_id=entry.id,
                text=para,
                token_count=_estimate_tokens(para),
            )
        )
    return chunks


_CAP_TOKEN = r"[A-Z][A-Za-z0-9'’]*(?:-[A-Z][A-Za-z0-9'’]*)*"
_NAME_SPAN_RE = re.compile(rf"\b{_CAP_TOKEN}(?:\s+{_CAP_TOKEN}){{0,3}}\b")
_NAME_STOPS = frozenset({"the", "a", "an"})


def _strip_possessive(token: str) -> str:
    return re.sub(r"['’]s$", "", str(token or ""), flags=re.IGNORECASE).strip(" .,-")


def _name_keys_from_text(text: str) -> List[str]:
    """Capitalized name spans inside canon text, for keyword activation.

    Field names like ``factions`` never appear in play. ``Guild`` and
    ``Free Company`` do. Sentence starters ``The`` / ``A`` / ``An`` are dropped,
    and tokens shorter than 3 characters are skipped.
    """
    keys: List[str] = []
    seen: set[str] = set()
    for match in _NAME_SPAN_RE.finditer(text or ""):
        parts = [_strip_possessive(part) for part in match.group(0).split()]
        while parts and parts[0].lower() in _NAME_STOPS:
            parts.pop(0)
        parts = [part for part in parts if len(part) >= 3 and part.lower() not in _NAME_STOPS]
        if not parts:
            continue
        span = " ".join(parts)
        key = span.lower()
        if key in seen:
            continue
        seen.add(key)
        keys.append(span)
    return keys


def _merge_activation_keys(*groups: Iterable[str]) -> List[str]:
    out: List[str] = []
    seen: set[str] = set()
    for group in groups:
        for raw in group:
            key = str(raw or "").strip()
            if len(key) < 3:
                continue
            folded = key.lower()
            if folded in seen or folded in _NAME_STOPS:
                continue
            seen.add(folded)
            out.append(key)
    return out


def _coerce_keys(raw: Any) -> List[str]:
    if raw is None:
        return []
    if isinstance(raw, str):
        items = [raw]
    elif isinstance(raw, list):
        items = raw
    else:
        return []
    return [str(k).strip() for k in items if str(k).strip()]


def _entry_from_lorebook(raw: Dict[str, Any], char_key: str) -> LoreEntry | None:
    if not isinstance(raw, dict):
        return None
    if not raw.get("enabled", True):
        return None
    content = (raw.get("content") or "").strip()
    if not content:
        return None
    keys = _coerce_keys(raw.get("keys") or raw.get("key"))
    title = (raw.get("comment") or raw.get("name") or "").strip()
    if not title:
        # Synthesise a display title from the first key so diagnostics and
        # in-prompt section labels read naturally (e.g. "Crimson Blade" not
        # "crimson blade").
        title = keys[0].title() if keys else f"{char_key} entry"
    # An authored title with no keys is unreachable. Use the title so the
    # entry fires when someone says that name.
    if not keys and title and title != f"{char_key} entry":
        keys = [title]
    raw_id = str(raw.get("id") or "").strip()
    if not raw_id:
        raw_id = _stable_id(f"lb:{char_key}", title + "|" + content[:200])
    return LoreEntry(
        id=raw_id,
        title=title,
        keys=keys,
        content=content,
        enabled=True,
        constant=bool(raw.get("constant", False)),
        insertion_order=int(raw.get("insertion_order") or raw.get("insertionOrder") or 100),
        group=str(raw.get("group") or "").strip(),
        source=f"lorebook:{char_key}",
    )


def _load_lorebook_entries(world_path: Path) -> List[LoreEntry]:
    out: List[LoreEntry] = []
    lb_dir = world_path / "lorebooks"
    if not lb_dir.is_dir():
        return out
    for path in sorted(lb_dir.glob("*.json")):
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(data, dict):
            continue
        char_key = str(data.get("character_key") or path.stem)
        for ent in data.get("entries") or []:
            le = _entry_from_lorebook(ent, char_key)
            if le is not None:
                out.append(le)
    return out


def _load_world_section_entries(world_path: Path) -> List[LoreEntry]:
    """
    Convert flat world.json string fields and nested `sections` into LoreEntry
    objects. ``setting`` and ``description`` stay always-on. Other fields keep
    the field name as a key and also the capitalized names in the text.
    """
    out: List[LoreEntry] = []
    path = world_path / "world.json"
    if not path.is_file():
        return out
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError):
        return out
    if not isinstance(data, dict):
        return out

    # Top-level string fields:
    # - `setting` and `description` are world premise → constant.
    # - Everything else is keyword-gated on the field name plus the names
    #   written in the text (Guild, Free Company), not the field name alone.
    constant_top_level = {"setting", "description"}
    for key, val in data.items():
        if key in {"sections", "intro_message", "world_name"}:
            continue
        if isinstance(val, str) and val.strip():
            entry_id = _stable_id(f"world:{key}", val[:200])
            is_constant = key in constant_top_level
            body = val.strip()
            out.append(LoreEntry(
                id=entry_id,
                title=key.replace("_", " ").title(),
                keys=_merge_activation_keys([key.replace("_", " ")], _name_keys_from_text(body)),
                content=body,
                enabled=True,
                constant=is_constant,
                insertion_order=200 if is_constant else 150,
                group="",
                source=f"world:{key}",
            ))

    # Nested sections (Studio writes lore_chunks here)
    sections = data.get("sections")
    if isinstance(sections, dict):
        for sk, sv in sections.items():
            if not isinstance(sv, str) or not sv.strip():
                continue
            entry_id = _stable_id(f"world:section:{sk}", sv[:200])
            is_chunk = str(sk).startswith("chunk_")
            out.append(LoreEntry(
                id=entry_id,
                title=str(sk).replace("_", " ").title(),
                keys=[],
                content=sv.strip(),
                # chunk_* sections are baseline world premise; mark constant.
                enabled=True,
                constant=True,
                insertion_order=180 if is_chunk else 190,
                group="",
                source=f"world:section:{sk}",
            ))
    return out


def _load_world_lore_bundle(world_path: Path) -> List[LoreEntry]:
    """Optional `worlds/<id>/world_lore.json` for non-character authored entries."""
    path = world_path / "world_lore.json"
    if not path.is_file():
        return []
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError):
        return []
    out: List[LoreEntry] = []
    entries = data.get("entries") if isinstance(data, dict) else None
    if not isinstance(entries, list):
        return out
    for ent in entries:
        le = _entry_from_lorebook(ent, "world")
        if le is not None:
            le.source = "world_lore"
            out.append(le)
    return out


def _build_adjacency(entries: List[LoreEntry]) -> Dict[str, GraphNode]:
    """Edge A -> B when A's content contains any of B's keys or B's title."""
    nodes: Dict[str, GraphNode] = {e.id: GraphNode(entry_id=e.id) for e in entries}
    if not entries:
        return nodes

    targets: List[Tuple[LoreEntry, List[str]]] = []
    for e in entries:
        toks = list({t.lower() for t in (e.keys or []) + [e.title] if t and len(t) >= 3})
        if toks:
            targets.append((e, toks))

    for src in entries:
        body = (src.content or "").lower()
        if not body:
            continue
        for tgt, toks in targets:
            if tgt.id == src.id:
                continue
            matched = sum(1 for tok in toks if tok in body)
            if not matched:
                continue
            # An entry that names its neighbour several ways is more strongly
            # related than one with a single passing mention. Multi-hop walks
            # multiply these, so the floor stays high enough that a two-hop
            # path is still reachable.
            weight = min(1.0, 0.7 + 0.15 * (matched - 1))
            nodes[src.id].edges.append(GraphEdge(target_id=tgt.id, weight=weight))
    return nodes


def _gather_lore_mtime(world_path: Path) -> float:
    """Highest mtime across all lore source files (for staleness check)."""
    paths: List[Path] = []
    wj = world_path / "world.json"
    if wj.is_file():
        paths.append(wj)
    wl = world_path / "world_lore.json"
    if wl.is_file():
        paths.append(wl)
    lb_dir = world_path / "lorebooks"
    if lb_dir.is_dir():
        paths.extend(sorted(lb_dir.glob("*.json")))
    if not paths:
        return 0.0
    return max(p.stat().st_mtime for p in paths)


def compile_world(world_path: Path) -> Dict[str, Any]:
    """
    Build the in-memory NCE catalog for one world. Returns a serialisable dict
    that callers can either persist to disk or feed straight into `NceEngine`.
    """
    entries: List[LoreEntry] = []
    entries.extend(_load_world_section_entries(world_path))
    entries.extend(_load_world_lore_bundle(world_path))
    entries.extend(_load_lorebook_entries(world_path))

    # Stable ID dedupe - last writer wins (lorebooks override world fallback).
    by_id: Dict[str, LoreEntry] = {}
    for e in entries:
        by_id[e.id] = e
    final_entries = list(by_id.values())

    chunks: List[LoreChunk] = []
    for e in final_entries:
        chunks.extend(_chunk_entry(e))

    graph = _build_adjacency(final_entries)

    payload: Dict[str, Any] = {
        "format_version": INDEX_FORMAT_VERSION,
        "source_mtime": _gather_lore_mtime(world_path),
        "entries": [e.__dict__ for e in final_entries],
        "chunks": [c.__dict__ for c in chunks],
        "adjacency": {
            nid: [edge.__dict__ for edge in node.edges]
            for nid, node in graph.items()
        },
    }
    return payload


def write_index(world_path: Path, payload: Dict[str, Any]) -> Path:
    from engine.atomic_io import write_json_atomic

    out = write_json_atomic(world_path / "nce_index.json", payload)
    return out


def read_index(world_path: Path) -> Dict[str, Any] | None:
    p = world_path / "nce_index.json"
    if not p.is_file():
        return None
    try:
        with open(p, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    if int(data.get("format_version") or 0) != INDEX_FORMAT_VERSION:
        return None
    return data


def is_stale(world_path: Path, payload: Dict[str, Any] | None) -> bool:
    if payload is None:
        return True
    cached_mtime = float(payload.get("source_mtime") or 0.0)
    return _gather_lore_mtime(world_path) > cached_mtime + 1e-3


def deserialize_entries(payload: Dict[str, Any]) -> Tuple[List[LoreEntry], List[LoreChunk], Dict[str, GraphNode]]:
    entries = [LoreEntry(**e) for e in payload.get("entries") or []]
    chunks = [LoreChunk(**c) for c in payload.get("chunks") or []]
    adj_raw = payload.get("adjacency") or {}
    graph: Dict[str, GraphNode] = {}
    for nid, edges in adj_raw.items():
        graph[nid] = GraphNode(
            entry_id=nid,
            edges=[GraphEdge(**e) for e in edges or []],
        )
    return entries, chunks, graph
