import json
import logging
import shutil
from pathlib import Path
from typing import Any, Dict, List, Optional
from engine.authoring import WORLDS_DIR
from engine.studio.media_manager import (
    list_world_track_files,
    load_music_metadata_file,
    world_cover_api_url,
)

logger = logging.getLogger(__name__)
STANDALONE_SLUG = "standalone"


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
        cfg.write_text(json.dumps(minimal, indent=2, ensure_ascii=False), encoding="utf-8")
    for name in ("world.json", "techniques.json", "items.json", "examples.json"):
        p = d / name
        if not p.exists():
            if name == "world.json":
                p.write_text('{"setting": "Standalone mode."}', encoding="utf-8")
            elif name == "techniques.json":
                p.write_text("{}", encoding="utf-8")
            else:
                p.write_text("{}", encoding="utf-8")

def world_exists(world_id: str) -> bool:
    wid = (world_id or "").strip().lower()
    if not wid:
        return False
    return (WORLDS_DIR / wid).is_dir() and (WORLDS_DIR / wid / "config.json").is_file()


def delete_world_folder(world_id: str) -> None:
    """Remove worlds/<slug>/ entirely. Refuses standalone."""
    wid = (world_id or "").strip().lower()
    if not wid or wid == STANDALONE_SLUG:
        raise ValueError("cannot delete standalone world")
    if not world_exists(wid):
        raise FileNotFoundError(wid)
    shutil.rmtree(WORLDS_DIR / wid)

def mark_library_dirty_for_used_by(game_session: Dict[str, Any], used_by: List[str]) -> None:
    """Reload active session when a global library entry linked to these worlds changes."""
    from engine.catalog_patches import world_ids_from_used_by

    for wid in world_ids_from_used_by(used_by):
        mark_studio_dirty_if_active(game_session, wid)


def mark_studio_dirty_if_active(game_session: Dict[str, Any], world_id: str) -> None:
    ctx = game_session.get("context")
    if not ctx:
        return
    sm = ctx.get("state_manager")
    if sm is None or not hasattr(sm, "world_name"):
        return
    if str(getattr(sm, "world_name", "")).strip().lower() == str(world_id).strip().lower():
        game_session["studio_dirty"] = True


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
    game_session.pop("studio_dirty", None)

def load_config(world_id: str) -> Dict[str, Any]:
    p = WORLDS_DIR / world_id / "config.json"
    if not p.is_file():
        return {}
    try:
        with open(p, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}

def save_config(world_id: str, config: Dict[str, Any]) -> None:
    p = WORLDS_DIR / world_id / "config.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(config, f, indent=2, ensure_ascii=False)

def studio_world_payload(world_id: str) -> Dict[str, Any]:
    wdir = WORLDS_DIR / world_id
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
        "examples": load_examples(world_id),
        "dialogue_exchanges": load_dialogue_exchanges(world_id),
        "universe": load_universe_file(world_id),
        "locations": load_locations(world_id),
        "secrets": load_secrets(world_id),
        "starting_scenarios": load_scenarios(world_id),
        "hard_rules": load_hard_rules(world_id, hydrate_from_db=True),
        "characters": char_keys,
        "tracks": track_files,
        "music_metadata": music_meta if isinstance(music_meta, dict) else {},
        "cover_image": cover_image,
    }

def write_techniques_file(world_id: str, techniques: Dict[str, Any]) -> None:
    p = WORLDS_DIR / world_id / "techniques.json"
    if not p.parent.is_dir():
        raise FileNotFoundError(world_id)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(techniques, f, indent=2, ensure_ascii=False)


def write_items_file(world_id: str, items: Dict[str, Any]) -> None:
    p = WORLDS_DIR / world_id / "items.json"
    if not p.parent.is_dir():
        raise FileNotFoundError(world_id)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(items, f, indent=2, ensure_ascii=False)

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
    """Write keyed lore sections to world.json (top-level keys, jjk-style)."""
    path = WORLDS_DIR / world_id / "world.json"
    data: Dict[str, Any] = {}
    if path.is_file():
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            data = {}
    if not isinstance(data, dict):
        data = {}

    reserved = {"intro_message", "world_name", "sections"}
    for key in list(data.keys()):
        if key in reserved:
            continue
        if isinstance(data.get(key), str):
            del data[key]
    data.pop("sections", None)

    for key, text in (sections or {}).items():
        k = str(key or "").strip().lower().replace(" ", "_")
        k = "".join(ch for ch in k if ch.isalnum() or ch == "_")
        if not k:
            continue
        body = str(text or "").strip()
        if body:
            data[k] = body

    if intro_message is not None:
        data["intro_message"] = str(intro_message).strip()

    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)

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

    path = WORLDS_DIR / world_id / "world.json"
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
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)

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
    from engine.studio_analyst import (
        _coerce_suggested_technique,
        compile_technique_description,
        merge_technique_suggestion,
        run_technique_analyst,
        technique_needs_enrichment,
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
    from engine.studio_analyst import (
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

    if techniques or items:
        _ensure_world_mechanics(wid)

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

    return {
        "world_id": wid,
        "created_techniques": created_techniques,
        "created_items": created_items,
        "errors": errors,
    }


def _read_world_json_file(world_id: str, filename: str, default: Any) -> Any:
    path = WORLDS_DIR / world_id / filename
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
    path = WORLDS_DIR / world_id / "world_lore.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    _recompile_nce(world_id)


def load_examples(world_id: str) -> Dict[str, Any]:
    data = _read_world_json_file(world_id, "examples.json", {})
    return data if isinstance(data, dict) else {}


def save_examples(world_id: str, data: Dict[str, Any]) -> None:
    if not isinstance(data, dict):
        raise ValueError("examples must be a JSON object")
    path = WORLDS_DIR / world_id / "examples.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


def normalize_dialogue_exchanges_input(raw: Any) -> List[Dict[str, Any]]:
    if isinstance(raw, str):
        out: List[Dict[str, Any]] = []
        for idx, line in enumerate(raw.splitlines(), start=1):
            chunk = line.strip()
            if not chunk:
                continue
            try:
                obj = json.loads(chunk)
            except json.JSONDecodeError as exc:
                raise ValueError(f"line {idx}: invalid JSON") from exc
            if not isinstance(obj, dict):
                raise ValueError(f"line {idx}: each JSONL row must be an object")
            out.append(obj)
        return out
    if isinstance(raw, list):
        return [x for x in raw if isinstance(x, dict)]
    if isinstance(raw, dict) and isinstance(raw.get("exchanges"), list):
        return [x for x in raw["exchanges"] if isinstance(x, dict)]
    raise ValueError("dialogue_exchanges must be a JSON array or JSONL text")


def load_dialogue_exchanges(world_id: str) -> List[Dict[str, Any]]:
    path = WORLDS_DIR / world_id / "dialogue_exchanges.jsonl"
    if not path.is_file():
        return []
    out: List[Dict[str, Any]] = []
    try:
        with open(path, "r", encoding="utf-8") as f:
            for line in f:
                chunk = line.strip()
                if not chunk:
                    continue
                try:
                    obj = json.loads(chunk)
                except json.JSONDecodeError:
                    continue
                if isinstance(obj, dict):
                    out.append(obj)
    except OSError:
        return []
    return out


def save_dialogue_exchanges(world_id: str, entries: List[Dict[str, Any]]) -> None:
    if not isinstance(entries, list):
        raise ValueError("dialogue_exchanges must be an array")
    path = WORLDS_DIR / world_id / "dialogue_exchanges.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        for ent in entries:
            if isinstance(ent, dict):
                f.write(json.dumps(ent, ensure_ascii=False) + "\n")


def load_universe_file(world_id: str) -> Dict[str, Any]:
    from engine.universe_manager import get_universe_state

    uni = get_universe_state(world_id)
    return uni if isinstance(uni, dict) else {}


def save_universe_file(world_id: str, data: Dict[str, Any]) -> None:
    from engine.universe_manager import save_universe_state

    if not isinstance(data, dict):
        raise ValueError("universe must be a JSON object")
    save_universe_state(world_id, data)


def merge_config_import(world_id: str, incoming: Dict[str, Any]) -> None:
    """Merge recognized config.json keys from an import blob."""
    if not isinstance(incoming, dict):
        raise ValueError("config must be a JSON object")
    cfg = load_config(world_id)
    merge_keys = (
        "world_name",
        "system_directive",
        "narrator_style",
        "mechanics",
        "lore",
        "forbidden_words",
        "terminology",
        "system_math",
        "nce",
        "rag",
        "ui_config",
        "system_runtime",
        "techniques",
        "items",
        "tracks",
        "characters",
    )
    for key in merge_keys:
        if key in incoming:
            cfg[key] = incoming[key]
    if "character_schema" in incoming:
        cfg["character_schema"] = normalize_character_schema(incoming["character_schema"])
    # Pack hard rules live in hard_rules.json, not config.json.
    cfg.pop("hard_rules", None)
    save_config(world_id, cfg)
    if "hard_rules" in incoming:
        save_hard_rules(world_id, normalize_hard_rules_list(incoming.get("hard_rules")))


def import_world_json_bundle(world_id: str, bundle: Dict[str, Any]) -> Dict[str, Any]:
    """Apply top-level keys from an AI/wiki conversion blob onto disk."""
    if not isinstance(bundle, dict):
        raise ValueError("bundle must be a JSON object")

    applied: List[str] = []

    config_blob = bundle.get("config")
    if isinstance(config_blob, dict):
        merge_config_import(world_id, config_blob)
        applied.append("config")

    world_blob = bundle.get("world")
    if world_blob is None:
        world_blob = bundle.get("world_rules")
    if world_blob is None and is_lore_bundle_shape(bundle):
        world_blob = {
            k: v
            for k, v in bundle.items()
            if isinstance(v, str) and k not in {"intro_message"}
        }
    if isinstance(world_blob, dict):
        sections = {
            str(k): str(v)
            for k, v in world_blob.items()
            if k not in {"intro_message", "world_name", "sections"} and isinstance(v, str) and str(v).strip()
        }
        intro = world_blob.get("intro_message")
        if sections or intro is not None:
            merge_world_lore_sections(
                world_id,
                sections,
                intro_message=str(intro).strip() if intro is not None else None,
            )
            applied.append("world")

    if isinstance(bundle.get("world_lore"), dict):
        save_world_lore_bundle(world_id, bundle["world_lore"])
        applied.append("world_lore")

    if isinstance(bundle.get("examples"), dict):
        save_examples(world_id, bundle["examples"])
        applied.append("examples")

    if bundle.get("dialogue_exchanges") is not None:
        entries = normalize_dialogue_exchanges_input(bundle["dialogue_exchanges"])
        save_dialogue_exchanges(world_id, entries)
        applied.append("dialogue_exchanges")

    if isinstance(bundle.get("universe"), dict):
        save_universe_file(world_id, bundle["universe"])
        applied.append("universe")

    if bundle.get("locations") is not None:
        save_locations(world_id, normalize_locations_list(bundle.get("locations")))
        applied.append("locations")

    if bundle.get("secrets") is not None:
        save_secrets(world_id, bundle.get("secrets"))
        applied.append("secrets")

    if bundle.get("starting_scenarios") is not None or bundle.get("scenarios") is not None:
        raw = bundle.get("starting_scenarios")
        if raw is None:
            raw = bundle.get("scenarios")
        save_scenarios(world_id, normalize_scenarios_list(raw if isinstance(raw, list) else []))
        applied.append("scenarios")

    if bundle.get("hard_rules") is not None:
        save_hard_rules(world_id, normalize_hard_rules_list(bundle.get("hard_rules")))
        applied.append("hard_rules")

    if isinstance(bundle.get("technique_patches"), dict):
        from engine.catalog_patches import merge_technique_patches

        merge_technique_patches(world_id, bundle["technique_patches"])
        applied.append("technique_patches")

    if isinstance(bundle.get("item_patches"), dict):
        from engine.catalog_patches import merge_item_patches

        merge_item_patches(world_id, bundle["item_patches"])
        applied.append("item_patches")

    if isinstance(bundle.get("techniques"), dict) and not isinstance(bundle.get("config"), dict):
        write_techniques_file(world_id, bundle["techniques"])
        applied.append("techniques")

    if isinstance(bundle.get("items"), dict) and not isinstance(bundle.get("config"), dict):
        write_items_file(world_id, bundle["items"])
        applied.append("items")

    char_blob = bundle.get("characters")
    if isinstance(char_blob, dict) and char_blob:
        from engine.library_ops import import_library_characters

        import_library_characters(char_blob, skip_existing=False, world_id=world_id, link_to_world=True)
        applied.append("characters")

    if not applied and is_lore_bundle_shape(bundle):
        sections = {
            str(k): str(v)
            for k, v in bundle.items()
            if k not in {"intro_message", "world_name", "sections"} and isinstance(v, str) and str(v).strip()
        }
        intro = bundle.get("intro_message")
        if sections or intro is not None:
            merge_world_lore_sections(
                world_id,
                sections,
                intro_message=str(intro).strip() if intro is not None else None,
            )
            applied.append("world")

    return {"status": "ok", "applied": applied}


def _slug_location_id(name: str) -> str:
    import re

    s = re.sub(r"[^a-z0-9]+", "_", str(name or "").strip().lower())
    return s.strip("_") or "location"


def normalize_location_entry(raw: Any) -> Optional[Dict[str, str]]:
    if not isinstance(raw, dict):
        return None
    name = str(raw.get("name") or raw.get("id") or "").strip()
    if not name:
        return None
    loc_id = str(raw.get("id") or "").strip() or _slug_location_id(name)
    parent = str(raw.get("parent") or "").strip()
    description = str(raw.get("description") or raw.get("desc") or "").strip()
    return {
        "id": loc_id,
        "name": name,
        "parent": parent,
        "description": description,
    }


def normalize_locations_list(raw: Any) -> List[Dict[str, str]]:
    if not isinstance(raw, list):
        return []
    out: List[Dict[str, str]] = []
    seen: set[str] = set()
    for item in raw:
        row = normalize_location_entry(item)
        if not row:
            continue
        key = row["name"].lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(row)
    return out


def load_locations(world_id: str) -> List[Dict[str, str]]:
    path = WORLDS_DIR / world_id / "locations.json"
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


def save_locations(world_id: str, locations: List[Dict[str, Any]]) -> List[Dict[str, str]]:
    rows = normalize_locations_list(locations)
    path = WORLDS_DIR / world_id / "locations.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"locations": rows}, f, indent=2, ensure_ascii=False)
    sync_world_locations_to_db(rows, world_id=world_id)
    return rows


def normalize_secrets_list(raw: Any) -> List[Dict[str, Any]]:
    from engine.secrets import normalize_secrets_list as _normalize

    return _normalize(raw)


def load_secrets(world_id: str) -> List[Dict[str, Any]]:
    path = WORLDS_DIR / world_id / "secrets.json"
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
    path = WORLDS_DIR / world_id / "secrets.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"secrets": rows}, f, indent=2, ensure_ascii=False)
    return rows


def normalize_scenario_entry(raw: Any) -> Optional[Dict[str, str]]:
    if not isinstance(raw, dict):
        return None
    scenario = str(
        raw.get("scenario") or raw.get("scene") or raw.get("description") or ""
    ).strip()
    if not scenario:
        return None
    title = str(raw.get("title") or raw.get("name") or "Scenario").strip() or "Scenario"
    return {"title": title, "scenario": scenario}


def normalize_scenarios_list(scenarios: List[Any]) -> List[Dict[str, str]]:
    out: List[Dict[str, str]] = []
    seen: set[str] = set()
    for row in scenarios or []:
        norm = normalize_scenario_entry(row)
        if not norm:
            continue
        key = norm["scenario"].lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(norm)
    return out


def load_scenarios(world_id: str) -> List[Dict[str, str]]:
    path = WORLDS_DIR / world_id / "scenarios.json"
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


def save_scenarios(world_id: str, scenarios: List[Dict[str, Any]]) -> List[Dict[str, str]]:
    rows = normalize_scenarios_list(scenarios)
    path = WORLDS_DIR / world_id / "scenarios.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"scenarios": rows}, f, indent=2, ensure_ascii=False)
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
    """Load authored world hard rules from ``hard_rules.json`` (pack source of truth).

    Migration order when the file is missing:
    1. ``config.hard_rules`` (legacy import key) → write ``hard_rules.json`` and drop from config
    2. Optional SQLite hydrate for Studio when rules were authored only via the live Rules API
    """
    path = WORLDS_DIR / world_id / "hard_rules.json"
    if path.is_file():
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, json.JSONDecodeError):
            data = None
        if data is not None:
            return normalize_hard_rules_list(data)

    cfg_path = WORLDS_DIR / world_id / "config.json"
    if cfg_path.is_file():
        try:
            cfg = load_config(world_id)
        except Exception:
            cfg = {}
        if isinstance(cfg, dict) and "hard_rules" in cfg:
            rows = normalize_hard_rules_list(cfg.get("hard_rules"))
            cfg.pop("hard_rules", None)
            try:
                save_config(world_id, cfg)
            except Exception:
                pass
            if rows:
                # Persist migrated pack without re-entering config merge.
                path.parent.mkdir(parents=True, exist_ok=True)
                with open(path, "w", encoding="utf-8") as f:
                    json.dump({"hard_rules": rows}, f, indent=2, ensure_ascii=False)
                try:
                    sync_world_hard_rules_to_db(rows, world_id=world_id)
                except Exception:
                    pass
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


def save_hard_rules(world_id: str, rules: Any) -> List[Dict[str, str]]:
    rows = normalize_hard_rules_list(rules)
    path = WORLDS_DIR / world_id / "hard_rules.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"hard_rules": rows}, f, indent=2, ensure_ascii=False)
    sync_world_hard_rules_to_db(rows, world_id=world_id)
    return rows


def is_lore_bundle_shape(obj: Dict[str, Any]) -> bool:
    """True when top-level keys look like world.json prose sections."""
    if not isinstance(obj, dict) or not obj:
        return False
    if any(k in obj for k in ("config", "world_lore", "examples", "characters", "universe")):
        return False
    str_vals = sum(1 for v in obj.values() if isinstance(v, str) and v.strip())
    return str_vals >= 2