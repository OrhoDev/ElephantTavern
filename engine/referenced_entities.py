"""
Lane R - off-scene entity blurbs on mention (lexical/FTS primary, optional semantic fallback).
"""

from __future__ import annotations

import logging
import re
import threading
from typing import Any, Dict, List, Optional, Set, Tuple

from engine.inventory import item_prompt_blurb
from engine.catalog_text import compile_technique_description, format_status_blurb
from engine.embedding import embed_text, probe_embedder
from engine.embedding import cosine_similarity
from engine.relationship_context import relationship_bridge_suffix
from engine.location import (
    build_roster_location_map,
    lookup_roster_location,
    off_scene_location_clause,
)

logger = logging.getLogger(__name__)

SEMANTIC_THRESHOLD = 0.72
SEMANTIC_MAX_HITS = 2
MIN_TOKEN_LEN = 3
MIN_SEMANTIC_SCAN_CHARS = 12

_warm_lock = threading.Lock()
_warm_started: Set[str] = set()

_LOCATION_SKIP_KEYS = frozenset({"intro_message", "sections", "setting"})
_LOCATION_SKIP_PREFIXES = ("lorebook:",)


def _trim(text: str, limit: int) -> str:
    t = " ".join((text or "").split())
    if len(t) <= limit:
        return t
    cut = t[: limit - 1]
    # Whole words only. A script without spaces is cut where it is.
    return (cut.rsplit(" ", 1)[0] if " " in cut[limit // 2 :] else cut).rstrip(" ,;:") + "…"


def _character_blurb(data: dict) -> str:
    appearance = (data.get("appearance") or "").strip()
    if appearance:
        return _trim(appearance, 120)
    psych = (data.get("personality") or "").strip()
    return _trim(psych, 120)


def _technique_blurb(title: str, desc: str) -> str:
    first = compile_technique_description({"description": desc or title})
    body = first or title
    return _trim(f"{title} - {body}" if body != title else title, 100)


def _location_blurb(key: str, value: Any) -> str:
    title = str(key).replace("section_", "").replace("_", " ").strip() or str(key)
    if isinstance(value, str):
        snippet = _trim(value, 200)
    else:
        snippet = _trim(str(value), 200)
    return _trim(f"{title} - {snippet}", 220) if snippet else title


class ReferencedEntityIndex:
    """Catalog of mentionable off-scene entities built from world roster + catalogs."""

    def __init__(self) -> None:
        self.entries: List[Dict[str, Any]] = []
        self._emb_cache: Dict[str, Optional[List[float]]] = {}

    @classmethod
    def build(cls, state) -> "ReferencedEntityIndex":
        idx = cls()
        idx._index_characters(getattr(state, "characters", None) or {})
        idx._index_techniques(
            getattr(state, "techniques_catalog", None) or getattr(state, "techniques", None) or {}
        )
        idx._index_items(getattr(state, "items_catalog", None) or {})
        idx._index_statuses(getattr(state, "status_catalog", None) or {})
        idx._index_structured_locations(getattr(state, "locations", None) or [])
        idx._index_factions(getattr(state, "factions", None) or [])
        idx._index_locations(getattr(state, "world_rules", None) or {})
        return idx

    def _index_factions(self, factions: list) -> None:
        from engine.factions import faction_summary

        rows = [row for row in factions if isinstance(row, dict)] if isinstance(factions, list) else []
        for row in rows:
            self._add(
                kind="faction",
                entity_id=str(row["id"]),
                names=[row["name"], row["id"]],
                blurb=faction_summary(row, rows),
                extra={"faction": row},
            )

    def _add(
        self,
        *,
        kind: str,
        entity_id: str,
        names: List[str],
        blurb: str,
        extra: Optional[dict] = None,
    ) -> None:
        clean_names = []
        seen: Set[str] = set()
        for n in names:
            s = str(n or "").strip()
            if not s:
                continue
            low = s.lower()
            if low in seen:
                continue
            seen.add(low)
            clean_names.append(s)
        blurb = (blurb or "").strip()
        if not clean_names or not blurb:
            return
        self.entries.append(
            {
                "kind": kind,
                "id": entity_id,
                "names": clean_names,
                "blurb": blurb,
                **(extra or {}),
            }
        )

    def _index_characters(self, roster: dict) -> None:
        for cid, data in roster.items():
            if not isinstance(data, dict):
                continue
            name = (data.get("name") or cid or "").strip()
            names = [name, str(cid)]
            for alias in data.get("aliases") or []:
                if isinstance(alias, str):
                    names.append(alias)
            tags = data.get("tags")
            if isinstance(tags, list):
                names.extend(str(t) for t in tags if str(t).strip())
            self._add(
                kind="character",
                entity_id=str(cid),
                names=names,
                blurb=_character_blurb(data),
                extra={"card": data},
            )

    def _index_techniques(self, techniques: dict) -> None:
        for title, val in (techniques or {}).items():
            t = str(title or "").strip()
            if not t:
                continue
            names = [t]
            if isinstance(val, dict):
                display = str(val.get("name") or t).strip()
                if display:
                    names.append(display)
                for tag in val.get("tags") or []:
                    if isinstance(tag, str) and str(tag).strip():
                        names.append(str(tag).strip())
                desc = compile_technique_description(val)
            else:
                desc = str(val or "")
            names.append(t.split(":", 1)[0])
            self._add(
                kind="technique",
                entity_id=t,
                names=names,
                blurb=_technique_blurb(names[0] if names else t, desc),
            )

    def _index_statuses(self, catalog: dict) -> None:
        for sid, entry in (catalog or {}).items():
            if isinstance(entry, dict):
                data = entry
            else:
                data = {"id": sid, "name": sid, "description": str(entry or "")}
            name = str(data.get("name") or sid or "").strip()
            blurb = format_status_blurb(data)
            if not blurb:
                continue
            names = [name, str(data.get("id") or sid)]
            for tag in data.get("tags") or []:
                if isinstance(tag, str) and str(tag).strip():
                    names.append(str(tag).strip())
            self._add(kind="status", entity_id=str(data.get("id") or sid), names=names, blurb=_trim(blurb, 160))

    def _index_items(self, catalog: dict) -> None:
        for iid, entry in (catalog or {}).items():
            if not isinstance(entry, dict):
                continue
            name = (entry.get("name") or iid or "").strip()
            blurb = item_prompt_blurb(entry)
            if not blurb:
                continue
            names = [name, str(iid)]
            for tag in entry.get("tags") or []:
                if isinstance(tag, str):
                    names.append(tag)
            self._add(kind="item", entity_id=str(iid), names=names, blurb=_trim(blurb, 120))

    def _index_structured_locations(self, locations: list) -> None:
        from engine.location.place_facts import place_details_sentence

        for raw in locations or []:
            if not isinstance(raw, dict):
                continue
            name = str(raw.get("name") or "").strip()
            if not name:
                continue
            desc = str(raw.get("description") or "").strip()
            parent = str(raw.get("parent") or "").strip()
            if desc:
                blurb = _trim(desc, 220)
            elif parent:
                blurb = _trim(f"{name} — part of {parent}", 220)
            else:
                blurb = name
            details = place_details_sentence(raw)
            if details:
                blurb = f"{blurb if blurb[-1] in '.!?…' else blurb + '.'} {details}"
            loc_id = str(raw.get("id") or name).strip() or name
            self._add(
                kind="location",
                entity_id=loc_id,
                names=[name, loc_id],
                blurb=blurb,
            )

    def _index_locations(self, world_rules: dict) -> None:
        for key, value in (world_rules or {}).items():
            sk = str(key or "").strip()
            if not sk or sk in _LOCATION_SKIP_KEYS:
                continue
            if any(sk.startswith(p) for p in _LOCATION_SKIP_PREFIXES):
                continue
            if not isinstance(value, str) or not value.strip():
                continue
            title = sk.replace("section_", "").replace("_", " ")
            self._add(
                kind="location",
                entity_id=sk,
                names=[title, sk],
                blurb=_location_blurb(sk, value),
            )

    def _entry_embedding(
        self,
        ent: dict,
        config: Optional[dict],
        *,
        allow_fetch: bool = True,
    ) -> Optional[List[float]]:
        key = f"{ent.get('kind')}::{ent.get('id')}"
        if key in self._emb_cache:
            return self._emb_cache[key]
        if not allow_fetch:
            return None
        text = f"{ent['kind']} {ent['names'][0]}: {ent['blurb']}"
        self._emb_cache[key] = embed_text(text, config)
        return self._emb_cache[key]

    def cached_embedding_count(self) -> int:
        return sum(1 for v in self._emb_cache.values() if v)

    def warm_embeddings_sync(self, config: Optional[dict]) -> int:
        """Precompute entity embeddings (background or startup). Returns count warmed."""
        warmed = 0
        for ent in self.entries:
            key = f"{ent.get('kind')}::{ent.get('id')}"
            if key in self._emb_cache and self._emb_cache[key] is not None:
                continue
            vec = self._entry_embedding(ent, config, allow_fetch=True)
            if vec:
                warmed += 1
        return warmed


def schedule_referenced_entity_embedding_warm(state) -> None:
    """Background-fill embedding cache so semantic Lane R never blocks turns."""
    if not probe_embedder(getattr(state, "config", None)):
        return
    index = getattr(state, "_referenced_entity_index", None)
    if index is None or not index.entries:
        return
    world_key = str(getattr(state, "world_path", "") or getattr(state, "world_name", "") or "default")
    with _warm_lock:
        if world_key in _warm_started:
            return
        _warm_started.add(world_key)

    config = getattr(state, "config", None)

    def _run() -> None:
        try:
            n = index.warm_embeddings_sync(config)
            if n:
                logger.info("[referenced_entities] warmed %s embeddings for %s", n, world_key)
        except Exception as ex:
            logger.warning("[referenced_entities] embedding warm failed: %s", ex)

    threading.Thread(
        target=_run,
        daemon=True,
        name=f"ref-entity-embed-{world_key[:24]}",
    ).start()


def clear_referenced_entity_warm(state=None) -> None:
    """Allow a later load of this world to schedule embedding warm again."""
    if state is None:
        with _warm_lock:
            _warm_started.clear()
        return
    world_key = str(getattr(state, "world_path", "") or getattr(state, "world_name", "") or "default")
    with _warm_lock:
        _warm_started.discard(world_key)


def _whole_word_match(name: str, text: str) -> bool:
    n = str(name or "").strip()
    if len(n) < MIN_TOKEN_LEN:
        return False
    try:
        return bool(re.search(rf"\b{re.escape(n)}\b", text, flags=re.IGNORECASE))
    except re.error:
        return n.lower() in text.lower()


def _names_match_fuzzy(a: str, b: str) -> bool:
    """Whole words only: ``Ren`` is ``Ren Carver``, ``Ann`` is not ``Joanna``."""
    from engine.analyst.extract import names_overlap

    return names_overlap(a, b)


def _in_active_scene(entry: dict, scene_chars: list) -> bool:
    for c in scene_chars:
        if not isinstance(c, dict):
            continue
        cname = str(c.get("name") or "").strip()
        cid = str(c.get("character_id") or c.get("char_id") or "").strip()
        for n in entry.get("names") or []:
            if _names_match_fuzzy(n, cname):
                return True
            if cid and str(n).lower() == cid.lower():
                return True
    eid = str(entry.get("id") or "").lower()
    for c in scene_chars:
        if not isinstance(c, dict):
            continue
        cid = str(c.get("character_id") or c.get("char_id") or "").strip().lower()
        if eid and cid == eid:
            return True
    return False


def _shared_live_relations(context: dict) -> list:
    try:
        from engine.memory_store import get_active_relations
        from engine.relation_visibility import shared_prompt_relations

        return shared_prompt_relations(
            get_active_relations(context.get("memory_session_id"), context) or [],
            context,
        )
    except Exception:
        return []


def _relationship_bridge(target_name: str, scene_chars: list, live_rows=None) -> str:
    return relationship_bridge_suffix(target_name, scene_chars, live_rows=live_rows)


def _off_scene_character_line(
    ent: dict,
    scene_chars: list,
    roster_locations: Optional[Dict[str, str]] = None,
    live_rows=None,
) -> str:
    name = ent["names"][0]
    loc = lookup_roster_location(name, roster_locations or {})
    line = f"{name} - {ent['blurb']}{off_scene_location_clause(loc)}"
    return line + _relationship_bridge(name, scene_chars, live_rows)


def _lexical_match(
    scan: str,
    index: ReferencedEntityIndex,
    scene_chars: list,
    roster_locations: Optional[Dict[str, str]] = None,
    live_rows=None,
) -> List[Dict[str, Any]]:
    hits: List[Dict[str, Any]] = []
    seen: Set[str] = set()
    lower = scan.lower()
    for ent in index.entries:
        key = f"{ent['kind']}::{ent['id']}"
        if key in seen:
            continue
        if ent["kind"] == "character" and _in_active_scene(ent, scene_chars):
            continue
        matched_name = ""
        source = ""
        for name in ent["names"]:
            n = str(name).strip()
            if len(n) >= MIN_TOKEN_LEN:
                if _whole_word_match(n, scan):
                    matched_name = n
                    source = "lexical_whole_word"
                    break
            if len(n) >= 6 and _names_match_fuzzy(n, scan) and n.lower() in lower:
                matched_name = n
                source = "lexical_fuzzy"
                break
        if not matched_name:
            continue
        seen.add(key)
        line = ent["blurb"]
        if ent["kind"] == "character":
            line = _off_scene_character_line(ent, scene_chars, roster_locations, live_rows)
        hits.append(
            {
                "kind": ent["kind"],
                "id": ent["id"],
                "line": f"[{ent['kind']}] {line}",
                "source": source,
                "matched": matched_name,
                "score": 1.0,
            }
        )
    return hits


def _fts_catalog_hits(
    state,
    scan: str,
    scene_technique_titles: Set[str],
    top_k: int = 3,
) -> List[Dict[str, Any]]:
    retriever = getattr(state, "retriever", None)
    if not retriever or not hasattr(retriever, "retrieve_mentioned"):
        return []
    docs = retriever.retrieve_mentioned(scan, top_k=top_k)
    hits: List[Dict[str, Any]] = []
    techniques = getattr(state, "techniques", None) or {}
    tech_catalog = getattr(state, "techniques_catalog", None) or {}
    items = getattr(state, "items_catalog", None) or {}
    statuses = getattr(state, "status_catalog", None) or {}
    for doc in docs:
        kind = str(doc.get("source_type") or "technique").strip() or "technique"
        title = str(doc.get("title") or "").strip()
        display = str(doc.get("name") or title).strip()
        if not title:
            continue
        if kind == "technique" and (
            title in scene_technique_titles or display in scene_technique_titles
        ):
            continue
        if kind == "technique":
            entry = tech_catalog.get(title)
            if isinstance(entry, dict):
                desc = compile_technique_description(entry)
            else:
                desc = techniques.get(title, "") or ""
                desc = desc if isinstance(desc, str) else str(desc)
            blurb = _technique_blurb(display or title, desc)
        elif kind == "item":
            entry = items.get(title) if isinstance(items.get(title), dict) else {}
            blurb = _trim(item_prompt_blurb(entry) or display or title, 120)
        elif kind == "status":
            entry = statuses.get(title) if isinstance(statuses.get(title), dict) else {}
            blurb = _trim(format_status_blurb(entry) or display or title, 160)
        else:
            continue
        hits.append(
            {
                "kind": kind,
                "id": title,
                "line": f"[{kind}] {blurb}",
                "source": "fts",
                "matched": display or title,
                "score": float(doc.get("score") or 0.0),
            }
        )
    return hits


def _semantic_hits(
    index: ReferencedEntityIndex,
    scan: str,
    scene_chars: list,
    existing_ids: Set[str],
    max_hits: int,
    config: Optional[dict],
    roster_locations: Optional[Dict[str, str]] = None,
    live_rows=None,
) -> List[Dict[str, Any]]:
    if len((scan or "").strip()) < MIN_SEMANTIC_SCAN_CHARS:
        return []
    if index.cached_embedding_count() == 0:
        return []

    query_emb = embed_text(scan, config)
    if query_emb is None:
        return []
    ranked: List[Tuple[float, dict]] = []
    for ent in index.entries:
        key = f"{ent.get('kind')}::{ent.get('id')}"
        if key in existing_ids:
            continue
        if ent.get("kind") == "character" and _in_active_scene(ent, scene_chars):
            continue
        emb = index._entry_embedding(ent, config, allow_fetch=False)
        if not emb or len(emb) != len(query_emb):
            continue
        score = cosine_similarity(query_emb, emb)
        if score >= SEMANTIC_THRESHOLD:
            ranked.append((score, ent))
    ranked.sort(key=lambda x: x[0], reverse=True)
    hits: List[Dict[str, Any]] = []
    for score, ent in ranked[:max_hits]:
        line = ent["blurb"]
        if ent["kind"] == "character":
            line = _off_scene_character_line(ent, scene_chars, roster_locations, live_rows)
        hits.append(
            {
                "kind": ent["kind"],
                "id": ent["id"],
                "line": f"[{ent['kind']}] {line}",
                "source": "semantic",
                "matched": ent["names"][0],
                "score": round(score, 4),
            }
        )
    return hits


def _apply_budget(hits: List[Dict[str, Any]], max_hits: int, max_chars: int) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    selected: List[Dict[str, Any]] = []
    dropped: List[Dict[str, Any]] = []
    used = 0
    for h in hits:
        line = h.get("line") or ""
        if not line:
            continue
        if len(selected) >= max_hits:
            dropped.append({**h, "drop_reason": "max_hits"})
            continue
        if used + len(line) + 1 > max_chars and selected:
            dropped.append({**h, "drop_reason": "max_chars"})
            continue
        selected.append(h)
        used += len(line) + 1
    return selected, dropped


def _location_is_current_scene(entry: dict, scene: str) -> bool:
    if str(entry.get("kind") or "") != "location":
        return False
    scene_l = str(scene or "").strip().lower()
    if not scene_l:
        return False
    for field in ("id", "matched"):
        val = str(entry.get(field) or "").strip().lower()
        if not val:
            continue
        if val == scene_l or scene_l in val or val in scene_l:
            return True
    return False


def build_referenced_entities_block(context: dict, scan_buffer: str) -> Tuple[str, Dict[str, Any]]:
    systems = context.get("systems") or {}
    if systems.get("referenced_entities", True) is False:
        return "", {"enabled": False, "reason": "disabled"}

    scan = (scan_buffer or "").strip()
    if not scan:
        return "", {"enabled": True, "reason": "empty_scan", "hits": []}

    state = context.get("state_manager")
    if state is None:
        return "", {"enabled": False, "reason": "no_state"}

    index = getattr(state, "referenced_entity_index", None)
    if index is None:
        return "", {"enabled": False, "reason": "no_index"}

    te = context.get("token_economy") or {}
    max_hits = int(te.get("referenced_entities_max_hits") or 5)
    max_chars = int(te.get("referenced_entities_max_chars") or 900)

    scene_chars = [c for c in (context.get("characters") or []) if isinstance(c, dict)]
    roster_locations: Dict[str, str] = build_roster_location_map(state, context)
    scene_techniques: Set[str] = set()
    for c in scene_chars:
        for t in c.get("base_techniques") or []:
            scene_techniques.add(str(t))
        for t in (c.get("state") or {}).get("unlocked_techniques") or []:
            scene_techniques.add(str(t))

    live_rows = _shared_live_relations(context)
    lexical = _lexical_match(scan, index, scene_chars, roster_locations, live_rows)
    fts = _fts_catalog_hits(state, scan, scene_techniques, top_k=3)

    from engine.factions import factions_of

    merged: List[Dict[str, Any]] = []
    # <factions> already describes the groups of the people in the scene.
    seen: Set[str] = {f"faction::{f['id']}" for c in scene_chars for f in factions_of(context, c)}
    for h in lexical + fts:
        key = f"{h['kind']}::{h['id']}"
        if key in seen:
            continue
        seen.add(key)
        merged.append(h)

    semantic_used = False
    semantic_skipped_reason = ""
    embed_config = getattr(state, "config", None) if state is not None else None
    fast_path = bool((context.get("_fast_path") or {}).get("eligible"))
    semantic_enabled = systems.get("referenced_entities_semantic", True) is not False
    if not merged and semantic_enabled and not fast_path:
        if len(scan) < MIN_SEMANTIC_SCAN_CHARS:
            semantic_skipped_reason = "scan_too_short"
        elif index.cached_embedding_count() == 0:
            semantic_skipped_reason = "embeddings_not_warmed"
            schedule_referenced_entity_embedding_warm(state)
        else:
            semantic = _semantic_hits(
                index, scan, scene_chars, seen, SEMANTIC_MAX_HITS, embed_config, roster_locations, live_rows
            )
            if semantic:
                semantic_used = True
                for h in semantic:
                    key = f"{h['kind']}::{h['id']}"
                    if key not in seen:
                        seen.add(key)
                        merged.append(h)
    elif not merged and fast_path:
        semantic_skipped_reason = "fast_path"

    scene_label = str(context.get("scene") or "").strip()
    if scene_label:
        merged = [h for h in merged if not _location_is_current_scene(h, scene_label)]

    # Social scenes: combat status cards are noise unless someone in-scene carries them.
    dpr_mode = str(context.get("_dpr_mode") or "").strip().lower()
    social_scene = dpr_mode == "social" and not context.get("combat_active")
    if social_scene:
        live_status_keys: Set[str] = set()
        for c in scene_chars:
            st = c.get("state") if isinstance(c.get("state"), dict) else {}
            for cond in st.get("conditions") or []:
                key = str(cond or "").strip().lower()
                if key:
                    live_status_keys.add(key)
            effects = st.get("status_effects") or {}
            if isinstance(effects, dict):
                for sid, val in effects.items():
                    if not val:
                        continue
                    key = str(sid or "").strip().lower()
                    if key:
                        live_status_keys.add(key)
            elif isinstance(effects, list):
                for sid in effects:
                    key = str(sid or "").strip().lower()
                    if key:
                        live_status_keys.add(key)

        def _status_live(hit: Dict[str, Any]) -> bool:
            if str(hit.get("kind") or "") != "status":
                return True
            hid = str(hit.get("id") or "").strip().lower()
            matched = str(hit.get("matched") or "").strip().lower()
            return bool(
                (hid and hid in live_status_keys)
                or (matched and matched in live_status_keys)
            )

        merged = [h for h in merged if _status_live(h)]

    selected, dropped = _apply_budget(merged, max_hits, max_chars)
    lines = [h["line"] for h in selected]
    block = ""
    if lines:
        body = "\n".join(lines)
        block = (
            f"<referenced_entities>\n"
            f"Reference-only blurbs for entities mentioned but not in scene. "
            f"They cannot act, speak, or spawn stats; do not duplicate <active_entities>.\n"
            f"{body}\n"
            f"</referenced_entities>\n"
        )

    debug = {
        "enabled": True,
        "scan_preview": scan[:200],
        "lexical_count": len(lexical),
        "fts_count": len(fts),
        "semantic_used": semantic_used,
        "semantic_skipped_reason": semantic_skipped_reason or None,
        "embedding_cache_hits": index.cached_embedding_count(),
        "selected_count": len(selected),
        "chars_used": sum(len(h.get("line") or "") + 1 for h in selected),
        "max_hits": max_hits,
        "max_chars": max_chars,
        "hits": selected,
        "dropped": dropped,
    }
    return block, debug
