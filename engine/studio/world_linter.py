"""Pre-flight integrity checks for studio worlds."""

from __future__ import annotations

from typing import Any, Dict, List, Set

from engine import character_storage as cs
from engine.character_storage import _inventory_item_key
from engine.library_ops import ITEMS_FILE, TECHNIQUES_FILE, _read_json
from engine.studio.world_authoring import load_config, normalize_character_schema, world_exists


def _issue(
    code: str,
    message: str,
    *,
    severity: str = "error",
    **extra: Any,
) -> Dict[str, Any]:
    row: Dict[str, Any] = {"code": code, "message": message, "severity": severity}
    row.update(extra)
    return row


def _coerce_type(val: Any, expected: str) -> bool:
    t = (expected or "text").strip().lower()
    if t == "number":
        return isinstance(val, (int, float)) and not isinstance(val, bool)
    if t == "list":
        return isinstance(val, list)
    if t == "enum":
        return isinstance(val, str)
    return isinstance(val, str) or val is None


def _people_tokens(wid: str) -> Set[str]:
    people: Set[str] = set()
    for cid in cs.list_world_character_ids(wid):
        card = cs.load_character(wid, cid)
        people.add(str(cid).casefold())
        if isinstance(card, dict):
            people.add(str(card.get("name") or cid).strip().casefold())
    return people


def _place_issues(wid: str) -> List[Dict[str, Any]]:
    from engine.location.tree import loose_location_key
    from engine.studio.world_authoring import load_locations

    rows = load_locations(wid)
    known = {loose_location_key(row[key]) for row in rows for key in ("id", "name")}
    out: List[Dict[str, Any]] = []
    for row in rows:
        for label, target in [("sits inside", row["parent"]), *(("leads to", w["to"]) for w in row.get("leads_to") or [])]:
            if target and loose_location_key(target) not in known:
                out.append(
                    _issue(
                        "unknown_place",
                        f"Location '{row['name']}' {label} '{target}', which is not a location in this world.",
                        tab="world",
                        severity="warning",
                    )
                )
    return out


def _faction_issues(wid: str) -> List[Dict[str, Any]]:
    from engine.factions import PLAYER_TOKEN
    from engine.studio.world_authoring import load_factions

    factions = load_factions(wid)
    people = _people_tokens(wid)
    groups = {str(f[key]).casefold() for f in factions for key in ("id", "name")}
    out: List[Dict[str, Any]] = []

    def _warn(code: str, message: str) -> None:
        out.append(_issue(code, message, tab="world", severity="warning"))

    for faction in factions:
        name = faction["name"]
        if name.casefold() == "world":
            _warn("faction_name_reserved", "A faction is called 'World'. As a secret's audience, that word means everybody.")
        elif name.casefold() in people:
            _warn("faction_name_clash", f"'{name}' is both a faction and a character. A secret for '{name}' goes to the character only.")
        for member in faction["members"]:
            if member != PLAYER_TOKEN and member.casefold() not in people:
                _warn("unknown_faction_member", f"Faction '{name}' lists '{member}', who is not a character in this world.")
        for other in [*faction["allies"], *faction["enemies"]]:
            if other.casefold() not in groups:
                _warn("unknown_faction", f"Faction '{name}' names '{other}', which is not a faction in this world.")
    return out


def _storyline_issues(wid: str) -> List[Dict[str, Any]]:
    from engine.location.tree import loose_location_key
    from engine.studio.world_authoring import load_factions, load_locations, load_storylines

    known = _people_tokens(wid) | {str(f[key]).casefold() for f in load_factions(wid) for key in ("id", "name")}
    places = {loose_location_key(row[key]) for row in load_locations(wid) for key in ("id", "name")}
    out: List[Dict[str, Any]] = []
    for line in load_storylines(wid):
        wrong = [(name, "a character or faction") for name in [*line["who"], *line["against"]] if name.casefold() not in known]
        wrong += [(name, "a location") for name in line["places"] if loose_location_key(name) not in places]
        for name, kind in wrong:
            out.append(
                _issue(
                    "unknown_storyline_name",
                    f"Storyline '{line['title']}' names '{name}', which is not {kind} in this world.",
                    tab="world",
                    severity="warning",
                )
            )
    return out


def lint_world(world_id: str) -> Dict[str, Any]:
    """Validate entity resolution, character alignment, and schema types."""
    wid = (world_id or "").strip().lower()
    if not world_exists(wid):
        raise FileNotFoundError(wid)

    issues: List[Dict[str, Any]] = []
    cfg = load_config(wid)
    allowed_tech: Set[str] = {str(x).strip() for x in (cfg.get("techniques") or []) if str(x).strip()}
    allowed_items: Set[str] = {str(x).strip() for x in (cfg.get("items") or []) if str(x).strip()}
    has_allow_lists = bool(allowed_tech or allowed_items)

    all_tech = _read_json(TECHNIQUES_FILE)
    all_items = _read_json(ITEMS_FILE)

    for tid in allowed_tech:
        if tid not in all_tech:
            issues.append(
                _issue(
                    "missing_technique",
                    f"Technique '{tid}' is listed in config but missing from the global library.",
                    technique_id=tid,
                    tab="techniques",
                )
            )

    for iid in allowed_items:
        if iid not in all_items:
            issues.append(
                _issue(
                    "missing_item",
                    f"Item '{iid}' is listed in config but missing from the global library.",
                    item_id=iid,
                    tab="items",
                )
            )

    schema_rows = normalize_character_schema(cfg.get("character_schema"))
    schema_map = {str(r.get("name") or "").strip(): str(r.get("type") or "text").lower() for r in schema_rows}
    enum_values = {
        str(r.get("name") or "").strip(): [str(v) for v in (r.get("values") or [])]
        for r in schema_rows
        if str(r.get("type") or "").lower() == "enum"
    }

    for cid in cs.list_world_character_ids(wid):
        char = cs.load_character(wid, cid)
        if not isinstance(char, dict):
            continue
        cname = str(char.get("name") or cid).strip()

        for tid in char.get("base_techniques") or []:
            tid_s = str(tid).strip()
            if not tid_s:
                continue
            if tid_s not in all_tech:
                issues.append(
                    _issue(
                        "missing_technique",
                        f"Character '{cname}' references unknown technique '{tid_s}'.",
                        char_id=cid,
                        technique_id=tid_s,
                        tab="characters",
                    )
                )
            elif has_allow_lists and allowed_tech and tid_s not in allowed_tech:
                issues.append(
                    _issue(
                        "technique_not_allowed",
                        f"Technique '{tid_s}' on '{cname}' is not in this world's allow-list.",
                        char_id=cid,
                        technique_id=tid_s,
                        tab="characters",
                    )
                )

        for item in char.get("inventory") or []:
            iid = _inventory_item_key(item)
            if not iid:
                continue
            lib_key = iid
            if isinstance(item, dict) and item.get("id"):
                lib_key = str(item["id"]).strip()
            if lib_key not in all_items and iid not in all_items:
                issues.append(
                    _issue(
                        "missing_item",
                        f"Character '{cname}' inventory references unknown item '{lib_key}'.",
                        char_id=cid,
                        item_id=lib_key,
                        tab="characters",
                    )
                )
            elif has_allow_lists and allowed_items and lib_key not in allowed_items and iid not in allowed_items:
                issues.append(
                    _issue(
                        "item_not_allowed",
                        f"Item '{lib_key}' on '{cname}' is not in this world's allow-list.",
                        char_id=cid,
                        item_id=lib_key,
                        tab="characters",
                    )
                )

        wf = char.get("world_fields") if isinstance(char.get("world_fields"), dict) else {}
        for fname, val in wf.items():
            fn = str(fname or "").strip()
            if not fn:
                continue
            if fn not in schema_map:
                issues.append(
                    _issue(
                        "unknown_schema_field",
                        f"Character '{cname}' has world field '{fn}' not defined in character_schema.",
                        char_id=cid,
                        field=fn,
                        tab="schema",
                        severity="warning",
                    )
                )
                continue
            expected = schema_map[fn]
            if not _coerce_type(val, expected):
                issues.append(
                    _issue(
                        "schema_type_mismatch",
                        f"Field '{fn}' on '{cname}' should be {expected}, got {type(val).__name__}.",
                        char_id=cid,
                        field=fn,
                        expected_type=expected,
                        tab="schema",
                    )
                )
            elif expected == "enum":
                allowed = enum_values.get(fn) or []
                if allowed and str(val) not in allowed:
                    issues.append(
                        _issue(
                            "schema_enum_mismatch",
                            f"Field '{fn}' on '{cname}' must be one of: {', '.join(allowed)}.",
                            char_id=cid,
                            field=fn,
                            tab="schema",
                        )
                    )

    issues.extend(_faction_issues(wid))
    issues.extend(_place_issues(wid))
    issues.extend(_storyline_issues(wid))

    errors = [i for i in issues if i.get("severity") == "error"]
    return {
        "world_id": wid,
        "ok": len(errors) == 0,
        "issue_count": len(issues),
        "error_count": len(errors),
        "warning_count": len(issues) - len(errors),
        "issues": issues,
    }
