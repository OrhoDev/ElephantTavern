"""
Future-sight: map NPC intent plan tokens to NCE entry IDs before narration.

Intent runs before build_prompt; structured tokens from the intent JSON can
activate lore entries the player never typed (e.g. NPC casts Ash Veil).
"""

from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

if False:  # pragma: no cover - typing only
    from engine.nce.engine import NceEngine


def extract_intent_retrieval_tokens(parsed: Any) -> List[str]:
    """Pull searchable tokens from structured intent JSON."""
    if not isinstance(parsed, dict):
        return []
    parts: List[str] = []
    env = parsed.get("environment_event")
    if env and str(env).strip() not in ("", "..."):
        parts.append(str(env).strip())
    rows = parsed.get("actions")
    if isinstance(rows, list):
        decisions = rows
    else:
        decisions = [
            dec for name, dec in parsed.items()
            if name != "environment_event" and isinstance(dec, dict)
        ]
    for dec in decisions:
        if not isinstance(dec, dict):
            continue
        for field in ("action", "beat", "target"):
            val = str(dec.get(field) or "").strip()
            if val:
                parts.append(val)
    return _tokenize_intent_blob(" ".join(parts))


def _tokenize_intent_blob(text: str) -> List[str]:
    out: Set[str] = set()
    blob = str(text or "").strip()
    if not blob:
        return []
    out.add(blob)
    for m in re.findall(r'"([^"]{2,120})"', blob):
        out.add(m.strip())
    for m in re.findall(r"'([^']{2,120})'", blob):
        out.add(m.strip())
    for m in re.findall(r"\b[A-Z][a-z]+(?:[-'\s][A-Za-z][a-z]+)*\b", blob):
        if len(m) >= 3:
            out.add(m)
    for m in re.findall(r"\b[a-z0-9]+(?:[-_][a-z0-9]+)+\b", blob.lower()):
        if len(m) >= 4:
            out.add(m)
    return sorted(t for t in out if t and len(t) >= 2)


def _token_matches_entry(token: str, entry) -> bool:
    t = str(token or "").strip().lower()
    if len(t) < 2:
        return False
    title = str(getattr(entry, "title", "") or "").strip().lower()
    if title and (t in title or title in t):
        return True
    eid = str(getattr(entry, "id", "") or "").strip().lower()
    if eid and (t in eid or eid in t):
        return True
    for key in getattr(entry, "keys", None) or []:
        k = str(key or "").strip().lower()
        if len(k) < 2:
            continue
        if k in t or t in k:
            return True
    return False


def resolve_forced_nce_entry_ids(
    engine: "NceEngine",
    tokens: Iterable[str],
    *,
    techniques: Optional[dict] = None,
) -> Tuple[List[str], Dict[str, Any]]:
    """
    Map intent tokens to enabled NCE entry IDs (keys, titles, technique names).
    """
    token_list = [str(t).strip() for t in (tokens or []) if str(t or "").strip()]
    if not token_list or engine is None:
        return [], {"tokens": token_list, "matched": []}

    matched: List[Dict[str, Any]] = []
    seen: Set[str] = set()
    tech_names = {}
    for k, val in (techniques or {}).items():
        key = str(k).strip()
        if key:
            tech_names[key.lower()] = key
        if isinstance(val, dict):
            nm = str(val.get("name") or "").strip()
            if nm:
                tech_names[nm.lower()] = key or nm

    for token in token_list:
        tl = token.lower()
        if tl in tech_names:
            token = tech_names[tl]

    for entry in getattr(engine, "entries", None) or []:
        if not getattr(entry, "enabled", True):
            continue
        eid = str(getattr(entry, "id", "") or "")
        if not eid or eid in seen:
            continue
        hit_token = ""
        for token in token_list:
            if _token_matches_entry(token, entry):
                hit_token = token
                break
        if hit_token:
            seen.add(eid)
            matched.append(
                {
                    "entry_id": eid,
                    "title": getattr(entry, "title", "") or eid,
                    "token": hit_token,
                }
            )

    return sorted(seen), {
        "tokens": token_list,
        "matched": matched,
        "forced_count": len(seen),
    }
