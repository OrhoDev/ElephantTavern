import json
import logging
import shutil
from pathlib import Path
from typing import Any, Dict, List, Optional
from engine.atomic_io import write_json_atomic
from engine.authoring import WORLDS_DIR, contained_world_dir
from engine.character_scenarios import _preset_fingerprint, normalize_scenario_entry
from engine.studio.media_manager import (
    list_world_track_files,
    load_music_metadata_file,
    world_cover_api_url,
)

logger = logging.getLogger(__name__)
STANDALONE_SLUG = "standalone"

_mutation_acquire = None
_mutation_release = None
_mutation_busy = Exception
_live_session_provider = None


def install_session_mutation_hooks(acquire, release, busy_exc) -> None:
    """API installs acquire/release so engine never imports ``api.state``."""
    global _mutation_acquire, _mutation_release, _mutation_busy
    _mutation_acquire = acquire
    _mutation_release = release
    _mutation_busy = busy_exc if isinstance(busy_exc, type) else Exception


def install_live_session_provider(fn) -> None:
    """API installs ``lambda: GAME_SESSION`` so Studio purge can mark dirty."""
    global _live_session_provider
    _live_session_provider = fn


def live_game_session() -> Dict[str, Any]:
    fn = _live_session_provider
    if not callable(fn):
        return {}
    try:
        gs = fn()
    except Exception:
        return {}
    return gs if isinstance(gs, dict) else {}


def ensure_standalone_world() -> None:
    d = WORLDS_DIR / STANDALONE_SLUG
    d.mkdir(parents=True, exist_ok=True)
    ch = d / "characters.json"
    if not ch.exists():
        ch.write_text("{}", encoding="utf-8")
    cfg = d / "config.json"
    if not cfg.exists():
        minimal = {
            "world_name": "Standalone",
            "system_directive": "Standalone characters not bound to a specific world.",
            "narrator_style": "Clear, adaptable narrator.",
            "mechanics": False,
            "lore": False,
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
        }
        write_json_atomic(cfg, minimal)
    for name in ("world.json", "techniques.json", "items.json"):
        p = d / name
        if not p.exists():
            if name == "world.json":
                p.write_text('{"setting": "Standalone mode."}', encoding="utf-8")
            elif name == "techniques.json":
                p.write_text("{}", encoding="utf-8")
            else:
                p.write_text("{}", encoding="utf-8")

def world_dir(world_id: str) -> Path:
    """Resolve ``worlds/<slug>`` after rejecting anything that is not a plain slug.

    Every world path is built here, so a caller that forgot to validate its input cannot
    reach outside ``worlds/`` with ``..`` or an absolute path. The final containment check
    is belt-and-braces against a pattern change.
    """
    return contained_world_dir(world_id, WORLDS_DIR)


def world_exists(world_id: str) -> bool:
    try:
        wdir = world_dir(world_id)
    except ValueError:
        return False
    return wdir.is_dir() and (wdir / "config.json").is_file()


def delete_world_folder(world_id: str) -> None:
    """Remove worlds/<slug>/ and the SQLite graph it bootstrapped. Refuses standalone."""
    wid = (world_id or "").strip().lower()
    if not wid or wid == STANDALONE_SLUG:
        raise ValueError("cannot delete standalone world")
    if not world_exists(wid):
        raise FileNotFoundError(wid)
    shutil.rmtree(WORLDS_DIR / wid)

    # Disk and DB have to go together: entities are uniquely keyed on (world_id, name),
    # so a world later re-created under the same slug would adopt the orphaned graph.
    try:
        from engine.memory_store import purge_world_from_db

        purged = purge_world_from_db(wid)
        if purged:
            logger.info("Purged SQLite rows for deleted world %s: %s", wid, purged)
    except Exception as exc:
        logger.error("World %s removed from disk but its SQLite rows remain: %s", wid, exc)

def mark_library_dirty_for_used_by(game_session: Dict[str, Any], used_by: List[str]) -> None:
    """Reload active session when a global library entry linked to these worlds changes."""
    from engine.catalog_patches import world_ids_from_used_by

    for wid in world_ids_from_used_by(used_by):
        mark_studio_dirty_if_active(game_session, wid)


def mark_studio_dirty_if_active(game_session: Dict[str, Any], world_id: str) -> None:
    """Reload the live session from disk when that world is active and idle.

    Mid-turn edits cannot rebuild StateManager under the pipeline, so those stay a
    dirty flag consumed on the next play turn.
    """
    ctx = game_session.get("context")
    if not ctx:
        return
    sm = ctx.get("state_manager")
    if sm is None or not hasattr(sm, "world_name"):
        return
    if str(getattr(sm, "world_name", "")).strip().lower() != str(world_id).strip().lower():
        return

    acquire = _mutation_acquire
    release = _mutation_release
    busy_exc = _mutation_busy
    if not callable(acquire) or not callable(release):
        game_session["studio_dirty"] = True
        return

    try:
        acquire("studio reload")
    except Exception as ex:
        if isinstance(ex, busy_exc):
            game_session["studio_dirty"] = True
            return
        game_session["studio_dirty"] = True
        return
    try:
        reload_game_session_state_from_disk(game_session)
    except Exception as ex:
        logger.warning("Immediate studio reload failed for %s: %s", world_id, ex)
        game_session["studio_dirty"] = True
    finally:
        try:
            release()
        except Exception:
            pass


def safe_mark_studio_dirty_if_active(game_session: Dict[str, Any], world_id: str) -> None:
    """Mark studio dirty without failing the caller if sync signaling breaks."""
    try:
        mark_studio_dirty_if_active(game_session, world_id)
    except Exception as ex:
        logger.debug(
            "Studio dirty signal failed for world %r: %s",
            world_id,
            ex,
        )

def reload_game_session_state_from_disk(game_session: Dict[str, Any]) -> None:
    ctx = game_session.get("context")
    if not ctx:
        game_session.pop("studio_dirty", None)
        return
    sm = ctx.get("state_manager")
    if sm is None or not hasattr(sm, "world_name"):
        game_session.pop("studio_dirty", None)
        return
    w = str(getattr(sm, "world_name", "") or "").strip()
    if not w:
        game_session.pop("studio_dirty", None)
        return
    reloader = getattr(sm, "reload_from_disk", None)
    if callable(reloader):
        reloader()
    try:
        from engine.resource_bars import sync_resource_bars_into_context

        sync_resource_bars_into_context(ctx)
    except Exception as ex:
        logger.warning("Resource bar sync after reload failed for %s: %s", w, ex)
    game_session.pop("studio_dirty", None)

def load_config(world_id: str) -> Dict[str, Any]:
    try:
        p = world_dir(world_id) / "config.json"
    except ValueError:
        # Readers stay tolerant; writers raise so a bad id cannot create a stray folder.
        return {}
    if not p.is_file():
        return {}
    try:
        with open(p, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}

def save_config(world_id: str, config: Dict[str, Any]) -> None:
    write_json_atomic(world_dir(world_id) / "config.json", config)

def studio_world_payload(world_id: str) -> Dict[str, Any]:
    wdir = world_dir(world_id)
    if not wdir.is_dir():
        raise FileNotFoundError(world_id)
    cfg = load_config(world_id)
    if isinstance(cfg.get("character_schema"), (dict, list)):
        cfg["character_schema"] = normalize_character_schema(cfg.get("character_schema"))

    from engine.catalog_resolve import resolve_items_catalog, resolve_techniques_catalog

    tech = resolve_techniques_catalog(world_id)
    items = resolve_items_catalog(world_id)
    technique_ids = cfg.get("techniques")
    item_ids = cfg.get("items")

    world_path = wdir / "world.json"
    wr: Dict[str, Any] = {}
    if world_path.is_file():
        try:
            with open(world_path, "r", encoding="utf-8") as f:
                wr = json.load(f)
        except Exception:
            wr = {}
    from engine import character_storage as cs

    cs.migrate_monolithic_if_needed()
    from engine.player_instance import is_persona_instance_entry

    char_keys: List[str] = [
        cid
        for cid in cs.list_world_character_ids(world_id)
        if not is_persona_instance_entry(world_id, cid)
    ]
    track_files = list_world_track_files(world_id)
    music_meta = load_music_metadata_file(world_id)
    cover_image = world_cover_api_url(world_id)

    track_ids = cfg.get("tracks")

    from engine.catalog_patches import read_item_patches, read_technique_patches

    nce_path = wdir / "nce_index.json"
    has_nce_index = nce_path.is_file() and nce_path.stat().st_size > 2

    return {
        "world_id": world_id,
        "has_nce_index": has_nce_index,
        "config": cfg,
        "techniques": tech if isinstance(tech, dict) else {},
        "technique_ids": list(technique_ids) if isinstance(technique_ids, list) else [],
        "technique_patches": read_technique_patches(world_id),
        "items": items if isinstance(items, dict) else {},
        "item_ids": list(item_ids) if isinstance(item_ids, list) else [],
        "item_patches": read_item_patches(world_id),
        "track_ids": list(track_ids) if isinstance(track_ids, list) else [],
        "world_rules": wr if isinstance(wr, dict) else {},
        "world_lore": load_world_lore_bundle(world_id),
        "locations": load_locations(world_id),
        "secrets": load_secrets(world_id),
        "factions": load_factions(world_id),
        "storylines": load_storylines(world_id),
        "starting_scenarios": load_scenarios(world_id),
        "hard_rules": load_hard_rules(world_id, hydrate_from_db=True),
        "characters": char_keys,
        "tracks": track_files,
        "music_metadata": music_meta if isinstance(music_meta, dict) else {},
        "cover_image": cover_image,
    }

def write_techniques_file(world_id: str, techniques: Dict[str, Any]) -> None:
    p = world_dir(world_id) / "techniques.json"
    if not p.parent.is_dir():
        raise FileNotFoundError(world_id)
    write_json_atomic(p, techniques)


def write_items_file(world_id: str, items: Dict[str, Any]) -> None:
    p = world_dir(world_id) / "items.json"
    if not p.parent.is_dir():
        raise FileNotFoundError(world_id)
    write_json_atomic(p, items)

def normalize_character_schema(raw: Any) -> List[Dict[str, Any]]:
    """Accept legacy object maps or the canonical list-of-rows shape."""
    if isinstance(raw, list):
        return [r for r in raw if isinstance(r, dict) and str(r.get("name") or "").strip()]
    if isinstance(raw, dict):
        rows: List[Dict[str, Any]] = []
        for name, typ in raw.items():
            n = str(name or "").strip()
            if not n:
                continue
            t = str(typ or "text").strip().lower()
            if t not in ("text", "number", "enum", "list"):
                t = "text"
            rows.append({"name": n, "type": t, "values": []})
        return rows
    return []


def merge_world_lore_sections(
    world_id: str,
    sections: Dict[str, str],
    intro_message: Optional[str] = None,
) -> None:
    """Write keyed lore sections to world.json (top-level keys, ashfall_crossing-style)."""
    path = world_dir(world_id) / "world.json"
    data: Dict[str, Any] = {}
    if path.is_file():
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            data = {}
    if not isinstance(data, dict):
        data = {}

    # Flatten the legacy wrapper. Leave every other top-level key in place so a
    # hand-edited world.json field survives a Studio lore save. Keys in this
    # payload are the ones Studio owns: non-empty text is written, empty text
    # clears that string.
    data.pop("sections", None)

    for key, text in (sections or {}).items():
        k = str(key or "").strip().lower().replace(" ", "_")
        k = "".join(ch for ch in k if ch.isalnum() or ch == "_")
        if not k:
            continue
        body = str(text or "").strip()
        if body:
            data[k] = body
        elif isinstance(data.get(k), str):
            del data[k]

    if intro_message is not None:
        data["intro_message"] = str(intro_message).strip()

    write_json_atomic(path, data)

    _recompile_nce(world_id)


def merge_world_lore_chunks(
    world_id: str,
    lore_chunks: List[Any],
    display_name: Optional[str] = None,
    intro_message: Optional[str] = None,
) -> None:
    """Legacy analyst chunks or {key,text} objects from Studio JSON paste."""
    keyed: Dict[str, str] = {}
    plain: List[str] = []
    for item in lore_chunks or []:
        if isinstance(item, dict):
            key = str(item.get("key") or item.get("id") or "").strip()
            text = str(item.get("text") or item.get("body") or item.get("content") or "").strip()
            if key and text:
                keyed[key] = text
            elif text:
                plain.append(text)
        elif str(item).strip():
            plain.append(str(item).strip())

    if keyed:
        merge_world_lore_sections(world_id, keyed, intro_message=intro_message)
        return

    path = world_dir(world_id) / "world.json"
    data: Dict[str, Any] = {}
    if path.is_file():
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            data = {}
    if not isinstance(data, dict):
        data = {}
    sections = data.get("sections")
    if not isinstance(sections, dict):
        sections = {}
    for i, chunk in enumerate(plain):
        if chunk.strip():
            sections[f"chunk_{i}"] = chunk.strip()
    if sections:
        data["sections"] = sections
    if intro_message is not None:
        data["intro_message"] = str(intro_message).strip()
    write_json_atomic(path, data)

    _recompile_nce(world_id)


def _recompile_nce(world_id: str) -> None:
    try:
        from engine.card_ingestor import _recompile_nce_index

        _recompile_nce_index(world_id)
    except Exception:
        pass


def _ensure_world_mechanics(world_id: str) -> None:
    cfg = load_config(world_id)
    if cfg.get("mechanics") is True:
        return
    cfg["mechanics"] = True
    save_config(world_id, cfg)


def _prepare_technique_for_library(
    suggestion: Dict[str, Any],
    *,
    enrich: bool = False,
    api_key_override: Optional[str] = None,
) -> Dict[str, Any]:
    from engine.catalog_text import (
        compile_technique_description,
        technique_needs_enrichment,
    )
    from engine.studio.studio_analyst import (
        _coerce_suggested_technique,
        merge_technique_suggestion,
        run_technique_analyst,
    )

    row = _coerce_suggested_technique(suggestion) or {}
    if enrich and technique_needs_enrichment(row):
        seed = f"{row.get('name', '')}. {row.get('description', '')}".strip()
        patch = run_technique_analyst(seed, api_key_override=api_key_override)
        row = merge_technique_suggestion(row, patch)
    row["description"] = compile_technique_description(row)
    payload: Dict[str, Any] = {
        "name": row.get("name"),
        "description": row.get("description") or "",
        "cost": row.get("cost") or "",
        "requirements": row.get("requirements") or "",
        "tags": list(row.get("tags") or []),
    }
    if row.get("id"):
        payload["id"] = row["id"]
    return payload


def _prepare_item_for_library(
    suggestion: Dict[str, Any],
    *,
    enrich: bool = False,
    api_key_override: Optional[str] = None,
) -> Dict[str, Any]:
    from engine.studio.studio_analyst import (
        _coerce_suggested_item,
        item_needs_enrichment,
        merge_item_suggestion,
        run_item_analyst,
    )

    row = _coerce_suggested_item(suggestion) or {}
    if enrich and item_needs_enrichment(row):
        seed = f"{row.get('name', '')}. {row.get('description', '')}. {row.get('effects', '')}".strip()
        patch = run_item_analyst(seed, api_key_override=api_key_override)
        row = merge_item_suggestion(row, patch)
    if not str(row.get("prompt_blurb") or "").strip():
        desc = str(row.get("description") or "").strip()
        if desc:
            row["prompt_blurb"] = desc[:160]
        elif str(row.get("name") or "").strip():
            row["prompt_blurb"] = str(row.get("name") or "").strip()
    payload: Dict[str, Any] = {
        "name": row.get("name"),
        "description": row.get("description") or "",
        "prompt_blurb": row.get("prompt_blurb") or "",
        "slot": row.get("slot") or "",
        "effects": row.get("effects") or "",
        "tags": list(row.get("tags") or []),
        "stackable": bool(row.get("stackable", True)),
        "default_qty": int(row.get("default_qty") or 1),
    }
    if row.get("id"):
        payload["id"] = row["id"]
    return payload


def provision_world_assets(
    world_id: str,
    techniques: Optional[List[Any]] = None,
    items: Optional[List[Any]] = None,
    *,
    enrich: bool = False,
    api_key_override: Optional[str] = None,
) -> Dict[str, Any]:
    """Create library techniques/items from Architect suggestions and link to a world."""
    wid = (world_id or "").strip().lower()
    if not wid:
        raise ValueError("world_id required")
    if not world_exists(wid):
        raise FileNotFoundError(wid)

    from engine.library_ops import create_item, create_technique, link_item, link_technique

    created_techniques: List[Dict[str, Any]] = []
    created_items: List[Dict[str, Any]] = []
    errors: List[Dict[str, str]] = []

    for raw in techniques or []:
        try:
            payload = _prepare_technique_for_library(
                raw if isinstance(raw, dict) else {"name": str(raw or "")},
                enrich=enrich,
                api_key_override=api_key_override,
            )
            if not str(payload.get("name") or "").strip():
                continue
            created = create_technique(payload)
            link_technique(created["id"], world_id=wid)
            created_techniques.append(created)
        except Exception as ex:
            label = ""
            if isinstance(raw, dict):
                label = str(raw.get("name") or raw.get("id") or "")
            elif raw is not None:
                label = str(raw)
            errors.append({"kind": "technique", "name": label, "error": str(ex)})

    for raw in items or []:
        try:
            payload = _prepare_item_for_library(
                raw if isinstance(raw, dict) else {"name": str(raw or "")},
                enrich=enrich,
                api_key_override=api_key_override,
            )
            if not str(payload.get("name") or "").strip():
                continue
            created = create_item(payload)
            link_item(created["id"], world_id=wid)
            created_items.append(created)
        except Exception as ex:
            label = ""
            if isinstance(raw, dict):
                label = str(raw.get("name") or raw.get("id") or "")
            elif raw is not None:
                label = str(raw)
            errors.append({"kind": "item", "name": label, "error": str(ex)})

    if created_techniques or created_items:
        _ensure_world_mechanics(wid)

    return {
        "world_id": wid,
        "created_techniques": created_techniques,
        "created_items": created_items,
        "errors": errors,
    }


def _read_world_json_file(world_id: str, filename: str, default: Any) -> Any:
    path = world_dir(world_id) / filename
    if not path.is_file():
        return default
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def load_world_lore_bundle(world_id: str) -> Dict[str, Any]:
    data = _read_world_json_file(world_id, "world_lore.json", {})
    return data if isinstance(data, dict) else {}


def save_world_lore_bundle(world_id: str, data: Dict[str, Any]) -> None:
    if not isinstance(data, dict):
        raise ValueError("world_lore must be a JSON object")
    entries = data.get("entries")
    if entries is not None and not isinstance(entries, list):
        raise ValueError("world_lore.entries must be an array")
    path = world_dir(world_id) / "world_lore.json"
    write_json_atomic(path, data)
    _recompile_nce(world_id)


def _slug_location_id(name: str) -> str:
    from engine.location.tree import place_words

    return "_".join(place_words(name)) or str(name or "").strip() or "location"


def normalize_location_entry(raw: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(raw, dict):
        return None
    name = str(raw.get("name") or raw.get("id") or "").strip()
    if not name:
        return None
    from engine.location.place_facts import normalize_place_details

    loc_id = str(raw.get("id") or "").strip() or _slug_location_id(name)
    parent = str(raw.get("parent") or "").strip()
    description = str(raw.get("description") or raw.get("desc") or "").strip()
    return {
        "id": loc_id,
        "name": name,
        "parent": parent,
        "description": description,
        **normalize_place_details(raw),
    }


def normalize_locations_list(raw: Any) -> List[Dict[str, Any]]:
    if not isinstance(raw, list):
        return []
    out: List[Dict[str, Any]] = []
    seen: set[str] = set()
    for item in raw:
        row = normalize_location_entry(item)
        if not row:
            continue
        # Distinct ids are distinct places. Rows that omit id share a slug of
        # the name, so those still collapse. The same id collapses too.
        key = row["id"].strip().lower()
        if not key or key in seen:
            continue
        seen.add(key)
        out.append(row)
    return out


def load_locations(world_id: str) -> List[Dict[str, str]]:
    path = world_dir(world_id) / "locations.json"
    if not path.is_file():
        return []
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError):
        return []
    if isinstance(data, dict) and isinstance(data.get("locations"), list):
        return normalize_locations_list(data["locations"])
    if isinstance(data, list):
        return normalize_locations_list(data)
    return []


def sync_world_locations_to_db(locations: List[Dict[str, str]], *, world_id: str) -> int:
    """Upsert location entities + parent/description attributes for narrator spatial context."""
    from engine.memory_store import create_entity, ensure_schema, set_attribute

    ensure_schema()
    synced = 0
    for loc in locations or []:
        name = str(loc.get("name") or "").strip()
        if not name:
            continue
        eid = create_entity(name, "location", world_id=world_id)
        parent = str(loc.get("parent") or "").strip()
        if parent:
            set_attribute(eid, "location.parent", parent, "text", source="studio")
        description = str(loc.get("description") or "").strip()
        if description:
            set_attribute(eid, "profile.description", description, "text", source="studio")
        synced += 1
    return synced


def _remove_location_entities_absent_from_pack(
    world_id: str,
    locations: List[Dict[str, str]],
) -> int:
    """Drop this world's location rows that the saved pack no longer lists.

    Spatial context selects ``entities.type = 'location'``. Characters, items,
    and locations in other worlds are not in that set.
    """
    from engine.memory_store import _connect, ensure_schema, purge_character_from_db

    wid = str(world_id or "").strip()
    if not wid:
        return 0
    kept = {
        str(loc.get("name") or "").strip().lower()
        for loc in locations or []
        if str(loc.get("name") or "").strip()
    }
    ensure_schema()
    conn = _connect()
    try:
        rows = conn.execute(
            "SELECT name FROM entities WHERE world_id = ? AND lower(type) = 'location'",
            (wid,),
        ).fetchall()
    finally:
        conn.close()
    removed = 0
    for row in rows:
        name = str(row["name"] or "").strip()
        if not name or name.lower() in kept:
            continue
        purge_character_from_db(wid, name)
        removed += 1
    return removed


def save_locations(world_id: str, locations: List[Dict[str, Any]]) -> List[Dict[str, str]]:
    rows = normalize_locations_list(locations)
    path = world_dir(world_id) / "locations.json"
    write_json_atomic(path, {"locations": rows})
    sync_world_locations_to_db(rows, world_id=world_id)
    _remove_location_entities_absent_from_pack(world_id, rows)
    return rows


def normalize_secrets_list(raw: Any) -> List[Dict[str, Any]]:
    from engine.secrets import normalize_secrets_list as _normalize

    return _normalize(raw)


def load_secrets(world_id: str) -> List[Dict[str, Any]]:
    path = world_dir(world_id) / "secrets.json"
    if not path.is_file():
        return []
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError):
        return []
    return normalize_secrets_list(data)


def save_secrets(world_id: str, secrets: Any) -> List[Dict[str, Any]]:
    rows = normalize_secrets_list(secrets)
    path = world_dir(world_id) / "secrets.json"
    write_json_atomic(path, {"secrets": rows})
    return rows


def load_factions(world_id: str) -> List[Dict[str, Any]]:
    from engine.factions import normalize_factions_list

    path = world_dir(world_id) / "factions.json"
    if not path.is_file():
        return []
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return []
    return normalize_factions_list(data)


def save_factions(world_id: str, factions: Any) -> List[Dict[str, Any]]:
    from engine.factions import normalize_factions_list

    rows = normalize_factions_list(factions)
    path = world_dir(world_id) / "factions.json"
    # A world that has none does not get an empty file.
    if rows or path.is_file():
        write_json_atomic(path, {"factions": rows})
    return rows


def load_storylines(world_id: str) -> List[Dict[str, Any]]:
    from engine.storylines.authored import normalize_storylines_list

    path = world_dir(world_id) / "storylines.json"
    if not path.is_file():
        return []
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return []
    return normalize_storylines_list(data)


def save_storylines(world_id: str, storylines: Any) -> List[Dict[str, Any]]:
    from engine.storylines.authored import normalize_storylines_list

    rows = normalize_storylines_list(storylines)
    path = world_dir(world_id) / "storylines.json"
    # A world that has none does not get an empty file.
    if rows or path.is_file():
        write_json_atomic(path, {"storylines": rows})
    return rows


def _scenario_save_row(norm: Dict[str, Any]) -> Dict[str, Any]:
    """Persist split fields; omit empty optionals and the compat ``scenario`` alias."""
    row: Dict[str, Any] = {
        "title": str(norm.get("title") or "Scenario").strip() or "Scenario",
        "first_message": str(norm.get("first_message") or "").strip(),
        "context": str(norm.get("context") or "").strip(),
    }
    location = str(norm.get("location") or "").strip()
    if location:
        row["location"] = location
    characters = norm.get("characters")
    if isinstance(characters, list) and characters:
        row["characters"] = [str(c).strip() for c in characters if str(c).strip()]
    return row


def normalize_scenarios_list(scenarios: List[Any]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    seen: set[str] = set()
    for row in scenarios or []:
        norm = normalize_scenario_entry(row)
        if not norm:
            continue
        preset_id = str(row.get("id") or "").strip() if isinstance(row, dict) else ""
        key = _preset_fingerprint(
            str(norm.get("title") or ""),
            str(norm.get("first_message") or ""),
            str(norm.get("context") or ""),
            preset_id,
        )
        if not key or key in seen:
            continue
        seen.add(key)
        out.append(norm)
    return out


def load_scenarios(world_id: str) -> List[Dict[str, Any]]:
    path = world_dir(world_id) / "scenarios.json"
    if not path.is_file():
        return []
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError):
        return []
    if isinstance(data, dict) and isinstance(data.get("scenarios"), list):
        return normalize_scenarios_list(data["scenarios"])
    if isinstance(data, list):
        return normalize_scenarios_list(data)
    return []


def save_scenarios(world_id: str, scenarios: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    rows = normalize_scenarios_list(scenarios)
    path = world_dir(world_id) / "scenarios.json"
    write_json_atomic(path, {"scenarios": [_scenario_save_row(r) for r in rows]})
    return rows


HARD_RULE_MAX_CHARS = 300


def normalize_hard_rule_entry(raw: Any) -> Optional[Dict[str, str]]:
    """Normalize one pack hard-rule row to ``{id, text}`` (text ≤ 300 chars)."""
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return None
        return {"id": "", "text": text[:HARD_RULE_MAX_CHARS]}
    if not isinstance(raw, dict):
        return None
    text = str(
        raw.get("text")
        or raw.get("rule_text")
        or raw.get("rule")
        or raw.get("body")
        or ""
    ).strip()
    if not text:
        return None
    rid = str(raw.get("id") or "").strip()
    return {"id": rid, "text": text[:HARD_RULE_MAX_CHARS]}


def normalize_hard_rules_list(raw: Any) -> List[Dict[str, str]]:
    """Accept a list, ``{hard_rules: [...]}``, or plain string list; dedupe by text."""
    if isinstance(raw, dict):
        raw = raw.get("hard_rules")
    if not isinstance(raw, list):
        return []
    out: List[Dict[str, str]] = []
    seen: set[str] = set()
    for row in raw:
        norm = normalize_hard_rule_entry(row)
        if not norm:
            continue
        key = norm["text"].lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(norm)
    return out


def _hard_rules_from_sqlite(world_id: str) -> List[Dict[str, str]]:
    from engine.memory_store import get_active_rules, get_entity_id_by_name

    eid = get_entity_id_by_name(world_id, world_id=world_id)
    if not eid:
        return []
    out: List[Dict[str, str]] = []
    for row in get_active_rules("world", int(eid)):
        text = str(row.get("rule_text") or "").strip()
        if text:
            out.append({"id": "", "text": text[:HARD_RULE_MAX_CHARS]})
    return out


def load_hard_rules(world_id: str, *, hydrate_from_db: bool = False) -> List[Dict[str, str]]:
    """Load authored world hard rules. This read does not write the pack.

    When ``hard_rules.json`` is missing, legacy ``config.hard_rules`` is returned
    in memory. ``save_hard_rules`` is what writes the file and drops the config
    key. SQLite hydrate is also read-only, for rules that exist only in the DB.
    """
    path = world_dir(world_id) / "hard_rules.json"
    if path.is_file():
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, json.JSONDecodeError):
            data = None
        if data is not None:
            return normalize_hard_rules_list(data)

    cfg = load_config(world_id)
    if isinstance(cfg, dict) and "hard_rules" in cfg:
        rows = normalize_hard_rules_list(cfg.get("hard_rules"))
        if rows:
            return rows

    if hydrate_from_db:
        return _hard_rules_from_sqlite(world_id)
    return []


def sync_world_hard_rules_to_db(rules: List[Dict[str, str]], *, world_id: str) -> int:
    """Replace active world-scoped SQLite rules to match the authored pack.

    Pack is authoritative for world scope. Character-scoped rules are untouched.
    New rows are compiled in the background; removed rows are soft-deleted.
    """
    from engine.memory_store import (
        add_rule,
        create_entity,
        delete_rule,
        ensure_schema,
        get_active_rules,
        get_entity_id_by_name,
    )
    from engine.rule_compiler import compile_rule_in_background

    ensure_schema()
    wid = str(world_id or "").strip()
    if not wid:
        return 0

    eid = get_entity_id_by_name(wid, world_id=wid)
    if eid is None:
        eid = create_entity(wid, "world", is_player=False, world_id=wid)
    if eid is None:
        return 0

    desired = normalize_hard_rules_list(rules)
    desired_texts = {r["text"].strip() for r in desired if r.get("text")}
    desired_by_lower = {t.lower(): t for t in desired_texts}

    existing = get_active_rules("world", int(eid))
    existing_by_lower = {
        str(r.get("rule_text") or "").strip().lower(): r
        for r in existing
        if str(r.get("rule_text") or "").strip()
    }

    synced = 0
    for text in desired_texts:
        key = text.lower()
        if key in existing_by_lower:
            synced += 1
            continue
        rid = add_rule("world", int(eid), text)
        compile_rule_in_background(rid, text)
        synced += 1

    for key, row in existing_by_lower.items():
        if key not in desired_by_lower:
            delete_rule(int(row["id"]))

    return synced


def _drop_legacy_config_hard_rules(world_id: str) -> None:
    """Remove ``config.hard_rules`` after an explicit pack save.

    Reads leave the legacy key on disk and return it in memory. Saving the
    pack is what moves authority to ``hard_rules.json``.
    """
    cfg = load_config(world_id)
    if not isinstance(cfg, dict) or "hard_rules" not in cfg:
        return
    cfg.pop("hard_rules", None)
    save_config(world_id, cfg)


def save_hard_rules(world_id: str, rules: Any) -> List[Dict[str, str]]:
    rows = normalize_hard_rules_list(rules)
    path = world_dir(world_id) / "hard_rules.json"
    write_json_atomic(path, {"hard_rules": rows})
    sync_world_hard_rules_to_db(rows, world_id=world_id)
    _drop_legacy_config_hard_rules(world_id)
    return rows
