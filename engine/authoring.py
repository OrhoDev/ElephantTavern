"""
Deterministic form → JSON for worlds/characters. No LLM: predictable, debuggable.

Placeholders in stored text (dialogue templates, etc.):
  {user} {character} {world} — expanded at prompt-build time (see context._char_to_narrator_block).
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT_DIR = Path(__file__).parent.parent
WORLDS_DIR = ROOT_DIR / "worlds"

SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")


def validate_world_slug(slug: str) -> bool:
    return bool(slug and SLUG_RE.fullmatch(slug.strip()))


def slugify(name: str) -> str:
    s = (name or "").strip().lower()
    s = re.sub(r"[^a-z0-9]+", "_", s)
    s = s.strip("_") or "character"
    return s[:64]


def expand_authoring_placeholders(
    text: str,
    *,
    user: str = "",
    character_name: str = "",
    world: str = "",
) -> str:
    if not text:
        return ""
    t = text
    t = t.replace("{user}", user or "the user")
    t = t.replace("{character}", character_name or "the character")
    t = t.replace("{world}", world or "this setting")
    t = t.replace("{User}", (user or "The user").title())
    t = t.replace("{Character}", character_name or "The character")
    return t


def parse_lines(text: str) -> List[str]:
    return [ln.strip() for ln in (text or "").splitlines() if ln.strip()]


def parse_comma_or_lines(text: str) -> List[str]:
    if not (text or "").strip():
        return []
    if "\n" in text:
        return parse_lines(text)
    return [x.strip() for x in text.split(",") if x.strip()]


def parse_relationships_block(text: str) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for ln in parse_lines(text):
        if "|" in ln:
            left, right = ln.split("|", 1)
            out[left.strip()] = right.strip()
    return out


def parse_techniques_blob(text: str) -> Dict[str, str]:
    """
    Free text → techniques dict.
    Formats:
      - One block per entry: first line = name, following lines = description (blank line separates).
      - Or each line: Name | description
    """
    text = (text or "").strip()
    if not text:
        return {}
    out: Dict[str, str] = {}

    if "|" in text and "\n\n" not in text:
        for ln in parse_lines(text):
            if "|" in ln:
                name, desc = ln.split("|", 1)
                out[name.strip()] = desc.strip()
        if out:
            return out

    blocks = re.split(r"\n\s*\n+", text)
    for block in blocks:
        lines = [l.rstrip() for l in block.strip().splitlines() if l.strip()]
        if not lines:
            continue
        name = lines[0].strip()
        desc = "\n".join(lines[1:]).strip() if len(lines) > 1 else "No description provided."
        out[name] = desc
    return out


def default_examples_json() -> Dict[str, Dict[str, str]]:
    return {
        "downtime": {
            "input": '{character} says: "Just taking a breath here."',
            "output": "<analysis>\n- Tier: DOWNTIME\n- Verdict: VALID\n</analysis>\n<narration>\nThe moment passes without escalation.\n</narration>\n<world_update>None.</world_update>",
        },
        "tier1": {
            "input": '{character} commits to a decisive, high-cost action.',
            "output": "<analysis>\n- Tier: 1\n- Verdict: VALID\n</analysis>\n<narration>\nThe scene pivots on a single major beat.\n</narration>\n<world_update>None.</world_update>",
        },
        "tier2": {
            "input": '{character} presses an advantage in conflict.',
            "output": "<analysis>\n- Tier: 2\n- Verdict: VALID\n</analysis>\n<narration>\nContact and consequence land in the same beat.\n</narration>\n<world_update>None.</world_update>",
        },
        "tier3": {
            "input": '{character} holds position and observes.',
            "output": "<analysis>\n- Tier: 3\n- Verdict: VALID\n</analysis>\n<narration>\nTension holds; no major technique fires.\n</narration>\n<world_update>None.</world_update>",
        },
    }


def build_character_record(form: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:
    """
    Form dict → (json_key, character_object) matching worlds/*/characters.json entries.
    """
    name = (form.get("name") or "").strip()
    if not name:
        raise ValueError("Character name is required.")

    raw_key = (form.get("slug") or "").strip().lower()
    key = slugify(raw_key) if raw_key else slugify(name)

    base_t = parse_comma_or_lines(form.get("base_techniques") or "")
    unlocked = parse_comma_or_lines(form.get("unlocked_techniques") or "")
    goals = parse_comma_or_lines(form.get("goals") or "")
    enemies = parse_comma_or_lines(form.get("enemies") or "")
    rels = parse_relationships_block(form.get("relationships") or "")
    conditions = parse_comma_or_lines(form.get("conditions") or "")

    age_raw = form.get("age")
    age: Any = age_raw
    if isinstance(age_raw, str) and age_raw.strip().isdigit():
        age = int(age_raw.strip())
    elif age_raw is None or age_raw == "":
        age = 0

    char: Dict[str, Any] = {
        "name": name,
        "inventory": [],
        "appearance": (form.get("appearance") or "Not specified.").strip(),
        "personality": (form.get("personality") or "Not specified.").strip(),
        "psychology_and_rp": (form.get("psychology_and_rp") or form.get("personality") or "Not specified.").strip(),
        "speech_style": (form.get("speech_style") or "Natural speech.").strip(),
        "combat_behavior": (form.get("combat_behavior") or form.get("activity_style") or "Reacts to context.").strip(),
        "goals": goals or ["Survive the scene"],
        "enemies": enemies,
        "base_techniques": base_t,
        "state": {
            "form": (form.get("form") or "base").strip() or "base",
            "conditions": conditions,
            "unlocked_techniques": unlocked,
            "relationships": rels,
        },
    }

    if age not in (None, "", 0):
        char["age"] = age
    for opt_key in ("portrait", "gender", "height", "species", "eye_color", "fav_food"):
        val = form.get(opt_key)
        if val is not None and str(val).strip():
            char[opt_key] = str(val).strip()

    dt = (form.get("dialogue_templates") or "").strip()
    if dt:
        char["dialogue_templates"] = dt

    return key, char


def merge_character_into_file(world_slug: str, key: str, char: Dict[str, Any]) -> None:
    path = WORLDS_DIR / world_slug / "characters.json"
    if not path.parent.is_dir():
        raise FileNotFoundError(f"World folder missing: {world_slug}")
    data: Dict[str, Any] = {}
    if path.exists():
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    data[key] = char
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


def merge_techniques_into_file(world_slug: str, new_techs: Dict[str, str], replace: bool = False) -> int:
    path = WORLDS_DIR / world_slug / "techniques.json"
    if not path.parent.is_dir():
        raise FileNotFoundError(f"World folder missing: {world_slug}")
    data: Dict[str, str] = {}
    if path.exists() and not replace:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    if replace:
        data = {}
    data.update(new_techs)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    return len(new_techs)


def create_world_bundle(
    world_slug: str,
    display_name: str,
    *,
    system_directive: str,
    narrator_style: str,
    setting_blob: str,
    world_json_key: str = "setting",
    magic_system_label: str = "special ability",
    ultimate_label: str = "ultimate move",
    health_label: str = "HP",
    resource_label: str = "Energy",
    include_second_resource: bool = True,
) -> None:
    if not validate_world_slug(world_slug):
        raise ValueError("World id must be lowercase letters, numbers, dashes, underscores (1–64 chars).")

    world_dir = WORLDS_DIR / world_slug
    world_dir.mkdir(parents=True, exist_ok=True)

    tracks = world_dir / "tracks"
    tracks.mkdir(exist_ok=True)

    config: Dict[str, Any] = {
        "world_name": display_name,
        "system_directive": system_directive.strip() or f"You are a narrative simulation for {display_name}.",
        "narrator_style": narrator_style.strip()
        or "You are a clear, scene-focused narrator. Stay consistent with established facts.",
        "forbidden_words": [],
        "terminology": {
            "magic_system": magic_system_label,
            "ultimate_move": ultimate_label,
        },
        "system_math": {
            "health_stat": health_label,
            "energy_stat": resource_label,
            "base_max_health": 100,
            "base_max_energy": 100,
            "ability_tiers": [
                {"name": "Ultimate", "triggers": ["ultimate", "final", "max"], "cost": 40, "cooldown": 3},
                {"name": "Standard", "triggers": [""], "cost": 10, "cooldown": 0},
            ],
            "trait_overrides": {},
        },
        "ui_config": {
            "resources": [{"key": "hp", "display": health_label, "color": "#ff4444", "max_key": "max_hp"}],
            "show_cooldowns": True,
            "show_status_effects": True,
            "show_turn_counter": True,
        },
        "system_runtime": {
            "post_narration_checks": {
                "enabled": True,
                "weapon_proximity_chars": 160,
            },
        },
    }
    if include_second_resource:
        config["ui_config"]["resources"].append(
            {"key": "energy", "display": resource_label, "color": "#8844ff", "max_key": "max_energy"}
        )

    with open(world_dir / "config.json", "w", encoding="utf-8") as f:
        json.dump(config, f, indent=2, ensure_ascii=False)

    wkey = (world_json_key or "setting").strip() or "setting"
    world_rules = {wkey: setting_blob.strip() or f"General setting for {display_name}.\n- Establish tone and constraints here."}
    with open(world_dir / "world.json", "w", encoding="utf-8") as f:
        json.dump(world_rules, f, indent=2, ensure_ascii=False)

    if not (world_dir / "characters.json").exists():
        with open(world_dir / "characters.json", "w", encoding="utf-8") as f:
            json.dump({}, f, indent=2)

    if not (world_dir / "techniques.json").exists():
        with open(world_dir / "techniques.json", "w", encoding="utf-8") as f:
            json.dump({}, f, indent=2)

    with open(world_dir / "examples.json", "w", encoding="utf-8") as f:
        json.dump(default_examples_json(), f, indent=2, ensure_ascii=False)

    uni = world_dir / "universe.json"
    if not uni.exists():
        try:
            from engine.universe_manager import _default_universe
        except ImportError:
            from universe_manager import _default_universe

        with open(uni, "w", encoding="utf-8") as f:
            json.dump(_default_universe(), f, indent=2, default=str)


def list_world_ids() -> List[str]:
    if not WORLDS_DIR.is_dir():
        return []
    out = []
    for p in sorted(WORLDS_DIR.iterdir()):
        if p.is_dir() and (p / "config.json").exists():
            out.append(p.name)
    return out
