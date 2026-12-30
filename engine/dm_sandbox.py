"""
Per-chat Character DM sandboxes.

A sandbox is a private throwaway world (`worlds/dm_<id>/`) that backs a single
character DM save. The character card is forked from the source world; lore
that the analyst extracts during play is promoted into the sandbox's
``world.json`` so it accumulates only inside that one chat.

Sandboxes are tied 1:1 to a save session and are deleted with it. They are
hidden from the user-facing worlds shelf via :func:`is_dm_sandbox_world`.
"""

from __future__ import annotations

import json
import re
import shutil
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from engine.authoring import WORLDS_DIR

DM_PREFIX = "dm_"


def is_dm_sandbox_world(world_id: Any) -> bool:
    """True when ``world_id`` is a per-chat DM sandbox slug (e.g. ``dm_ab12cd34``)."""
    s = str(world_id or "").strip().lower()
    return bool(s) and s.startswith(DM_PREFIX)


def is_character_dm_session(context: Any) -> bool:
    """True when play is a Character DM chat (distinct from world play)."""
    if not isinstance(context, dict):
        return False
    return str(context.get("chat_mode") or "").strip().lower() == "character_dm"


def _new_sandbox_id() -> str:
    return f"{DM_PREFIX}{uuid.uuid4().hex[:12]}"


def sandbox_path(world_id: str) -> Path:
    return WORLDS_DIR / str(world_id).strip().lower()


def _load_source_card(source_world: str, char_id: str) -> Dict[str, Any]:
    """Resolve the source character card via library + world override merge."""
    from engine.studio.library_manager import load_character

    src = load_character(source_world, char_id)
    if not isinstance(src, dict):
        src = load_character("standalone", char_id)
    if not isinstance(src, dict):
        raise FileNotFoundError(f"Character '{char_id}' not found (world='{source_world}')")
    return src


def _fork_character(src_card: Dict[str, Any]) -> Dict[str, Any]:
    """Strip transient combat state; the character's own kit travels with them."""
    forked = dict(src_card)
    forked.pop("is_override", None)
    state = forked.get("state")
    if isinstance(state, dict):
        new_state = dict(state)
        new_state.pop("cooldowns", None)
        new_state.pop("status_effects", None)
        forked["state"] = new_state
    return forked


def _card_technique_ids(card: Dict[str, Any]) -> List[str]:
    state = card.get("state") if isinstance(card.get("state"), dict) else {}
    raw = list(card.get("base_techniques") or []) + list(state.get("unlocked_techniques") or [])
    return _dedupe_ids(raw)


def _card_item_ids(card: Dict[str, Any]) -> List[str]:
    state = card.get("state") if isinstance(card.get("state"), dict) else {}
    raw: List[Any] = []
    for entry in state.get("inventory") or []:
        if isinstance(entry, dict):
            raw.append(entry.get("id") or entry.get("name"))
        else:
            raw.append(entry)
    return _dedupe_ids(raw)


def _dedupe_ids(values: List[Any]) -> List[str]:
    out: List[str] = []
    seen = set()
    for val in values:
        key = str(val or "").strip()
        if not key or key.lower() in seen:
            continue
        seen.add(key.lower())
        out.append(key)
    return out


def _seed_sandbox_catalogs(
    source_world: str,
    card: Dict[str, Any],
) -> tuple[Dict[str, Any], Dict[str, Any]]:
    """Resolve the card's technique/item ids against the source world catalogs.

    Without this the sandbox indexes an empty catalog and technique retrieval
    reports ``no_documents_indexed`` for a character who plainly has a kit.
    """
    from engine.catalog_resolve import resolve_items_catalog, resolve_techniques_catalog

    def _pick(catalog: Dict[str, Any], wanted: List[str]) -> Dict[str, Any]:
        by_id = {str(k).strip().lower(): v for k, v in (catalog or {}).items()}
        by_name = {
            str((v or {}).get("name") or "").strip().lower(): v
            for v in (catalog or {}).values()
            if isinstance(v, dict)
        }
        out: Dict[str, Any] = {}
        for ref in wanted:
            key = ref.strip().lower()
            entry = by_id.get(key) or by_name.get(key)
            if not isinstance(entry, dict):
                continue
            eid = str(entry.get("id") or ref).strip()
            out[eid] = dict(entry)
        return out

    try:
        techniques = _pick(resolve_techniques_catalog(source_world), _card_technique_ids(card))
    except Exception:
        techniques = {}
    try:
        items = _pick(resolve_items_catalog(source_world), _card_item_ids(card))
    except Exception:
        items = {}
    return techniques, items


def _write_json(path: Path, data: Any) -> None:
    from engine.atomic_io import write_json_atomic

    write_json_atomic(path, data)


def _sandbox_config(
    target_name: str,
    *,
    technique_ids: Optional[List[str]] = None,
    item_ids: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Minimal config for a DM sandbox: lore-only, no mechanics, neutral narrator."""
    label = (target_name or "Character").strip() or "Character"
    return {
        "techniques": list(technique_ids or []),
        "items": list(item_ids or []),
        "world_name": f"DM: {label}",
        # Isolation is the sandbox folder, one forked card, encounters off, and
        # sandbox-only analyst writes. A prompt line that bans "external lore"
        # would also push the model off the card and lorebook this chat owns.
        "system_directive": "",
        "narrator_style": (
            "Clear, character-focused narrator. "
            "Stay grounded in what has happened in this chat."
        ),
        "mechanics": False,
        "lore": True,
        "forbidden_words": [],
        "terminology": {"magic_system": "Abilities", "ultimate_move": "Ultimate"},
        "system_math": {
            "health_stat": "HP",
            "energy_stat": "Energy",
            "base_max_health": 100,
            "base_max_energy": 100,
            "ability_tiers": [],
            "trait_overrides": {},
        },
        "nce": {
            "enabled": True,
            "scan_depth": 6,
            "max_token_budget": 2800,
            "decay_rate": 0.65,
            "min_salience": 0.1,
            "max_graph_depth": 1,
            "max_chunks_per_entry": 3,
            "match_whole_words": False,
        },
    }


def _copy_character_lorebook(src_w: str, char_key: str, dest_w: str) -> bool:
    """Copy an imported character_book into the DM sandbox and recompile NCE."""
    from engine.card_ingestor import _recompile_nce_index

    cid = str(char_key or "").strip()
    if not cid:
        return False
    candidates = [
        WORLDS_DIR / str(src_w or "").strip().lower() / "lorebooks" / f"{cid}.json",
        WORLDS_DIR / "standalone" / "lorebooks" / f"{cid}.json",
    ]
    src_path = next((p for p in candidates if p.is_file()), None)
    if src_path is None:
        return False
    dest_dir = WORLDS_DIR / dest_w / "lorebooks"
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest_path = dest_dir / f"{cid}.json"
    shutil.copy2(src_path, dest_path)
    try:
        data = json.loads(dest_path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            data["character_key"] = cid
            dest_path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass
    _recompile_nce_index(dest_w)
    return True


def _factions_of_character(source_world: str, char_key: str, card: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Whom this character answers to, and who those groups stand with and against.

    No other group of the world comes along. Members are written by name, because the
    sandbox has no card for them, and secrets stay behind in the source world.
    """
    from types import SimpleNamespace

    from engine.factions import PLAYER_TOKEN, factions_around
    from engine.secrets import redact_secret_bodies
    from engine.studio.library_manager import load_character
    from engine.studio.world_authoring import load_factions, load_secrets

    def _name(token: str) -> str:
        if token == PLAYER_TOKEN:
            return token
        try:
            found = load_character(source_world, token)
        except Exception:
            found = None
        return str((found or {}).get("name") or token).strip() or token

    rows = factions_around(load_factions(source_world), {"character_id": char_key, **card})
    source = {"state_manager": SimpleNamespace(secrets=load_secrets(source_world))} if rows else {}
    return [
        {
            **row,
            "description": redact_secret_bodies(row["description"], source),
            "goals": redact_secret_bodies(row["goals"], source),
            "members": [_name(token) for token in row["members"]],
        }
        for row in rows
    ]


def provision_dm_sandbox(
    source_world_id: str,
    target_char_id: str,
    *,
    sandbox_world_id: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Create a fresh per-chat sandbox world that hosts one forked character.

    Returns ``{"world_id", "char_key", "target_name"}``. The folder layout is:

        worlds/<world_id>/
            config.json
            world.json
            characters.json
            techniques.json
            items.json
            factions.json
            meta.json
    """
    src_w = (source_world_id or "").strip().lower() or "standalone"
    char_key = (target_char_id or "").strip().lower()
    if not char_key:
        raise ValueError("target_char_id is required")

    src_card = _load_source_card(src_w, char_key)
    forked = _fork_character(src_card)
    target_name = str(forked.get("name") or char_key).strip() or char_key

    wid = (sandbox_world_id or "").strip().lower() or _new_sandbox_id()
    if not wid.startswith(DM_PREFIX):
        wid = f"{DM_PREFIX}{wid}"
    root = sandbox_path(wid)
    root.mkdir(parents=True, exist_ok=True)

    techniques, items = _seed_sandbox_catalogs(src_w, forked)
    _write_json(
        root / "config.json",
        _sandbox_config(
            target_name,
            technique_ids=sorted(techniques),
            item_ids=sorted(items),
        ),
    )
    _write_json(root / "world.json", {"setting": "", "sections": {}})
    char_dir = root / "characters"
    char_dir.mkdir(parents=True, exist_ok=True)
    forked["is_override"] = True
    _write_json(char_dir / f"{char_key}.json", forked)
    _write_json(root / "techniques.json", techniques)
    _write_json(root / "items.json", items)
    _write_json(root / "factions.json", {"factions": _factions_of_character(src_w, char_key, src_card)})
    _write_json(
        root / "meta.json",
        {
            "chat_mode": "character_dm",
            "forked_from": {"world_id": src_w, "char_key": char_key},
            "created_at": datetime.now().isoformat(),
        },
    )
    _copy_character_lorebook(src_w, char_key, wid)

    return {"world_id": wid, "char_key": char_key, "target_name": target_name}


def copy_dm_sandbox(parent_world_id: str, *, new_world_id: Optional[str] = None) -> str:
    """
    Filesystem copy of a sandbox so a branched chat starts as a parallel timeline
    with the same accumulated lore. Returns the new sandbox world id.
    """
    parent = (parent_world_id or "").strip().lower()
    if not is_dm_sandbox_world(parent):
        raise ValueError(f"not a DM sandbox: {parent_world_id!r}")
    src = sandbox_path(parent)
    if not src.is_dir():
        raise FileNotFoundError(parent)

    wid = (new_world_id or "").strip().lower() or _new_sandbox_id()
    if not wid.startswith(DM_PREFIX):
        wid = f"{DM_PREFIX}{wid}"
    dst = sandbox_path(wid)
    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(src, dst)

    # Stale NCE index - rebuilt on next StateManager load against fresh world.json.
    stale_nce = dst / "nce_index.json"
    if stale_nce.is_file():
        try:
            stale_nce.unlink()
        except OSError:
            pass

    meta_path = dst / "meta.json"
    meta: Dict[str, Any] = {}
    if meta_path.is_file():
        try:
            with open(meta_path, "r", encoding="utf-8") as f:
                meta = json.load(f) or {}
        except Exception:
            meta = {}
    meta["forked_from_sandbox"] = parent
    meta["created_at"] = datetime.now().isoformat()
    _write_json(meta_path, meta)
    return wid


def delete_dm_sandbox(world_id: str) -> bool:
    """Remove the sandbox folder. Returns True when something was deleted."""
    if not is_dm_sandbox_world(world_id):
        return False
    root = sandbox_path(world_id)
    if not root.is_dir():
        return False
    try:
        shutil.rmtree(root)
        return True
    except OSError:
        return False


def maybe_promote_sandbox_lore(
    context: Dict[str, Any],
    extractions: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """
    Promote analyst milestones and "third-party" relations into the sandbox's
    ``world.json`` as story lore. Only runs for character DM sessions and only
    keeps high-confidence facts.

    Returns a debug dict; does nothing when called outside a DM sandbox.
    """
    if not is_character_dm_session(context):
        return {"skipped": True, "reason": "not_character_dm"}
    wid = str(context.get("sandbox_world_id") or "").strip().lower()
    if not is_dm_sandbox_world(wid):
        return {"skipped": True, "reason": "no_sandbox"}
    if not extractions:
        return {"promoted": 0}

    turn_no = int(context.get("turn_count") or 0)
    promoted: List[str] = []

    for ext in extractions:
        if not isinstance(ext, dict):
            continue
        if ext.get("flag") == "firewalled":
            continue
        conf = float(ext.get("confidence") or 0.0)
        if conf < 0.70:
            continue
        ext_type = str(ext.get("type") or "").lower()
        text = ""
        if ext_type == "milestone":
            text = str(ext.get("content") or "").strip()
        elif ext_type == "relation":
            subj = str(ext.get("subject") or "").strip()
            pred = str(ext.get("predicate") or "").strip().replace("_", " ")
            obj = str(ext.get("object") or "").strip()
            memo = str(ext.get("memo") or "").strip()
            if subj and pred and obj:
                text = f"{subj} {pred} {obj}".strip()
                if memo:
                    text = f"{text}. {memo}"
        if text:
            promoted.append(f"t{turn_no}: {text}")

    if not promoted:
        return {"promoted": 0}

    root = sandbox_path(wid)
    world_path = root / "world.json"
    data: Dict[str, Any] = {}
    if world_path.is_file():
        try:
            with open(world_path, "r", encoding="utf-8") as f:
                data = json.load(f) or {}
        except Exception:
            data = {}
    if not isinstance(data, dict):
        data = {}
    sections = data.get("sections")
    if not isinstance(sections, dict):
        sections = {}

    next_idx = sum(1 for k in sections if isinstance(k, str) and k.startswith("t"))
    for i, line in enumerate(promoted):
        sections[f"t{turn_no}_lore_{next_idx + i}"] = line
    data["sections"] = sections
    _write_json(world_path, data)
    _reindex_sandbox(context, wid)
    return {"promoted": len(promoted), "turn": turn_no}


def drop_sandbox_lore(context: Dict[str, Any], *, from_turn: int) -> int:
    """Forget what the analyst promoted on ``from_turn`` or later.

    A rewound or regenerated turn never happened, and this lore goes into every
    prompt. Sections the player or the card wrote have other names.
    """
    wid = str((context or {}).get("sandbox_world_id") or "").strip().lower()
    if not is_character_dm_session(context) or not is_dm_sandbox_world(wid):
        return 0
    world_path = sandbox_path(wid) / "world.json"
    try:
        data = json.loads(world_path.read_text(encoding="utf-8"))
        sections = data["sections"]
        stale = [
            key for key in sections
            if (m := re.match(r"t(\d+)_lore_\d+$", str(key))) and int(m.group(1)) >= int(from_turn)
        ]
    except (OSError, ValueError, KeyError, TypeError):
        return 0
    if not stale:
        return 0
    for key in stale:
        del sections[key]
    _write_json(world_path, data)
    _reindex_sandbox(context, wid)
    return len(stale)


def _reindex_sandbox(context: Dict[str, Any], wid: str) -> None:
    """Rebuild NCE so the next turn sees the lore as it is now."""
    try:
        from engine.card_ingestor import _recompile_nce_index

        _recompile_nce_index(wid)
    except Exception:
        pass

    sm = context.get("state_manager")
    try:
        if sm is not None and hasattr(sm, "reload_lore_index"):
            sm.reload_lore_index()
    except Exception:
        pass


def maybe_mint_sandbox_location(context: Dict[str, Any], label: str) -> Dict[str, Any]:
    """
    Append a newly named scene place to the Character DM sandbox location catalog.

    World Play stays catalog-gated. This is sandbox-only authoring: it never writes
    ``source_world_id`` / a non-``dm_*`` world.
    """
    if not is_character_dm_session(context):
        return {"skipped": True, "reason": "not_character_dm"}
    name = str(label or "").strip()
    if not name or name.lower() in {"none", "unknown"}:
        return {"skipped": True, "reason": "empty"}

    wid = str(context.get("sandbox_world_id") or "").strip().lower()
    sm = context.get("state_manager")
    sm_world = str(getattr(sm, "world_name", "") or "").strip().lower() if sm is not None else ""
    if not is_dm_sandbox_world(wid) and is_dm_sandbox_world(sm_world):
        wid = sm_world
    if not is_dm_sandbox_world(wid):
        return {"skipped": True, "reason": "no_sandbox"}

    source = str(context.get("source_world_id") or context.get("target_world_id") or "").strip().lower()
    if source and wid == source and not is_dm_sandbox_world(source):
        return {"skipped": True, "reason": "would_write_source"}

    root = sandbox_path(wid)
    if not root.is_dir():
        return {"skipped": True, "reason": "sandbox_missing"}

    from engine.studio.world_authoring import load_locations, normalize_location_entry, save_locations

    existing = load_locations(wid)
    needle = name.lower()
    for row in existing:
        if str(row.get("name") or "").strip().lower() == needle:
            return {"minted": False, "reason": "duplicate", "id": row.get("id"), "name": row.get("name")}
        if str(row.get("id") or "").strip().lower() == needle:
            return {"minted": False, "reason": "duplicate", "id": row.get("id"), "name": row.get("name")}

    new_row = normalize_location_entry({"name": name})
    if not new_row:
        return {"skipped": True, "reason": "invalid"}
    rows = existing + [new_row]
    save_locations(wid, rows)
    if sm is not None and sm_world == wid:
        try:
            sm.locations = rows
        except Exception:
            pass
    return {"minted": True, "id": new_row["id"], "name": new_row["name"], "world_id": wid}
