"""
Session-scoped NCE overrides (living lore): muted entries after world changes.
"""

from __future__ import annotations

from typing import Any, Dict, Iterable, List, Set

if False:  # pragma: no cover
    from engine.nce.engine import NceEngine


def muted_entry_ids(context: dict | None) -> Set[str]:
    raw = (context or {}).get("nce_muted_entries")
    if isinstance(raw, list):
        return {str(x).strip() for x in raw if str(x).strip()}
    if isinstance(raw, dict):
        return {str(k).strip() for k in raw.keys() if str(k).strip()}
    return set()


def apply_lore_mutes(
    context: dict,
    entry_ids: Iterable[str],
    turn: int,
    *,
    reason: str = "",
    source: str = "analyst",
) -> List[str]:
    """Record lore entry IDs that must not surface in NCE retrieval this session."""
    applied: List[str] = []
    store = context.setdefault("nce_muted_entries", {})
    if not isinstance(store, dict):
        store = {}
        context["nce_muted_entries"] = store
    for raw in entry_ids or []:
        eid = str(raw or "").strip()
        if not eid:
            continue
        store[eid] = {
            "turn": int(turn or 0),
            "reason": str(reason or "").strip() or "lore_invalidate",
            "source": str(source or "analyst"),
        }
        applied.append(eid)
    return applied


def _mention_matches_entry_for_mute(mention: str, entry: Any) -> bool:
    """Stricter matching for analyst lore mutes (avoid short-key over-hits)."""
    m = str(mention or "").strip().lower()
    if len(m) < 2:
        return False
    title = str(getattr(entry, "title", "") or "").strip().lower()
    eid = str(getattr(entry, "id", "") or "").strip().lower()
    if title and m == title:
        return True
    if eid and m == eid:
        return True
    if title and len(title) >= 4 and (m in title or title in m):
        return True
    for key in getattr(entry, "keys", None) or []:
        k = str(key or "").strip().lower()
        if len(k) < 4:
            continue
        if m == k:
            return True
        padded = f" {m} "
        if f" {k} " in padded or m.startswith(f"{k} ") or m.endswith(f" {k}"):
            return True
    return False


def resolve_lore_mentions(
    engine: "NceEngine",
    mentions: Iterable[str],
    *,
    strict: bool = False,
    max_per_mention: int = 2,
) -> List[str]:
    """Resolve free-text mentions (titles, keys) to NCE entry IDs."""
    from engine.nce.intent_prefetch import _token_matches_entry

    ids: List[str] = []
    seen: Set[str] = set()
    for mention in mentions or []:
        m = str(mention or "").strip()
        if not m:
            continue
        hits: List[str] = []
        for entry in getattr(engine, "entries", None) or []:
            if not getattr(entry, "enabled", True):
                continue
            eid = str(getattr(entry, "id", "") or "")
            if not eid or eid in seen or eid in hits:
                continue
            if strict:
                if _mention_matches_entry_for_mute(m, entry):
                    hits.append(eid)
            elif _token_matches_entry(m, entry):
                hits.append(eid)
        if strict and len(hits) > max_per_mention:
            hits = hits[:max_per_mention]
        for eid in hits:
            if eid not in seen:
                seen.add(eid)
                ids.append(eid)
    return ids


def merge_mute_maps(base: dict | None, overlay: dict | None) -> dict:
    out = dict(base) if isinstance(base, dict) else {}
    if isinstance(overlay, dict):
        out.update(overlay)
    return out
