"""Relationship backstory resolution for co-presence prompts and Lane R."""

from __future__ import annotations

from typing import Any, Dict, List, Optional


def names_match_fuzzy(a: str, b: str) -> bool:
    x = str(a or "").strip().lower()
    y = str(b or "").strip().lower()
    if not x or not y:
        return False
    if x == y:
        return True
    return x in y or y in x


def condense_backstory(text: str, max_len: int = 220) -> str:
    t = " ".join(str(text or "").split())
    if not t:
        return ""
    if len(t) <= max_len:
        return t
    head = t[:max_len].rstrip()
    sentence_end = -1
    for i, ch in enumerate(head):
        if ch in ".!?" and (i + 1 == len(head) or head[i + 1] in " \"'”’)"):
            sentence_end = i
    if sentence_end >= max(0, int(max_len * 0.5) - 1):
        return head[: sentence_end + 1].rstrip()
    if " " in head:
        head = head.rsplit(" ", 1)[0].rstrip()
    return head.rstrip(".,;:-") + "…"


def backstory_from_triples(character: dict, target_name: str) -> str:
    triples = character.get("relationship_triples")
    if not isinstance(triples, list):
        return ""
    for triple in triples:
        if not isinstance(triple, dict):
            continue
        obj = str(triple.get("object") or "").strip()
        if not obj or not names_match_fuzzy(obj, target_name):
            continue
        ctx = str(triple.get("context") or triple.get("memo") or "").strip()
        if ctx:
            return ctx
    return ""


def backstory_from_db(subject_name: str, target_name: str, *, world_id: str) -> str:
    try:
        from engine.memory_store import get_relationship_memo_text

        return str(get_relationship_memo_text(subject_name, target_name, world_id=world_id) or "").strip()
    except Exception:
        return ""


def resolve_relationship_backstory(
    subject: dict, target_name: str, *, use_db: bool = True, world_id: Optional[str] = None
) -> str:
    ctx = backstory_from_triples(subject, target_name)
    if ctx:
        return ctx
    if not use_db or not world_id:
        return ""
    subject_name = str(subject.get("name") or "").strip()
    if not subject_name:
        return ""
    return backstory_from_db(subject_name, target_name, world_id=world_id)


def format_edge_with_backstory(
    target: str,
    rel_label: str,
    backstory: str,
    *,
    max_backstory: int = 220,
) -> str:
    edge = f"{target} ({rel_label})"
    excerpt = condense_backstory(backstory, max_backstory)
    if not excerpt:
        return edge
    return f"{edge} — {excerpt}"


def relationship_bridge_suffix(
    target_name: str,
    scene_chars: List[dict],
    *,
    max_backstory: int = 160,
    world_id: Optional[str] = None,
    live_rows: Optional[List[dict]] = None,
) -> str:
    """
    Lane R: when an off-scene character is mentioned, append in-scene stance or backstory.
    A live session row for the pair is the stance. The card label and note stay
    only while the save has no row.
    """
    from engine.relation_steps import pair_covered

    fallback_speaker = ""
    fallback_rel = ""
    for char in scene_chars:
        if not isinstance(char, dict):
            continue
        speaker = str(char.get("name") or "").strip() or "?"
        rels = (char.get("state") or {}).get("relationships") or {}
        if not isinstance(rels, dict):
            continue
        for rel_target, rel_label in rels.items():
            if not names_match_fuzzy(rel_target, target_name):
                continue
            if pair_covered(live_rows or [], speaker, target_name):
                directed = ""
                for row in live_rows or []:
                    if not isinstance(row, dict):
                        continue
                    if not names_match_fuzzy(str(row.get("subject") or ""), speaker):
                        continue
                    if not names_match_fuzzy(str(row.get("object") or ""), target_name):
                        continue
                    directed = str(row.get("predicate") or "").strip()
                    if directed:
                        break
                if directed:
                    return f" ({speaker}'s view: {directed})"
                continue
            backstory = resolve_relationship_backstory(char, target_name, world_id=world_id)
            if backstory:
                excerpt = condense_backstory(backstory, max_backstory)
                return f" ({speaker} carries: {excerpt})"
            if not fallback_rel:
                fallback_speaker = speaker
                fallback_rel = str(rel_label or "").strip()
    if fallback_rel:
        return f" ({fallback_speaker}'s view: {fallback_rel})"
    return ""
