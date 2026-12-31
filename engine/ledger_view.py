"""Play-surface projection of the ledger. Not a second store."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional


def project_play_ledger(context: Optional[dict]) -> Dict[str, Any]:
    ctx = context if isinstance(context, dict) else {}
    systems = ctx.get("systems") if isinstance(ctx.get("systems"), dict) else {}
    frozen = bool(ctx.get("_ledger_frozen")) or (
        systems.get("analyst") is False and not systems.get("analyst_strict")
    )
    roster = [
        str(c.get("name") or "").strip()
        for c in (ctx.get("characters") or [])
        if isinstance(c, dict) and str(c.get("name") or "").strip()
    ]
    from engine.memory.schema import one_read_connection

    with one_read_connection():
        return {
            "frozen": frozen,
            "pending": bool(ctx.get("_ledger_pending")),
            "cards": _cards(ctx, roster),
            "relations": _relations(ctx),
            "knowledge": _knowledge(ctx),
            "secrets": _secrets(ctx),
            "commitments": _commitments(ctx),
        }


def _cards(ctx: dict, roster: List[str]) -> List[Dict[str, Any]]:
    from engine.story_objects import _session_id, _visible_material, load_cards

    sid = _session_id(ctx)
    out: List[Dict[str, Any]] = []
    for card in load_cards(ctx):
        material = ""
        turn = card.get("latest_turn") or 0
        if sid:
            material, mat_turn, _prev = _visible_material(int(card["id"]), sid, roster)
            if mat_turn is not None:
                turn = mat_turn
        witnesses = _turn_witnesses(sid, turn) if sid else None
        absent = []
        if isinstance(witnesses, list):
            present = {n.lower() for n in witnesses}
            absent = [name for name in roster if name.lower() not in present]
        out.append({
            "label": card.get("label") or "",
            "material": material,
            "aliases": list(card.get("aliases") or []),
            "holder": card.get("holder") or "",
            "turn": turn or None,
            "absent": absent,
        })
    return out


def _turn_witnesses(session_id: Optional[int], turn: Any) -> Optional[List[str]]:
    if not session_id or turn is None:
        return None
    try:
        turn_no = int(turn)
    except (TypeError, ValueError):
        return None
    from engine.memory.schema import _connect

    conn = _connect()
    try:
        row = conn.execute(
            """
            SELECT witnesses_json FROM events
            WHERE session_id = ? AND turn_number = ? AND type = 'turn'
            ORDER BY id DESC LIMIT 1
            """,
            (int(session_id), turn_no),
        ).fetchone()
    finally:
        conn.close()
    if row is None:
        return None
    import json

    try:
        parsed = json.loads(row["witnesses_json"] or "null")
    except (TypeError, ValueError):
        return None
    if parsed is None:
        return None
    if isinstance(parsed, list):
        return [str(n) for n in parsed if str(n).strip()]
    return None


def _relations(ctx: dict) -> List[Dict[str, Any]]:
    from engine.memory.attributes import get_active_relations

    try:
        rows = get_active_relations(ctx.get("memory_session_id"), ctx)
    except Exception:
        return []
    out = []
    for row in rows:
        pred = str(row.get("predicate") or "")
        if pred == "holds":
            continue
        out.append({
            "subject": row.get("subject") or "",
            "predicate": pred,
            "object": row.get("object") or "",
            "memo": row.get("memo") or "",
            "visibility": row.get("visibility") or "",
            "turn": row.get("source_turn"),
        })
    return out[:24]


def _repeats_a_secret(value: Any, secret_words: List[set]) -> bool:
    """Most of this value's words are inside one secret."""
    words = {w for w in re.findall(r"\w+", str(value or "").lower()) if len(w) > 3}
    return any(len(words & body) >= 3 and len(words & body) >= 0.6 * len(words) for body in secret_words)


def _who_missed(ctx: dict, rows: List[Dict[str, Any]], scene_names: List[str]) -> Dict[int, List[str]]:
    """``{turn: people on stage who were not there}`` for the turns these facts came from."""
    from engine.memory.schema import _connect
    from engine.story_objects import _session_id
    from engine.witness_utils import absent_from_event

    turns = sorted({int(row["turn"] or 0) for row in rows} - {0})
    if not turns or not scene_names:
        return {}
    conn = _connect()
    try:
        found = conn.execute(
            "SELECT turn_number, witnesses_json FROM events WHERE session_id = ? AND type = 'turn' "
            f"AND turn_number IN ({','.join('?' * len(turns))})",
            (int(_session_id(ctx) or 0), *turns),
        ).fetchall()
    except Exception:
        return {}
    finally:
        conn.close()
    return {int(row["turn_number"]): absent_from_event(row["witnesses_json"], scene_names) for row in found}


def known_facts_for_prompt(
    ctx: dict, names: List[str], limit: int = 24, *, scene_names: Optional[List[str]] = None
) -> List[str]:
    """``knowledge.*`` rows about these people, newest first, as plain lines.

    A fact that is an authored secret, or that repeats a live one, stays out: the
    secret's own line says who may know it. Passing conditions come last, so where
    somebody stood this morning does not push out where they were born. With
    ``scene_names``, a fact names whoever here was not there when it came up, and one
    that only the player knows stays out: beside a note that Ren has not heard it, the
    model still let Ren say it.
    """
    from engine.memory.campaign_facts import clip_fact_text
    from engine.secrets import authored_secrets, live_secrets

    hidden = {str(s["id"]).lower() for s in authored_secrets(ctx)}
    secret_words = [set(re.findall(r"\w+", str(s.get("body") or "").lower())) for s in live_secrets(ctx)]
    wanted = {str(n).strip().lower() for n in names if str(n).strip()}
    if not wanted:
        return []
    rows = [
        row
        for row in _knowledge(ctx, limit=200)
        if str(row["entity"]).lower() in wanted
        and str(row["topic"]).lower() not in hidden
        and not _repeats_a_secret(row["value"], secret_words)
    ]
    rows.sort(key=lambda row: str(row["topic"]).lower() == "condition")
    missed = _who_missed(ctx, rows, list(scene_names or []))
    rows = [row for row in rows if not _only_the_player_knows(ctx, row, missed, list(scene_names or []))][:limit]
    lines = []
    for row in rows:
        absent = [n for n in missed.get(int(row["turn"] or 0), []) if n.lower() != str(row["entity"]).lower()]
        note = f" ({', '.join(absent)} not present and has not heard this)" if absent else ""
        lines.append(clip_fact_text(f"{row['entity']}, {str(row['topic']).replace('_', ' ')}: {row['value']}") + note)
    return lines


def _only_the_player_knows(
    ctx: dict, row: Dict[str, Any], missed: Dict[int, List[str]], scene_names: List[str]
) -> bool:
    """Nobody else on stage was there. A condition can be seen, and an absent person was asked about."""
    from engine.context.roster_labels import user_character_label_for_prompt

    here = {n.strip().lower() for n in scene_names if n.strip()}
    subject = str(row["entity"]).lower()
    others = here - {str(user_character_label_for_prompt(ctx) or "").strip().lower()}
    if not others or subject not in here or subject in others or str(row["topic"]).lower() == "condition":
        return False
    return others <= {n.lower() for n in missed.get(int(row["turn"] or 0), [])}


def _knowledge(ctx: dict, limit: int = 24) -> List[Dict[str, Any]]:
    from engine.story_objects import _session_id

    sid = _session_id(ctx)
    if not sid:
        return []
    from engine.memory.schema import _connect

    conn = _connect()
    try:
        rows = conn.execute(
            """
            SELECT e.name, a.key, a.value, a.turn_number
            FROM attributes a
            JOIN entities e ON e.id = a.entity_id
            WHERE a.session_id = ? AND a.superseded_by IS NULL
              AND a.key LIKE 'knowledge.%'
            ORDER BY a.id DESC
            LIMIT ?
            """,
            (int(sid), int(limit)),
        ).fetchall()
    except Exception:
        return []
    finally:
        conn.close()
    return [
        {
            "entity": row["name"],
            "topic": str(row["key"]).split(".", 1)[-1],
            "value": row["value"],
            "turn": row["turn_number"],
        }
        for row in rows
    ]


def _commitments(ctx: dict) -> List[Dict[str, Any]]:
    from engine.director.promises import open_commitments, session_commitments_list

    out = []
    seen = set()
    for row in open_commitments(ctx):
        seen.add(row.get("id"))
        out.append({
            "who": row.get("who") or "",
            "what": row.get("what") or "",
            "status": row.get("status") or "open",
        })
    for row in session_commitments_list(ctx):
        if row.get("id") in seen:
            continue
        if row.get("status") not in {"broken", "kept"}:
            continue
        out.append({
            "who": row.get("who") or "",
            "what": row.get("what") or "",
            "status": row.get("status") or "",
        })
    return out


def _secrets(ctx: dict) -> List[Dict[str, Any]]:
    from engine.secrets import discoveries_from_context

    out = []
    for sid, audiences in discoveries_from_context(ctx).items():
        out.append({"id": sid, "known_by": list(audiences)})
    return out
