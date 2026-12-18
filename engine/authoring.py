"""
Deterministic form → JSON for worlds/characters. No LLM: predictable, debuggable.

Placeholders in stored text (dialogue templates, etc.):
  {user} {character} {world} - expanded at prompt-build time (see context._char_to_narrator_block).
"""
from __future__ import annotations

import json
import re
import shutil
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from engine.atomic_io import write_json_atomic
from engine.paths import data_root

ROOT_DIR = data_root()
WORLDS_DIR = ROOT_DIR / "worlds"

# Single source of truth for world ids. Lowercase only, no separators that mean anything
# to a filesystem: a world id is concatenated onto WORLDS_DIR to form a path, and is also
# stored as `entities.world_id`. The API layer wraps this in an HTTP 400.
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,127}$")


def is_valid_world_slug(slug: str) -> bool:
    """True when ``slug`` is safe to use as both a directory name and a DB world id."""
    return bool(slug and SLUG_RE.fullmatch(str(slug).strip()))


# Historical name; kept because callers test it as a predicate.
validate_world_slug = is_valid_world_slug


def contained_world_dir(world_id: str, worlds_root: Optional[Path] = None) -> Path:
    """Resolve ``worlds/<slug>`` and require the path to stay inside ``worlds_root``.

    Slug rules are ``is_valid_world_slug``: hyphens are valid; ``..``, absolute
    paths, and separators are not. Does not create the directory. Callers pass
    their own ``WORLDS_DIR`` binding so a monkeypatch of that name is honored.
    """
    root = WORLDS_DIR if worlds_root is None else worlds_root
    wid = str(world_id or "").strip().lower()
    if not is_valid_world_slug(wid):
        raise ValueError(f"invalid world id: {world_id!r}")
    path = (root / wid).resolve()
    root_resolved = root.resolve()
    if path != root_resolved and root_resolved not in path.parents:
        raise ValueError(f"world id escapes the worlds directory: {world_id!r}")
    return root / wid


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


def expand_dialogue_placeholders(
    text: str,
    *,
    user: str = "",
    character_name: str = "",
    world: str = "",
) -> str:
    """Expand {user}/{character} and SillyTavern-style {{user}}/{{char}} placeholders."""
    if not text:
        return ""
    t = text
    u = user or "the user"
    c = character_name or "the character"
    for pair in (
        ("{{user}}", u),
        ("{{char}}", c),
        ("{{Char}}", c),
        ("{{User}}", (u or "The user").title() if u != "the user" else "The user"),
        ("{{USER}}", u),
        ("{{CHAR}}", c),
    ):
        t = t.replace(pair[0], pair[1])
    return expand_authoring_placeholders(t, user=user, character_name=character_name, world=world)


def _example_item_to_line(item: Any) -> str:
    """One example row → ``Name: words`` or a bare line. Never a Python repr."""
    if item is None:
        return ""
    if isinstance(item, str):
        return item.strip()
    if isinstance(item, dict):
        speaker = str(item.get("speaker") or item.get("name") or "").strip()
        text = str(item.get("text") or item.get("line") or item.get("content") or "").strip()
        if speaker and text:
            return f"{speaker}: {text}"
        if text:
            return text
        return ""
    return str(item).strip()


def _coerce_dialogue_examples(raw: Any) -> str:
    """Normalize mes_example / dialogue_templates from string, list, or empty."""
    if raw is None:
        return ""
    if isinstance(raw, str):
        return raw.strip()
    if isinstance(raw, list):
        lines = [_example_item_to_line(x) for x in raw]
        return "\n".join(line for line in lines if line)
    if isinstance(raw, dict):
        row = _example_item_to_line(raw)
        if row and (raw.get("speaker") or raw.get("name")) and (raw.get("text") or raw.get("line")):
            return row
        # Some imports nest examples under a single key.
        for key in ("lines", "examples", "content", "text"):
            nested = raw.get(key)
            if nested is not None and not (
                key == "text" and (raw.get("speaker") or raw.get("name"))
            ):
                return _coerce_dialogue_examples(nested)
        return row
    return str(raw).strip()


_SCREENPLAY_LINE_RE = re.compile(r"^\s*(?P<who>[^:\n\[\]]{1,80}?)\s*:\s*(?P<body>.*)$")


def narration_cadence_line(line: str) -> str:
    """Turn ``Name: \"words\"`` into ``[Name] words`` so samples are not the reply shape."""
    raw = str(line or "").strip()
    if not raw:
        return ""
    match = _SCREENPLAY_LINE_RE.match(raw)
    if not match:
        return raw
    who = match.group("who").strip()
    body = match.group("body").strip()
    if len(body) >= 2 and body[0] in "\"“«" and body[-1] in "\"”»":
        body = body[1:-1].strip()
    if not who or not body:
        return raw
    return f"[{who}] {body}"


def narration_cadence_block(text: str) -> str:
    return "\n".join(
        narration_cadence_line(line) if line.strip() else ""
        for line in str(text or "").splitlines()
    )


def _voice_line_speaker(line: str) -> str:
    """Speaker token from ``[Name] …`` or ``Name: …`` cadence/screenplay lines."""
    stripped = str(line or "").strip()
    if not stripped:
        return ""
    if stripped.startswith("[") and "]" in stripped:
        return stripped[1 : stripped.index("]")].strip()
    match = _SCREENPLAY_LINE_RE.match(stripped)
    if match:
        return match.group("who").strip()
    return ""


def _speaker_is_player(who: str, user_key: str) -> bool:
    token = str(who or "").strip().lower()
    if not token or not user_key:
        return False
    return token == user_key or user_key in token or token in user_key


def voice_sample_without_player_lines(text: str, user: str) -> str:
    """Drop player lines and the scripted reply that follows them.

    Card examples are untrusted few-shot. Leaving the answer to
    ``{{user}}: Describe your traits?`` makes the narrator replay that
    interview instead of the live beat.
    """
    user_key = str(user or "").strip().lower()
    if not user_key:
        return str(text or "")
    kept: list[str] = []
    skip_reply = False
    for line in str(text or "").splitlines():
        stripped = line.strip()
        if not stripped:
            if not skip_reply:
                kept.append("")
            continue
        who = _voice_line_speaker(stripped)
        if _speaker_is_player(who, user_key):
            skip_reply = True
            continue
        if skip_reply:
            skip_reply = False
            continue
        kept.append(line)
    return "\n".join(kept).strip()


def _trim_voice_sample(text: str, max_chars: int) -> str:
    """Trim dialogue samples on a line, sentence, or word boundary — never mid-word."""
    raw = str(text or "").strip()
    if max_chars <= 0 or len(raw) <= max_chars:
        return raw
    # Prefer keeping whole example lines when they fill a reasonable share of the budget.
    kept_lines: List[str] = []
    used = 0
    for line in raw.splitlines():
        add_len = len(line) + (1 if kept_lines else 0)
        if used + add_len > max_chars:
            break
        kept_lines.append(line)
        used += add_len
    whole_lines = "\n".join(kept_lines).strip()
    if whole_lines and len(whole_lines) >= int(max_chars * 0.45):
        return whole_lines
    head = raw[:max_chars].rstrip()
    sentence_end = -1
    for i, ch in enumerate(head):
        if ch in ".!?" and (i + 1 == len(head) or head[i + 1] in " \n\"'”’)"):
            sentence_end = i + 1 if (i + 1 < len(head) and head[i + 1] in "\"'”’") else i
    if sentence_end >= max(0, int(max_chars * 0.45) - 1):
        return head[: sentence_end + 1].rstrip()
    if " " in head:
        head = head.rsplit(" ", 1)[0].rstrip()
    return head.rstrip(".,;:-") + "…"


def character_example_dialogue_for_prompt(
    character: Dict[str, Any],
    *,
    user: str = "",
    world: str = "",
    max_chars: Optional[int] = None,
    voice_anchor_only: bool = False,
    cadence: bool = False,
) -> str:
    """
    Build an example-dialogue block from mes_example / example_dialogue / dialogue_templates.
    Used in narrator and NPC-decision prompts so cast stay in voice.

    When `voice_anchor_only=True`, returns a compact single-line speaking-style
    hint (~100 chars) instead of the full example block. Used on turns where the
    character has spoken recently and the full block would waste context budget.
    """
    parts: List[str] = []
    for key in ("mes_example", "example_dialogue"):
        raw = _coerce_dialogue_examples(character.get(key))
        if raw:
            parts.append(raw)
            break
    tmpl = _coerce_dialogue_examples(character.get("dialogue_templates"))
    if tmpl and tmpl not in parts:
        parts.append(tmpl)
    if not parts:
        # Fallback: speech_style field as anchor when no example dialogue exists.
        if voice_anchor_only:
            ss = (character.get("speech_style") or "").strip()
            if ss:
                return _trim_voice_sample(ss, 100)
        return ""
    merged = "\n\n".join(parts)
    expanded = expand_dialogue_placeholders(
        merged,
        user=user,
        character_name=str(character.get("name") or ""),
        world=world,
    )
    if voice_anchor_only:
        # Extract first meaningful line (non-empty, not a tag/header)
        for line in expanded.splitlines():
            line = line.strip()
            if line and not line.startswith("<") and not line.startswith("[") and not line.startswith("#"):
                if cadence:
                    line = narration_cadence_line(line)
                return _trim_voice_sample(line, 100)
        return _trim_voice_sample(expanded, 100)
    if max_chars is not None and max_chars > 0 and len(expanded) > max_chars:
        expanded = _trim_voice_sample(expanded, max_chars)
    if cadence:
        return narration_cadence_block(expanded)
    return expanded


def character_voice_cues_for_intent(
    character: Dict[str, Any],
    *,
    user: str = "",
    world: str = "",
) -> str:
    """
    Non-quotable voice hints for the intent/planning stage.
    Full example lines belong in the narrator's <voice_reference> block only.
    """
    cues: List[str] = []
    speech = expand_dialogue_placeholders(
        str(character.get("speech_style") or "").strip(),
        user=user,
        character_name=str(character.get("name") or ""),
        world=world,
    )
    if speech:
        cues.append(f"Speech style: {speech[:120]}")
    return " ".join(cues).strip()


_NAME_IN_TEXT_RE_CACHE: Dict[str, re.Pattern[str]] = {}


def _name_mentioned_in_text(character_name: str, text: str) -> bool:
    """Whole-word match on full display name or first token (for addressed NPC detection)."""
    blob = str(text or "")
    if not blob.strip():
        return False
    full = str(character_name or "").strip()
    if not full:
        return False
    parts = full.split()
    tokens = [full]
    if parts and parts[0].lower() != full.lower():
        tokens.append(parts[0])
    for token in tokens:
        key = token.lower()
        pat = _NAME_IN_TEXT_RE_CACHE.get(key)
        if pat is None:
            pat = re.compile(rf"(?i)\b{re.escape(token)}\b")
            _NAME_IN_TEXT_RE_CACHE[key] = pat
        if pat.search(blob):
            return True
    return False


def npc_named_in_narrator_history(character_name: str, history: Optional[List[Any]]) -> bool:
    """True when a narrator history row mentions this character (player rows ignored)."""
    from engine.turn_history import ROLE_NARRATOR, history_entry_content, history_entry_role

    name = str(character_name or "").strip()
    if not name:
        return False
    for idx, row in enumerate(history or []):
        if history_entry_role(row, index=idx) != ROLE_NARRATOR:
            continue
        if _name_mentioned_in_text(name, history_entry_content(row, index=idx)):
            return True
    return False


_NON_SPEAKER_TAGS = frozenset({
    "narration",
    "scene_update",
    "present",
    "ledger",
    "world_update",
    "analysis",
    "player_action",
    "narrator_response",
    "user_action",
    "turn_frame",
    "output_contract",
    "social_take",
    "social_stage",
    "voice_reference",
    "player_dialogue",
    "player_narration",
    "player_prose",
    "player_thought",
    "continuation",
    "anchor_narration",
    "solo_scene",
    "now",
    "history",
    "canon",
    "start",
})

_TAGGED_PROSE_SPEAKER_RE = re.compile(
    r"<\s*([^<>/\n]{1,64}?)\s*>.*?(?:</\s*\1\s*>|&?</\s*>)",
    re.DOTALL,
)


def _recent_narrator_speakers(history: Optional[List[Any]], *, limit: int = 2) -> List[str]:
    """Most recent NPC display names that spoke in narrator history (newest first)."""
    from engine.turn_history import ROLE_NARRATOR, history_entry_content, history_entry_role

    found: List[str] = []
    seen: set[str] = set()

    def _push(name: str) -> bool:
        n = str(name or "").strip()
        key = n.lower()
        if not n or key == "narrator" or key in _NON_SPEAKER_TAGS or key in seen:
            return False
        seen.add(key)
        found.append(n)
        return len(found) >= limit

    rows = list(history or [])
    for idx in range(len(rows) - 1, -1, -1):
        if history_entry_role(rows[idx], index=idx) != ROLE_NARRATOR:
            continue
        content = history_entry_content(rows[idx], index=idx)
        for m in reversed(list(_TAGGED_PROSE_SPEAKER_RE.finditer(content))):
            if _push(m.group(1)):
                return found
        for m in reversed(list(re.finditer(r'"speaker"\s*:\s*"([^"]+)"', content))):
            if _push(m.group(1)):
                return found
        for m in reversed(list(re.finditer(r"\[\[D\d+:([^\]]+)\]\]", content))):
            if _push(m.group(1)):
                return found
        for m in reversed(
            list(
                re.finditer(
                    r"(?m)^([A-Z][\w'\-]+(?:\s+[A-Z][\w'\-]+){0,3})\s*:\s*[\"“]",
                    content,
                )
            )
        ):
            if _push(m.group(1)):
                return found
    return found


def npc_qualifies_for_voice_example(
    character_name: str,
    *,
    user_input: str = "",
    npc_decisions: str = "",
    history: Optional[List[Any]] = None,
    recent_speakers: Optional[List[str]] = None,
) -> bool:
    """
    Include card example dialogue when the NPC is addressed, in the intent plan,
    recently spoke, or has not yet appeared in narrator history.
    """
    name = str(character_name or "").strip()
    if not name:
        return False
    if _name_mentioned_in_text(name, user_input):
        return True
    if _name_mentioned_in_text(name, npc_decisions):
        return True
    for speaker in recent_speakers or []:
        if _names_match_fuzzy_local(name, speaker):
            return True
    if not npc_named_in_narrator_history(name, history):
        return True
    return False


def _names_match_fuzzy_local(a: str, b: str) -> bool:
    x = str(a or "").strip().lower()
    y = str(b or "").strip().lower()
    if not x or not y:
        return False
    if x == y:
        return True
    return x in y or y in x


def select_npcs_for_voice_examples(
    npc_characters: List[Dict[str, Any]],
    *,
    user_input: str = "",
    npc_decisions: str = "",
    history: Optional[List[Any]] = None,
    max_npcs: int = 3,
) -> List[Dict[str, Any]]:
    """Filter scene NPCs to those who should receive example lines this turn.

    Prefer addressed / planned speakers, then recent conversationalists, then
    first-appearance NPCs. Cap so the block stays small.
    """
    recent = _recent_narrator_speakers(history, limit=2)
    # Stable priority: addressed first, then recent speakers, then unheard.
    addressed: List[Dict[str, Any]] = []
    recent_hits: List[Dict[str, Any]] = []
    unheard: List[Dict[str, Any]] = []
    for npc in npc_characters or []:
        if not isinstance(npc, dict):
            continue
        name = str(npc.get("name") or "").strip()
        if not name:
            continue
        if _name_mentioned_in_text(name, user_input) or _name_mentioned_in_text(
            name, npc_decisions
        ):
            addressed.append(npc)
        elif any(_names_match_fuzzy_local(name, s) for s in recent):
            recent_hits.append(npc)
        elif not npc_named_in_narrator_history(name, history):
            unheard.append(npc)
    # Keep recent order matching recency (newest first).
    ordered_recent: List[Dict[str, Any]] = []
    for speaker in recent:
        for npc in recent_hits:
            if npc in ordered_recent:
                continue
            if _names_match_fuzzy_local(str(npc.get("name") or ""), speaker):
                ordered_recent.append(npc)
                break
    out: List[Dict[str, Any]] = []
    for bucket in (addressed, ordered_recent, unheard):
        for npc in bucket:
            if npc in out:
                continue
            out.append(npc)
            if len(out) >= max(1, int(max_npcs or 3)):
                return out
    return out


def build_npc_voice_reference_block(
    npc_characters: List[Dict[str, Any]],
    *,
    user: str = "",
    world: str = "",
    max_chars_per_npc: int = 480,
    cadence: bool = True,
) -> str:
    """
    Narrator-facing example dialogue only (speech_style lives on profile blocks).
    Style reference only — not a script.
    """
    if not npc_characters:
        return ""
    sections: List[str] = []
    for npc in npc_characters:
        if not isinstance(npc, dict):
            continue
        name = str(npc.get("name") or "").strip()
        if not name:
            continue
        ex = character_example_dialogue_for_prompt(
            npc,
            user=user,
            world=world,
            max_chars=max_chars_per_npc,
            cadence=cadence,
        )
        if not ex:
            continue
        ex = voice_sample_without_player_lines(ex, user)
        if not ex.strip():
            continue
        sections.append(f"## {name}\n{ex}")
    if not sections:
        return ""
    header = (
        "<voice_reference>\n"
        "Voice reference for rhythm and vocabulary; write fresh lines for this beat. "
        "Do not speak these sample lines.\n\n"
    )
    return header + "\n\n".join(sections) + "\n</voice_reference>\n\n"


_EXAMPLE_DASHES = str.maketrans({
    "\u2010": "-",
    "\u2011": "-",
    "\u2012": "-",
    "\u2013": "-",
    "\u2014": "-",
    "\u2212": "-",
})


def normalize_spoken_example(text: str) -> str:
    """Casefold a spoken line so card samples and live dialogue can be compared."""
    body = str(text or "").translate(_EXAMPLE_DASHES).strip()
    if len(body) >= 2 and body[0] in "\"“«'" and body[-1] in "\"”»'":
        body = body[1:-1].strip()
    return " ".join(body.casefold().split())


def spoken_example_bodies(
    character: Dict[str, Any],
    *,
    user: str = "",
    world: str = "",
    min_chars: int = 18,
) -> List[str]:
    """Spoken card-sample bodies long enough to treat a verbatim reuse as a copy."""
    if not isinstance(character, dict):
        return []
    raw = character_example_dialogue_for_prompt(
        character,
        user=user,
        world=world,
        cadence=True,
    )
    raw = voice_sample_without_player_lines(raw, user)
    bodies: List[str] = []
    seen = set()
    for line in str(raw or "").splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        body = stripped
        if stripped.startswith("[") and "]" in stripped:
            body = stripped[stripped.index("]") + 1 :].strip()
        else:
            match = _SCREENPLAY_LINE_RE.match(stripped)
            if match:
                body = match.group("body").strip()
        norm = normalize_spoken_example(body)
        if len(norm) < max(1, int(min_chars or 18)):
            continue
        if norm in seen:
            continue
        seen.add(norm)
        bodies.append(norm)
    return bodies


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
            "output": "<narration>\nThe moment passes without escalation.\n</narration>",
        },
        "tier1": {
            "input": '{character} commits to a decisive, high-cost action.',
            "output": "<narration>\nThe scene pivots on a single major beat.\n</narration>",
        },
        "tier2": {
            "input": '{character} presses an advantage in conflict.',
            "output": "<narration>\nContact and consequence land in the same beat.\n</narration>",
        },
        "tier3": {
            "input": '{character} holds position and observes.',
            "output": "<narration>\nTension holds; no major technique fires.\n</narration>",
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
    write_json_atomic(path, data)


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
    write_json_atomic(path, data)
    return len(new_techs)


def _discard_created_world_dir(world_dir: Path) -> None:
    """Delete one new world directory. Leave the worlds root and every sibling alone."""
    try:
        root = WORLDS_DIR.resolve()
        target = world_dir.resolve()
    except OSError:
        return
    if not world_dir.is_dir() or target == root or target.parent != root:
        return
    shutil.rmtree(world_dir)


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
    config_path = world_dir / "config.json"
    dir_existed = world_dir.is_dir()
    config_existed = config_path.is_file()
    created_dir = False
    try:
        world_dir.mkdir(parents=True, exist_ok=True)
        created_dir = not dir_existed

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
            "mechanics": True,
            "lore": True,
            "techniques": [],
            "items": [],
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
        if include_second_resource:
            config["ui_config"]["resources"].append(
                {"key": "energy", "display": resource_label, "color": "#8844ff", "max_key": "max_energy"}
            )

        write_json_atomic(config_path, config)

        wkey = (world_json_key or "setting").strip() or "setting"
        world_rules = {
            wkey: setting_blob.strip() or f"General setting for {display_name}.\n- Establish tone and constraints here."
        }
        write_json_atomic(world_dir / "world.json", world_rules)

        if not (world_dir / "characters.json").exists():
            write_json_atomic(world_dir / "characters.json", {}, ensure_ascii=True)

        if not (world_dir / "techniques.json").exists():
            write_json_atomic(world_dir / "techniques.json", {}, ensure_ascii=True)
    except Exception:
        # Roll back only a directory this call created, and only when config.json
        # was not already there. A later failure must not leave a partial tree
        # that the next create treats as an existing world, and must not delete
        # a world that was already on disk.
        if created_dir and not config_existed:
            try:
                _discard_created_world_dir(world_dir)
            except OSError:
                pass
        raise


def list_world_ids(include_dm_sandboxes: bool = False) -> List[str]:
    """
    Authored world ids. Per-chat DM sandboxes (`dm_*`) are excluded by default
    so they never appear in user-facing world catalogs.
    """
    if not WORLDS_DIR.is_dir():
        return []
    out = []
    for p in sorted(WORLDS_DIR.iterdir()):
        if not (p.is_dir() and (p / "config.json").exists()):
            continue
        if not include_dm_sandboxes and p.name.startswith("dm_"):
            continue
        out.append(p.name)
    return out


def _world_display_name(world_id: str, cfg: Optional[Dict[str, Any]] = None) -> str:
    wid = str(world_id or "").strip()
    data = cfg if isinstance(cfg, dict) else {}
    named = str(data.get("world_name") or "").strip()
    if named:
        return named
    return wid.replace("_", " ").replace("-", " ").title() or wid


def list_world_entries(include_dm_sandboxes: bool = False) -> List[Dict[str, Any]]:
    """
    Lightweight world catalog rows for Studio / API lists.
    Keeps slug ids stable while exposing display_name + cover for UI.
    """
    from engine.studio.media_manager import world_cover_api_url

    rows: List[Dict[str, Any]] = []
    for wid in list_world_ids(include_dm_sandboxes=include_dm_sandboxes):
        cfg: Dict[str, Any] = {}
        cfg_path = WORLDS_DIR / wid / "config.json"
        try:
            with open(cfg_path, "r", encoding="utf-8") as f:
                raw = json.load(f)
            if isinstance(raw, dict):
                cfg = raw
        except Exception:
            cfg = {}
        rows.append(
            {
                "id": wid,
                "display_name": _world_display_name(wid, cfg),
                "cover_image": world_cover_api_url(wid) or "",
            }
        )
    return rows
