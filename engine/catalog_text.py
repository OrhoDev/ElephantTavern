"""Catalog prose helpers: plain descriptions, FTS bodies, prompt lines.

Strips leftover ROOT/MECHANISM/OUTPUT/LIMITATION labels from descriptions,
compiles structured analyst fields into sentences, and formats catalog
entries so Lane M / Lane R index names, tags, and costs.
"""

from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Optional

_TECHNIQUE_LABEL_RE = re.compile(
    r"\b(?:ROOT\.|MECHANISM:|OUTPUT:|LIMITATION:)\s*",
    re.IGNORECASE,
)

_STRUCTURED_FIELDS = ("root_concept", "mechanism", "output", "limitation")


def strip_technique_markup(text: str) -> str:
    """Remove legacy ROOT/MECHANISM/OUTPUT/LIMITATION labels; keep the prose."""
    cleaned = _TECHNIQUE_LABEL_RE.sub("", str(text or ""))
    return " ".join(cleaned.split()).strip()


def _as_sentence(text: str) -> str:
    s = " ".join(str(text or "").split()).strip()
    if not s:
        return ""
    if s[-1] not in ".!?":
        s += "."
    return s


def _join_sentences(parts: Iterable[str]) -> str:
    return " ".join(p for p in (_as_sentence(part) for part in parts) if p)


def technique_has_structured_fields(row: Any) -> bool:
    if not isinstance(row, dict):
        return False
    return any(str(row.get(k) or "").strip() for k in _STRUCTURED_FIELDS)


def _structured_prose(row: Dict[str, Any]) -> str:
    parts: List[str] = []
    for key in _STRUCTURED_FIELDS:
        val = str(row.get(key) or "").strip()
        if val:
            parts.append(val)
    return _join_sentences(parts)


def compile_technique_description(row: Dict[str, Any] | None) -> str:
    """Canonical stored description: plain prose, no ROOT labels.

    Prefer an existing description (labels stripped). If empty, join optional
    analyst fields (what / how / effect / limits) as sentences. Cost stays on
    the ``cost`` field, not baked into description unless it is the only text.
    """
    data = row if isinstance(row, dict) else {}
    existing = strip_technique_markup(str(data.get("description") or ""))
    if existing:
        return existing
    compiled = _structured_prose(data)
    if compiled:
        return compiled
    cost = str(data.get("cost") or "").strip()
    if cost:
        return _as_sentence(cost)
    return ""


def ensure_root_description(name: str, description: str, *, cost: str = "") -> str:
    """Legacy name: return plain description. Does not wrap in ROOT labels."""
    return compile_technique_description(
        {"name": name, "description": description, "cost": cost}
    )


def description_needs_root(desc: str) -> bool:
    """True when there is no usable description yet (legacy name kept)."""
    return not strip_technique_markup(desc)


def technique_needs_enrichment(row: Dict[str, Any] | None) -> bool:
    """True only when provision would need a follow-up LLM (no prose at all)."""
    if not row:
        return True
    if compile_technique_description(row):
        return False
    return True


def normalize_technique_entry(key: str, val: Any) -> Dict[str, Any]:
    tid = str(key or "").strip()
    if isinstance(val, dict):
        entry = dict(val)
    elif isinstance(val, str):
        entry = {"description": val}
    else:
        entry = {"description": str(val or "")}
    entry.setdefault("id", tid)
    name = str(entry.get("name") or "").strip()
    entry["name"] = name or tid
    entry["description"] = compile_technique_description(entry)
    return entry


def _tag_text(tags: Any) -> str:
    if not isinstance(tags, list):
        return ""
    return " ".join(str(t).strip() for t in tags if str(t).strip())


def format_technique_index_text(entry: Dict[str, Any]) -> str:
    """FTS body: id, display name, tags, description, cost, requirements, mechanics."""
    tid = str(entry.get("id") or "").strip()
    name = str(entry.get("name") or tid).strip()
    desc = compile_technique_description(entry)
    parts = [tid, name, desc, _tag_text(entry.get("tags"))]
    cost = str(entry.get("cost") or "").strip()
    req = str(entry.get("requirements") or "").strip()
    if cost:
        parts.append(cost)
    if req:
        parts.append(req)
    mech = entry.get("mechanics")
    if isinstance(mech, dict):
        applies = str(mech.get("applies_status") or "").strip()
        prereq = str(mech.get("requires_technique") or mech.get("prerequisite") or "").strip()
        if applies:
            parts.append(applies)
        if prereq:
            parts.append(prereq)
        try:
            energy = int(mech.get("energy_cost") or 0)
        except (TypeError, ValueError):
            energy = 0
        try:
            cd = int(mech.get("cooldown") or 0)
        except (TypeError, ValueError):
            cd = 0
        if energy:
            parts.append(f"energy {energy}")
        if cd:
            parts.append(f"cooldown {cd}")
    return " ".join(p for p in parts if p).strip()


def format_technique_prompt_block(entry: Dict[str, Any]) -> str:
    """Narrator/Lane M injection line. Labels are not ROOT markup."""
    tid = str(entry.get("id") or "").strip()
    name = str(entry.get("name") or tid).strip() or "Technique"
    desc = compile_technique_description(entry)
    bits = [desc] if desc else []
    cost = str(entry.get("cost") or "").strip()
    req = str(entry.get("requirements") or "").strip()
    if cost and cost.lower() not in desc.lower():
        bits.append(f"Cost: {cost}.")
    if req and req.lower() not in desc.lower():
        bits.append(f"Requires: {req}.")
    body = " ".join(bits).strip()
    title = name if (not tid or name.lower() == tid.lower()) else f"{name}"
    if not body:
        return f"**{title}**"
    return f"**{title}**: {body}"


def technique_prompt_map(catalog: Optional[Dict[str, Any]]) -> Dict[str, str]:
    """id -> prompt string (back-compat for ``StateManager.techniques``)."""
    out: Dict[str, str] = {}
    for key, val in (catalog or {}).items():
        entry = normalize_technique_entry(str(key), val)
        tid = str(entry.get("id") or key).strip()
        if not tid:
            continue
        out[tid] = format_technique_prompt_block(entry)
    return out


def format_item_index_text(entry: Dict[str, Any]) -> str:
    tid = str(entry.get("id") or "").strip()
    name = str(entry.get("name") or tid).strip()
    parts = [
        tid,
        name,
        str(entry.get("description") or "").strip(),
        str(entry.get("prompt_blurb") or "").strip(),
        str(entry.get("effects") or "").strip(),
        str(entry.get("slot") or "").strip(),
        _tag_text(entry.get("tags")),
    ]
    return " ".join(p for p in parts if p).strip()


def format_item_prompt_block(entry: Dict[str, Any]) -> str:
    name = str(entry.get("name") or entry.get("id") or "Item").strip()
    blurb = str(entry.get("prompt_blurb") or "").strip()
    desc = str(entry.get("description") or "").strip()
    effects = str(entry.get("effects") or "").strip()
    body = blurb or desc or effects
    if not body:
        return f"**{name}**"
    return f"**{name}**: {body}"


def format_status_index_text(entry: Dict[str, Any]) -> str:
    tid = str(entry.get("id") or "").strip()
    name = str(entry.get("name") or tid).strip()
    parts = [
        tid,
        name,
        str(entry.get("description") or "").strip(),
        _tag_text(entry.get("tags")),
    ]
    mech = entry.get("mechanics")
    if isinstance(mech, dict) and mech.get("block_techniques"):
        parts.append("blocks techniques")
    return " ".join(p for p in parts if p).strip()


def format_status_prompt_block(entry: Dict[str, Any]) -> str:
    name = str(entry.get("name") or entry.get("id") or "Status").strip()
    desc = str(entry.get("description") or "").strip()
    if not desc:
        return f"**{name}**"
    return f"**{name}**: {desc}"


def format_status_blurb(entry: Dict[str, Any]) -> str:
    name = str(entry.get("name") or entry.get("id") or "").strip()
    desc = " ".join(str(entry.get("description") or "").split()).strip()
    if name and desc:
        return f"{name} - {desc}"[:220]
    return name or desc
