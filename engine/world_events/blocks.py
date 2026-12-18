"""Python checks that may authorize an off-screen beat.

Relation, place, and stat only. A lore sentence is not a condition, and a
true block does not by itself change hit points or write a new relation.
A card relationship counts only when it carries a strength and the save
has no row for that pair.
"""

from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional, Sequence

CONDITION_BLOCKS = frozenset({
    "relation_hostile",
    "relation_close",
    "relation_hate",
    "relation_enemy",
    "relation_rival",
    "relation_fear",
    "relation_ex",
    "relation_spouse",
    "relation_lover",
    "relation_family",
    "relation_mentor",
    "relation_friend",
    "relation_ally",
    "relation_trust",
    "relation_fond",
    "relation_crush",
    "relation_debt",
    "same_place",
    "stat_injured",
    "stat_exhausted",
    "has_condition",
})

_NEG_VALENCE = frozenset({"negative", "hostile", "bad", "hate", "hated"})
_POS_VALENCE = frozenset({"positive", "friendly", "warm", "good", "love", "loved"})
_BLANK_PLACES = frozenset({"", "unknown", "unspecified", "none", "null"})

_VALENCE_STRENGTH = 0.6
_PREDICATE_STRENGTH = 0.35
_HOSTILE_HEAT = 0.6
_NOTE_LIMIT = 140
_LABEL_LIMIT = 80
COOLDOWN_TURNS = 8
_MAX_WITNESSES = 6
# The lead condition always fires. Each later one must clear a higher roll,
# so four fulfilled conditions usually keep two or three.
_FIRE_PASS = (0.0, 0.25, 0.50, 0.75, 0.90)


def _strength(row: Dict[str, Any]) -> float:
    try:
        return float(row.get("strength") if row.get("strength") is not None else 0)
    except (TypeError, ValueError):
        return 0.0


def _pole(valence: Any) -> str:
    if isinstance(valence, bool):
        return ""
    if isinstance(valence, (int, float)):
        if valence < 0:
            return "neg"
        if valence > 0:
            return "pos"
        return ""
    text = str(valence or "").strip().lower()
    if text in _NEG_VALENCE or text.startswith("neg"):
        return "neg"
    if text in _POS_VALENCE or text.startswith("pos"):
        return "pos"
    return ""


def _ratio(stats: Dict[str, Any], num: str, den: str) -> Optional[float]:
    try:
        top = float(stats.get(num))
        bottom = float(stats.get(den))
    except (TypeError, ValueError):
        return None
    if bottom <= 0:
        return None
    return top / bottom


def person_is_dead(stats: Optional[Dict[str, Any]]) -> bool:
    ratio = _ratio(stats or {}, "hp", "max_hp")
    return ratio is not None and ratio <= 0


def _predicate_words(predicate: Any) -> set:
    import re
    return set(re.findall(r"[a-z]+", str(predicate or "").lower().replace("_", " ")))


def _atom(
    block: str,
    category: str,
    priority: int,
    reason: str,
    result: str,
    people: str,
    *,
    condition: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    atom = {
        "id": f"{block}:{reason}",
        "block": block,
        "category": category,
        "priority": priority,
        "reason": reason,
        "result": result,
        "people": people,
    }
    if condition is not None:
        atom["condition"] = condition
    return atom


def _row_atoms(row: Dict[str, Any], subject: str, obj: str) -> List[Dict[str, Any]]:
    """One atom per relation kind this row actually supports."""
    words = _predicate_words(row.get("predicate"))
    strength = _strength(row)
    pole = _pole(row.get("valence"))
    specific = strength >= _PREDICATE_STRENGTH
    found: List[Dict[str, Any]] = []

    def add(atom: Dict[str, Any]) -> None:
        if all(atom["id"] != held["id"] for held in found):
            found.append(atom)

    if specific and words & {"hate", "hates", "hated", "loathe", "loathes", "despise", "despised"}:
        add(_atom("relation_hate", "hostile", 10, "They hate each other.", "argued", f"{obj} had the worse of the argument."))
    if specific and words & {"enemy", "enemies"}:
        add(_atom("relation_enemy", "hostile", 20, "They are enemies.", "fought", "Neither of them yielded."))
    if specific and words & {"rival", "rivals", "rivalry"}:
        add(_atom("relation_rival", "hostile", 30, "They are rivals.", "competed", "Neither of them yielded."))
    if specific and words & {"fear", "fears", "feared", "afraid", "terrified"}:
        add(_atom("relation_fear", "fear", 40, f"{subject} fears {obj}.", "crossed", f"{subject} kept their distance."))
    if specific and words & {"ex"}:
        add(_atom("relation_ex", "ex", 45, "They used to be together.", "met", "It was not easy."))
    if specific and words & {"married", "spouse", "spouses", "husband", "wife", "engaged", "fiance", "fiancee"}:
        married = words & {"married", "spouse", "spouses", "husband", "wife"}
        reason = "They are married." if married else "They are engaged."
        add(_atom("relation_spouse", "close", 48, reason, "together", "They parted for now."))
    if specific and words & {"love", "loves", "loved", "lover", "lovers", "dating", "boyfriend", "girlfriend", "sweetheart"}:
        add(_atom("relation_lover", "close", 50, "They are lovers.", "together", "They parted unwillingly."))
    if specific and words & {"family", "kin", "sibling", "brother", "sister", "mother", "father", "parent", "daughter", "son"}:
        add(_atom("relation_family", "close", 60, "They are family.", "met", "They parted as family."))
    if specific and words & {"mentor", "teacher", "student", "pupil", "apprentice"}:
        if words & {"student", "pupil", "apprentice"} and not (words & {"mentor", "teacher"}):
            teacher, student = obj, subject
        else:
            teacher, student = subject, obj
        add(_atom("relation_mentor", "mentor", 70, f"{teacher} teaches {student}.", "met", "The lesson held."))
    if specific and words & {"friend", "friends", "friendship"}:
        add(_atom("relation_friend", "close", 80, "They are friends.", "met", "They parted on good terms."))
    if specific and words & {"ally", "allies"}:
        add(_atom("relation_ally", "close", 90, "They are allies.", "met", "They kept to the same side."))
    if specific and words & {"trust", "trusts", "trusted"}:
        add(_atom("relation_trust", "close", 100, "They trust each other.", "met", "That trust held."))
    if specific and words & {"fond"}:
        add(_atom("relation_fond", "close", 110, "They are fond of each other.", "met", "They parted warmly."))
    if specific and words & {"crush", "infatuated", "smitten"}:
        add(_atom("relation_crush", "close", 115, f"{subject} has a crush on {obj}.", "met", "Nothing was settled."))
    if specific and words & {"owe", "owes", "debt", "indebted"}:
        add(_atom("relation_debt", "debt", 120, f"{subject} owes {obj}.", "met", "The debt stood."))
    if specific and words & {"hostile"} and not found:
        add(_atom("relation_hostile", "hostile", 130, "They are hostile.", "fought", "Neither of them yielded."))
    if specific and words & {"close"} and not any(atom["category"] == "close" for atom in found):
        add(_atom("relation_close", "close", 140, "They are close.", "met", "They parted on the same terms."))
    if not found and pole == "neg" and strength >= _VALENCE_STRENGTH:
        add(_atom("relation_hostile", "hostile", 150, "They are hostile.", "fought", "Neither of them yielded."))
    if not found and pole == "pos" and strength >= _VALENCE_STRENGTH:
        add(_atom("relation_close", "close", 160, "They are close.", "met", "They parted on the same terms."))
    return found


def relation_blocks(row: Dict[str, Any]) -> List[str]:
    """Blocks this one relation row actually supports."""
    subject = str(row.get("subject") or "Someone").strip() or "Someone"
    obj = str(row.get("object") or "someone").strip() or "someone"
    found: List[str] = []
    for atom in _row_atoms(row, subject, obj):
        if atom["block"] not in found:
            found.append(atom["block"])
        if atom["category"] == "hostile" and "relation_hostile" not in found:
            found.append("relation_hostile")
        if atom["category"] == "close" and "relation_close" not in found:
            found.append("relation_close")
    return found


_DOWN_WORDS = frozenset({
    "stunned", "stun", "burnout", "paralyzed", "paralysed", "unconscious",
    "frozen", "incapacitated", "down", "downed",
})
_HARM_WORDS = frozenset({
    "bleeding", "bleed", "poisoned", "poison", "burning", "burn",
    "wounded", "wound", "injured", "injury", "sick", "cursed", "curse",
})
_KIND_RANK = {"down": 0, "harm": 1, "other": 2}


def _condition_label(key: str) -> str:
    raw = str(key or "").strip()
    words = raw.replace("_", " ").replace("-", " ").split()
    if not words:
        return ""
    if raw == raw.lower():
        return " ".join(word.capitalize() for word in words)
    return " ".join(words)


def _condition_kind(key: str) -> str:
    words = _predicate_words(key.replace("-", " "))
    if words & _DOWN_WORDS:
        return "down"
    if words & _HARM_WORDS:
        return "harm"
    return "other"


def _effect_is_active(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return int(value) != 0
    if isinstance(value, dict):
        raw = value.get("turns", value.get("duration", -1))
        try:
            return int(raw) != 0
        except (TypeError, ValueError):
            return True
    if value is None:
        return False
    return bool(str(value).strip())


def active_conditions(person: Optional[Dict[str, Any]]) -> List[Dict[str, str]]:
    """Every live status on this person. A card fact is not a condition."""
    if not isinstance(person, dict):
        return []
    found: List[Dict[str, str]] = []
    seen: set[str] = set()

    def _add(key: Any) -> None:
        label = _condition_label(str(key or ""))
        fold = _fold(label)
        if not label or fold in seen:
            return
        seen.add(fold)
        found.append({"key": fold, "label": label, "kind": _condition_kind(label)})

    effects = person.get("status_effects")
    if isinstance(effects, dict):
        for key, value in effects.items():
            if _effect_is_active(value):
                _add(key)
    listed = person.get("conditions")
    if isinstance(listed, (list, tuple)):
        for key in listed:
            _add(key)
    found.sort(key=lambda item: (_KIND_RANK.get(item["kind"], 9), item["label"].casefold()))
    return found


def _pair_conditions(left: Dict[str, Any], right: Dict[str, Any]) -> List[Dict[str, str]]:
    found: List[Dict[str, str]] = []
    seen: set[tuple] = set()
    for person in (left, right):
        name = str((person or {}).get("name") or "").strip()
        if not name:
            continue
        for cond in active_conditions(person):
            key = (_fold(name), cond["key"])
            if key in seen:
                continue
            seen.add(key)
            found.append({**cond, "who": name})
    found.sort(key=lambda item: (
        _KIND_RANK.get(item["kind"], 9),
        item["who"].casefold(),
        item["label"].casefold(),
    ))
    return found


def stat_blocks(stats: Optional[Dict[str, Any]]) -> List[str]:
    found: List[str] = []
    health = _ratio(stats or {}, "hp", "max_hp")
    if health is not None and 0 < health <= 0.4:
        found.append("stat_injured")
    energy = _ratio(stats or {}, "energy", "max_energy")
    if energy is not None and energy <= 0.25:
        found.append("stat_exhausted")
    return found


def _fold(value: Any) -> str:
    return str(value or "").strip().casefold()


def _places_match(
    left: str,
    right: str,
    index: Optional[Dict[str, Dict[str, Any]]] = None,
) -> bool:
    """True when two labels are the same room, or the same authored site."""
    if not left or not right:
        return False
    if _fold(left) == _fold(right):
        return True
    if not index:
        return False
    from engine.location.tree import same_site

    return same_site(left, right, index)


def _site_group_key(
    place: str,
    index: Optional[Dict[str, Dict[str, Any]]] = None,
) -> str:
    if index:
        from engine.location.tree import site_key

        keyed = site_key(place, index)
        if keyed:
            return keyed
    return _fold(place)


def _site_display(
    place: str,
    index: Optional[Dict[str, Dict[str, Any]]] = None,
) -> str:
    if not index:
        return place
    from engine.location.tree import site_key

    keyed = site_key(place, index)
    node = index.get(keyed) if keyed else None
    if isinstance(node, dict):
        label = str(node.get("name") or node.get("id") or "").strip()
        if label:
            return label
    return place


def _place(places: Dict[str, str], name: str) -> str:
    if not places:
        return ""
    direct = places.get(name)
    if direct is None:
        direct = places.get(name.casefold())
    if direct is None:
        for key, loc in places.items():
            if _fold(key) == _fold(name):
                direct = loc
                break
    text = str(direct or "").strip()
    if _fold(text) in _BLANK_PLACES:
        return ""
    return text


def _index_people(people: Sequence[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    indexed: Dict[str, Dict[str, Any]] = {}
    for person in people or []:
        if not isinstance(person, dict):
            continue
        name = str(person.get("name") or "").strip()
        if not name:
            continue
        indexed.setdefault(_fold(name), person)
    return indexed


def event_signature(people: Sequence[str], place: str) -> str:
    names = "|".join(sorted(_fold(name) for name in people if str(name or "").strip()))
    return f"{names}@{_fold(place)}"


def cooldown_blocks(
    signature: str,
    recent: Sequence[Dict[str, Any]],
    turn_number: int,
    *,
    window: int = COOLDOWN_TURNS,
) -> bool:
    """True when this pair already had a beat inside the cooldown."""
    if not signature:
        return False
    try:
        turn = int(turn_number)
    except (TypeError, ValueError):
        turn = 0
    for row in recent or []:
        if not isinstance(row, dict):
            continue
        if str(row.get("signature") or "") != signature:
            continue
        try:
            then = int(row.get("turn_number") or 0)
        except (TypeError, ValueError):
            continue
        if turn - then < window:
            return True
    return False


def _in_scene(name: str, scene_names: Iterable[str]) -> bool:
    folded = _fold(name)
    return any(_fold(other) == folded for other in scene_names or [])


def _is_player(name: str, player_names: Iterable[str]) -> bool:
    folded = _fold(name)
    return bool(folded) and any(_fold(other) == folded for other in player_names or [])


def _clip_text(value: Any, limit: int) -> str:
    cleaned = " ".join(str(value or "").split())
    if len(cleaned) <= limit:
        return cleaned
    head = cleaned[:limit].rsplit(" ", 1)[0].rstrip(".,;:")
    return head or cleaned[:limit].rstrip()


def _tone(strength: float, valence: Any, category: str) -> str:
    """How hot the tie still is. A lower number cools a hostile label."""
    pole = _pole(valence)
    hostile_kind = category in {"hostile", "fear"}
    if pole == "pos":
        return "warm"
    if pole == "neg" and not hostile_kind and strength >= _HOSTILE_HEAT:
        return "soured"
    if hostile_kind and strength >= _HOSTILE_HEAT and pole != "pos":
        return "hostile"
    if hostile_kind or pole == "neg":
        return "cooled"
    if strength < _HOSTILE_HEAT:
        return "faded"
    return "steady"


def _edge_from_row(row: Dict[str, Any], atoms: Sequence[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    label = _clip_text(row.get("predicate"), _LABEL_LIMIT)
    if not label or not atoms:
        return None
    lead = min(atoms, key=lambda atom: int(atom["priority"]))
    note = _clip_text(row.get("note") or row.get("context") or row.get("memo") or "", _NOTE_LIMIT)
    strength = _strength(row)
    return {
        "label": label,
        "note": note,
        "strength": strength,
        "tone": _tone(strength, row.get("valence"), str(lead.get("category") or "")),
    }


def _guides_from_edges(edges: Sequence[Dict[str, Any]]) -> tuple:
    held = [edge for edge in edges or [] if isinstance(edge, dict) and edge.get("label")]
    if not held:
        return [], ""
    hottest = max(held, key=lambda edge: float(edge.get("strength") or 0))
    tone = str(hottest.get("tone") or "steady")
    lines = [f"Label: {edge['label']}." for edge in held[:3]]
    notes = []
    for edge in held:
        note = str(edge.get("note") or "").strip()
        if note and note not in notes:
            notes.append(note)
        if len(notes) == 2:
            break
    lines.extend(f"Note: {note}" for note in notes)
    lines.append(f"Heat: {float(hottest.get('strength') or 0):.2f}, {tone}.")
    return lines, tone


def _card_strength(value: Any) -> Optional[float]:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number != number:
        return None
    return max(0.0, min(1.0, number))


def _pair_key(left: Any, right: Any) -> tuple:
    return tuple(sorted((_fold(left), _fold(right))))


def card_relation_rows(
    people: Sequence[Dict[str, Any]],
    live_relations: Sequence[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Numbered card relationships for pairs the save has not written yet.

    The context sentence stays on the card. A missing strength does not count.
    """
    covered = set()
    for row in live_relations or []:
        if not isinstance(row, dict):
            continue
        left = _fold(row.get("subject"))
        right = _fold(row.get("object"))
        if left and right:
            covered.add(_pair_key(left, right))
    rows: List[Dict[str, Any]] = []
    seen = set()
    for person in people or []:
        if not isinstance(person, dict):
            continue
        subject = str(person.get("name") or "").strip()
        triples = person.get("relationship_triples")
        if not subject or not isinstance(triples, list):
            continue
        for triple in triples:
            if not isinstance(triple, dict):
                continue
            strength = _card_strength(triple.get("strength"))
            if strength is None or strength < _PREDICATE_STRENGTH:
                continue
            obj = str(triple.get("object") or "").strip()
            predicate = str(triple.get("predicate") or "").strip()
            if not obj or not predicate:
                continue
            if _pair_key(subject, obj) in covered:
                continue
            directed = (_fold(subject), _fold(obj), predicate.casefold())
            if directed in seen:
                continue
            seen.add(directed)
            row = {
                "subject": subject,
                "object": obj,
                "predicate": predicate,
                "strength": strength,
            }
            note = _clip_text(triple.get("context") or triple.get("memo") or "", _NOTE_LIMIT)
            if note:
                row["note"] = note
            rows.append(row)
    return rows


def find_event_seeds(
    *,
    people: Sequence[Dict[str, Any]],
    relations: Sequence[Dict[str, Any]],
    places: Dict[str, str],
    scene_names: Sequence[str],
    player_names: Sequence[str],
    player_place: str = "",
    index: Optional[Dict[str, Dict[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    """A relation or a stat, plus the same place, can authorize a beat.

    People already in the player's scene are left to the narrator.
    Unknown names and the player are not participants.
    """
    indexed = _index_people(people)
    slots: Dict[tuple, Dict[str, Any]] = {}
    for row in relations or []:
        if not isinstance(row, dict):
            continue
        atoms = _row_atoms(
            row,
            str(row.get("subject") or "").strip(),
            str(row.get("object") or "").strip(),
        )
        if not atoms:
            continue
        left = indexed.get(_fold(row.get("subject")))
        right = indexed.get(_fold(row.get("object")))
        if left is None or right is None:
            continue
        left_name = str(left.get("name") or "").strip()
        right_name = str(right.get("name") or "").strip()
        if not left_name or not right_name or _fold(left_name) == _fold(right_name):
            continue
        if _is_player(left_name, player_names) or _is_player(right_name, player_names):
            continue
        if person_is_dead(left.get("stats")) or person_is_dead(right.get("stats")):
            continue
        left_place = _place(places, left_name)
        right_place = _place(places, right_name)
        if not left_place or not _places_match(left_place, right_place, index):
            continue
        if _in_scene(left_name, scene_names) or _in_scene(right_name, scene_names):
            continue
        key = tuple(sorted((_fold(left_name), _fold(right_name))))
        slot = slots.get(key)
        if slot is None:
            slot = {
                "people": [left_name, right_name],
                "place": _site_display(left_place, index),
                "blocks": set(),
                "atoms": [],
                "strength": 0.0,
                "left": left,
                "right": right,
            }
            slots[key] = slot
        held_ids = {atom["id"] for atom in slot["atoms"]}
        named = _row_atoms(row, left_name, right_name)
        for atom in named:
            if atom["id"] in held_ids:
                continue
            held_ids.add(atom["id"])
            slot["atoms"].append(atom)
        slot["blocks"].update(atom["block"] for atom in named)
        slot["strength"] = max(slot["strength"], _strength(row))
        edge = _edge_from_row(row, named)
        if edge is not None:
            slot.setdefault("edges", []).append(edge)

    by_place: Dict[str, List[Dict[str, Any]]] = {}
    for person in indexed.values():
        name = str(person.get("name") or "").strip()
        if not name or _is_player(name, player_names) or _in_scene(name, scene_names):
            continue
        if person_is_dead(person.get("stats")):
            continue
        spot = _place(places, name)
        if not spot:
            continue
        by_place.setdefault(_site_group_key(spot, index), []).append(person)
    for group in by_place.values():
        ordered = []
        seen_names: set[str] = set()
        for person in group:
            name = str(person.get("name") or "").strip()
            if _fold(name) in seen_names:
                continue
            seen_names.add(_fold(name))
            ordered.append(person)
        for left_i, left in enumerate(ordered):
            for right in ordered[left_i + 1:]:
                left_name = str(left.get("name") or "").strip()
                right_name = str(right.get("name") or "").strip()
                key = tuple(sorted((_fold(left_name), _fold(right_name))))
                if key in slots:
                    continue
                extras = stat_blocks(left.get("stats")) + stat_blocks(right.get("stats"))
                conds = _pair_conditions(left, right)
                if not extras and not conds:
                    continue
                slots[key] = {
                    "people": [left_name, right_name],
                    "place": _site_display(_place(places, left_name), index),
                    "blocks": set(),
                    "atoms": [],
                    "strength": 0.2 + (0.05 * (len(extras) + len(conds))),
                    "left": left,
                    "right": right,
                }

    seeds: List[Dict[str, Any]] = []
    player_here = _fold(player_place)
    for slot in slots.values():
        left = slot.pop("left")
        right = slot.pop("right")
        atoms = list(slot.get("atoms") or [])
        atoms.extend(_status_atoms(_pair_conditions(left, right)))
        atoms.extend(_stat_atoms(left, right))
        if not atoms:
            continue
        if player_here and _places_match(player_place, str(slot["place"] or ""), index):
            continue
        projected = _project_seed({
            "people": slot["people"],
            "place": slot["place"],
            "strength": slot["strength"],
            "edges": list(slot.get("edges") or []),
        }, atoms)
        witnesses = list(slot["people"])
        for person in people or []:
            if len(witnesses) >= _MAX_WITNESSES:
                break
            name = str((person or {}).get("name") or "").strip()
            if not name or _is_player(name, player_names):
                continue
            if any(_fold(name) == _fold(existing) for existing in witnesses):
                continue
            if person_is_dead(person.get("stats")):
                continue
            if _places_match(_place(places, name), str(slot["place"] or ""), index):
                witnesses.append(name)
        seeds.append({
            **projected,
            "witnesses": witnesses,
            "signature": event_signature(slot["people"], slot["place"]),
        })
    seeds.sort(key=lambda seed: (
        -float(seed["strength"]),
        0 if "relation_hostile" in seed["blocks"] else 1,
        0 if "relation_close" in seed["blocks"] else 1,
        seed["people"][0].casefold(),
        seed["people"][1].casefold(),
    ))
    return seeds


def _result_line(people: Sequence[str], place: str, key: str) -> str:
    pair = [str(name).strip() for name in people if str(name).strip()]
    if len(pair) < 2:
        return ""
    where = str(place or "").strip()
    left, right = pair[0], pair[1]
    if key == "fought":
        return f"{left} and {right} fought at {where}."
    if key == "argued":
        return f"{left} and {right} argued at {where}."
    if key == "competed":
        return f"{left} and {right} competed at {where}."
    if key == "crossed":
        return f"{left} and {right} crossed paths at {where}."
    if key == "together":
        return f"{left} and {right} were together at {where}."
    if key == "met":
        return f"{left} and {right} met at {where}."
    return f"{left} and {right} were at {where}."


def _status_atoms(conditions: Sequence[Dict[str, str]]) -> List[Dict[str, Any]]:
    atoms: List[Dict[str, Any]] = []
    for cond in conditions or []:
        who = str(cond.get("who") or "").strip()
        label = str(cond.get("label") or "").strip()
        if not who or not label:
            continue
        kind = str(cond.get("kind") or "other")
        verb = "was" if kind in {"down", "harm"} and " " not in label else "had"
        if kind == "down":
            priority, people = 200, f"{who} was still down."
        elif kind == "harm":
            priority, people = 210, f"{who} was no better."
        else:
            priority, people = 240, f"{who} still had {label}."
        atoms.append(_atom(
            "has_condition",
            "condition",
            priority,
            f"{who} {verb} {label}.",
            "were",
            people,
            condition=dict(cond),
        ))
    return atoms


def _stat_atoms(left: Dict[str, Any], right: Dict[str, Any]) -> List[Dict[str, Any]]:
    atoms: List[Dict[str, Any]] = []
    for person in (left, right):
        name = str((person or {}).get("name") or "").strip()
        if not name:
            continue
        for block in stat_blocks(person.get("stats")):
            if block == "stat_injured":
                atoms.append(_atom(
                    "stat_injured", "stat", 220,
                    f"{name} was already hurt.", "were", f"{name} was no better.",
                ))
            elif block == "stat_exhausted":
                atoms.append(_atom(
                    "stat_exhausted", "stat", 230,
                    f"{name} was worn out.", "were", f"{name} was no better.",
                ))
    return atoms


def _blocks_for(atoms: Sequence[Dict[str, Any]]) -> List[str]:
    found = {"same_place"}
    for atom in atoms:
        block = str(atom.get("block") or "")
        if block:
            found.add(block)
        if atom.get("category") == "hostile":
            found.add("relation_hostile")
        elif atom.get("category") == "close":
            found.add("relation_close")
    return sorted(found)


def _project_seed(seed: Dict[str, Any], atoms: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    ordered = sorted(atoms, key=lambda atom: (int(atom["priority"]), str(atom["reason"])))
    lead = ordered[0]
    result_key = str(lead["result"])
    guides, tone = _guides_from_edges(list(seed.get("edges") or []))
    softened = tone in {"cooled", "warm", "faded"} and result_key in {"fought", "argued", "competed"}
    if softened:
        result_key = "met"
    result = _result_line(list(seed.get("people") or []), str(seed.get("place") or ""), result_key)
    reasons = [str(atom["reason"]) for atom in ordered]
    conditions = [atom["condition"] for atom in ordered if isinstance(atom.get("condition"), dict)]
    stat_facts = [
        str(atom["reason"]) for atom in ordered
        if atom.get("block") in {"stat_injured", "stat_exhausted"}
    ]
    return {
        **seed,
        "atoms": ordered,
        "blocks": _blocks_for(ordered),
        "result": result,
        "reasons": reasons,
        "facts": [result, *reasons],
        "stat_facts": stat_facts,
        "conditions": conditions,
        "guides": guides,
        "tone": tone,
        "softened": softened,
    }


def select_firing_atoms(seed: Dict[str, Any], rng: Any) -> Dict[str, Any]:
    """Keep the lead condition. Each further one must clear a higher roll."""
    atoms = [atom for atom in (seed.get("atoms") or []) if isinstance(atom, dict)]
    if len(atoms) <= 1 or rng is None:
        return seed
    kept = [atoms[0]]
    last = len(_FIRE_PASS) - 1
    for index, atom in enumerate(atoms[1:], start=1):
        threshold = _FIRE_PASS[index if index < len(_FIRE_PASS) else last]
        try:
            roll = float(rng.random())
        except (AttributeError, TypeError, ValueError):
            roll = 1.0
        if roll >= threshold:
            kept.append(atom)
    if len(kept) == len(atoms):
        return seed
    return _project_seed(seed, kept)


def beat_lines(
    people: Sequence[str],
    place: str,
    blocks: Iterable[str],
    stat_facts: Sequence[str],
    conditions: Sequence[Dict[str, str]] = (),
) -> tuple:
    """Result, then the reasons. No scene dressing."""
    pair = [str(name).strip() for name in people if str(name).strip()]
    if len(pair) < 2:
        return "", []
    held = set(blocks or [])
    where = str(place or "").strip()
    if "relation_hate" in held:
        result = f"{pair[0]} and {pair[1]} argued at {where}."
    elif "relation_hostile" in held:
        result = f"{pair[0]} and {pair[1]} fought at {where}."
    elif "relation_close" in held:
        result = f"{pair[0]} and {pair[1]} met at {where}."
    else:
        result = f"{pair[0]} and {pair[1]} were at {where}."
    reasons: List[str] = []
    if "relation_hostile" in held:
        reasons.append("They hate each other.")
    if "relation_close" in held:
        reasons.append("They are close.")
    for cond in conditions or []:
        who = str(cond.get("who") or "").strip()
        label = str(cond.get("label") or "").strip()
        if who and label:
            verb = "was" if cond.get("kind") in {"down", "harm"} and " " not in label else "had"
            reasons.append(f"{who} {verb} {label}.")
    for fact in stat_facts or []:
        text = str(fact).strip()
        if text:
            reasons.append(text)
    return result, reasons


def people_consequence(seed: Dict[str, Any]) -> str:
    """What happened to the two people. This is appended even if the model talks about the place."""
    people = [str(name).strip() for name in (seed.get("people") or []) if str(name).strip()]
    if len(people) < 2:
        return ""
    if seed.get("softened"):
        return "The heat had gone out of it."
    atoms = [atom for atom in (seed.get("atoms") or []) if isinstance(atom, dict) and atom.get("people")]
    if atoms:
        return str(atoms[0]["people"])
    blocks = set(seed.get("blocks") or [])
    if "relation_hostile" in blocks:
        return f"{people[1]} came off worse."
    if "relation_close" in blocks:
        return f"{people[0]} and {people[1]} parted on the same terms."
    conds = [item for item in (seed.get("conditions") or []) if isinstance(item, dict)]
    down = [item for item in conds if item.get("kind") == "down"]
    harm = [item for item in conds if item.get("kind") == "harm"]
    other = [item for item in conds if item.get("kind") == "other"]
    if down:
        return f"{down[0].get('who')} was still down."
    if harm:
        return f"{harm[0].get('who')} was no better."
    if other:
        return f"{other[0].get('who')} still had {other[0].get('label')}."
    for fact in list(seed.get("stat_facts") or []) + list(seed.get("reasons") or []):
        text = str(fact).strip()
        if " was " in text:
            return f"{text.split(' was ', 1)[0]} was no better."
    return f"{people[0]} was no better."


def consequence_fallback(blocks: Iterable[str]) -> str:
    if "relation_hostile" in set(blocks or []):
        return "One of them came off worse."
    if "relation_close" in set(blocks or []):
        return "They parted on the same terms."
    return "One of them was no better."


def compose_beat(seed: Dict[str, Any], place_line: str = "", people_line: str = "") -> str:
    """Reason, then result, then a place change, then what happened to them."""
    reason = " ".join(
        str(line).strip() for line in (seed.get("reasons") or []) if str(line).strip()
    )
    result = str(seed.get("result") or "").strip()
    parts = [reason, result, " ".join(str(place_line or "").split()), " ".join(str(people_line or "").split())]
    return " ".join(part for part in parts if part)


def fallback_sentence(seed: Dict[str, Any]) -> str:
    result = str(seed.get("result") or "").strip()
    reasons = list(seed.get("reasons") or [])
    if not result:
        result, reasons = beat_lines(
            list(seed.get("people") or []),
            str(seed.get("place") or ""),
            set(seed.get("blocks") or []),
            list(seed.get("stat_facts") or []),
        )
        seed = {**seed, "result": result, "reasons": reasons, "stat_facts": list(seed.get("stat_facts") or [])}
    return compose_beat(seed, "", people_consequence(seed))


def sentences_of(text: str) -> List[str]:
    import re
    cleaned = " ".join(str(text or "").split())
    if not cleaned:
        return []
    return [part.strip() for part in re.split(r"(?<=[.!?])\s+", cleaned) if part.strip()]


def _names_participant(text: str, people: Sequence[str]) -> bool:
    return any(_spans(text, name) for name in people if str(name).strip())


def split_consequences(
    text: str,
    seed: Dict[str, Any],
    roster_names: Sequence[str],
) -> tuple:
    """A place sentence may stand. Their consequence is added after it."""
    people = [str(name).strip() for name in (seed.get("people") or []) if str(name).strip()]
    place_line = ""
    people_line = ""
    for sentence in sentences_of(text):
        if not accept_consequence(sentence, seed, roster_names):
            continue
        if _names_participant(sentence, people) and not people_line:
            people_line = sentence if sentence.endswith((".", "!", "?")) else f"{sentence}."
        elif not place_line:
            place_line = sentence if sentence.endswith((".", "!", "?")) else f"{sentence}."
    if not people_line:
        people_line = people_consequence(seed)
    return place_line, people_line


def first_sentence(text: str) -> str:
    import re
    cleaned = " ".join(str(text or "").split())
    match = re.match(r"^(.+?[.!?])(?:\s|$)", cleaned)
    return match.group(1) if match else cleaned


def accept_consequence(
    text: str,
    seed: Dict[str, Any],
    roster_names: Sequence[str],
) -> bool:
    """A consequence names a change. It does not repeat the reason or add a person."""
    cleaned = first_sentence(text)
    if len(cleaned) < 8 or len(cleaned) > 180:
        return False
    if "<" in cleaned or ">" in cleaned or "[" in cleaned:
        return False
    known = " ".join(
        [str(seed.get("result") or "")] + [str(line) for line in (seed.get("reasons") or [])]
    ).casefold()
    if cleaned.casefold().rstrip(".!?") in known:
        return False
    people = [str(name).strip() for name in (seed.get("people") or []) if str(name).strip()]
    allowed_spans: List[tuple] = []
    for name in people:
        allowed_spans.extend(_spans(cleaned, name))
    for name in roster_names or []:
        label = str(name or "").strip()
        if len(label) < 3:
            continue
        if any(_fold(label) == _fold(ok) for ok in people):
            continue
        for start, end in _spans(cleaned, label):
            if not any(a <= start and b >= end for a, b in allowed_spans):
                return False
    return True


def _spans(text: str, name: str) -> List[tuple]:
    import re
    pattern = re.compile(rf"(?<!\w){re.escape(name)}(?!\w)", re.IGNORECASE)
    return [(match.start(), match.end()) for match in pattern.finditer(text or "")]


def _fact_keys(seed: Dict[str, Any]) -> set:
    keys = set()
    for line in list(seed.get("reasons") or []) + [seed.get("result") or ""]:
        text = " ".join(str(line or "").split()).casefold().rstrip(".!? ")
        if text:
            keys.add(text)
    return keys


def accept_model_beat(
    text: str,
    seed: Dict[str, Any],
    roster_names: Sequence[str],
) -> str:
    """Keep the model's event when it stays inside the facts. A fact list is not an event."""
    cleaned = " ".join(str(text or "").split())
    if not accept_event_prose(cleaned, seed, roster_names):
        return ""
    facts = _fact_keys(seed)
    fresh = []
    for sentence in sentences_of(cleaned):
        if sentence.casefold().rstrip(".!? ") in facts:
            continue
        fresh.append(sentence if sentence.endswith((".", "!", "?")) else f"{sentence}.")
    if not fresh:
        return ""
    joined = " ".join(fresh)
    if accept_event_prose(joined, seed, roster_names):
        return joined
    return cleaned if cleaned.endswith((".", "!", "?")) else f"{cleaned}."


def accept_event_prose(
    text: str,
    seed: Dict[str, Any],
    roster_names: Sequence[str],
) -> bool:
    """The sentence may name the two participants and the place."""
    cleaned = " ".join(str(text or "").split())
    if len(cleaned) < 12 or len(cleaned) > 480:
        return False
    if "<" in cleaned or ">" in cleaned or "[" in cleaned:
        return False
    people = [str(name).strip() for name in (seed.get("people") or []) if str(name).strip()]
    if len(people) < 2:
        return False
    for name in people:
        if not _spans(cleaned, name):
            return False
    place = str(seed.get("place") or "").strip()
    if len(place) >= 3 and not _spans(cleaned, place):
        return False
    allowed = people
    allowed_spans: List[tuple] = []
    for name in allowed:
        allowed_spans.extend(_spans(cleaned, name))
    for name in roster_names or []:
        label = str(name or "").strip()
        if len(label) < 3:
            continue
        if any(_fold(label) == _fold(ok) for ok in allowed):
            continue
        for start, end in _spans(cleaned, label):
            covered = any(a <= start and b >= end for a, b in allowed_spans)
            if not covered:
                return False
    return True
