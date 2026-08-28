import json
import time
from typing import Any, Callable, Dict, List, Optional

from engine.memory_identity import world_id_from_context
from engine.memory_store import _connect, ensure_schema, get_entity_id_by_name


def _clamp_priority(value: Any) -> int:
    try:
        n = int(value)
    except (TypeError, ValueError):
        n = 3
    return max(1, min(5, n))


def normalize_character_agendas(cdata: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Authored agendas from a character card (structured rows or legacy goals strings)."""
    if not isinstance(cdata, dict):
        return []

    raw = cdata.get("agendas")
    if isinstance(raw, list) and raw:
        out: List[Dict[str, Any]] = []
        for item in raw:
            if not isinstance(item, dict):
                continue
            goal = str(item.get("goal") or "").strip()
            if not goal:
                continue
            row: Dict[str, Any] = {
                "goal": goal,
                "priority": _clamp_priority(item.get("priority", 3)),
            }
            block = str(item.get("blocking_condition") or "").strip()
            if block:
                row["blocking_condition"] = block
            out.append(row)
        if out:
            return out

    goals = cdata.get("goals")
    if isinstance(goals, list):
        return [
            {"goal": str(g).strip(), "priority": 3}
            for g in goals
            if str(g).strip()
        ]
    return []


def get_active_agendas(session_id: str = "", *, world_id: Optional[str] = None) -> List[Dict[str, Any]]:
    """Fetch unresolved agendas for entities in the given world."""
    _ = session_id  # reserved for future per-session agenda rows
    ensure_schema()
    conn = _connect()
    try:
        params: tuple[Any, ...] = ()
        world_clause = ""
        if world_id and str(world_id).strip():
            world_clause = " AND e.world_id = ?"
            params = (str(world_id).strip(),)
        cur = conn.execute(
            f"""
            SELECT a.id, a.entity_id, e.name as entity_name, a.goal, a.priority,
                   a.deadline, a.progress, a.blocking_condition
            FROM agendas a
            JOIN entities e ON a.entity_id = e.id
            WHERE a.resolved_at IS NULL{world_clause}
            """,
            params,
        )
        return [dict(row) for row in cur.fetchall()]
    finally:
        conn.close()


def create_agenda(
    entity_id: int,
    goal: str,
    *,
    priority: int = 3,
    blocking_condition: Optional[str] = None,
    deadline: Optional[int] = None,
) -> int:
    """Insert one agenda row. Caller should prefer seed_entity_agendas for upsert semantics."""
    ensure_schema()
    goal_text = str(goal or "").strip()
    if not goal_text:
        raise ValueError("goal is required")
    conn = _connect()
    try:
        cur = conn.execute(
            """
            INSERT INTO agendas (
                entity_id, goal, priority, deadline, progress,
                blocking_condition, triggered_by, resolved_at, created_at
            ) VALUES (?, ?, ?, ?, 0.0, ?, NULL, NULL, ?)
            """,
            (
                int(entity_id),
                goal_text,
                _clamp_priority(priority),
                deadline,
                str(blocking_condition or "").strip() or None,
                int(time.time()),
            ),
        )
        conn.commit()
        return int(cur.lastrowid)
    finally:
        conn.close()


def seed_entity_agendas(entity_id: int, agendas: List[Dict[str, Any]]) -> int:
    """
    Upsert authored agendas for one entity.

    Existing unresolved rows with the same goal text are left untouched so runtime
    progress is preserved across reloads.
    """
    ensure_schema()
    if not agendas:
        return 0
    conn = _connect()
    created = 0
    try:
        for row in agendas:
            goal = str(row.get("goal") or "").strip()
            if not goal:
                continue
            existing = conn.execute(
                """
                SELECT id FROM agendas
                WHERE entity_id = ? AND goal = ? AND resolved_at IS NULL
                LIMIT 1
                """,
                (int(entity_id), goal),
            ).fetchone()
            if existing:
                continue
            conn.execute(
                """
                INSERT INTO agendas (
                    entity_id, goal, priority, deadline, progress,
                    blocking_condition, triggered_by, resolved_at, created_at
                ) VALUES (?, ?, ?, NULL, 0.0, ?, NULL, NULL, ?)
                """,
                (
                    int(entity_id),
                    goal,
                    _clamp_priority(row.get("priority", 3)),
                    str(row.get("blocking_condition") or "").strip() or None,
                    int(time.time()),
                ),
            )
            created += 1
        conn.commit()
        return created
    finally:
        conn.close()


def seed_agendas_from_characters(world_id: str, characters: Dict[str, Any]) -> int:
    """Seed SQLite agendas from authored character cards for one world."""
    wid = str(world_id or "").strip()
    if not wid or not isinstance(characters, dict):
        return 0
    total = 0
    for _key, cdata in characters.items():
        if not isinstance(cdata, dict):
            continue
        name = str(cdata.get("name") or _key or "").strip()
        if not name:
            continue
        agendas = normalize_character_agendas(cdata)
        if not agendas:
            continue
        eid = get_entity_id_by_name(name, world_id=wid)
        if not eid:
            continue
        total += seed_entity_agendas(eid, agendas)
    return total


def update_agenda_progress(agenda_id: int, new_progress: float, is_resolved: bool = False):
    """Update progress or resolve an agenda."""
    ensure_schema()
    conn = _connect()
    try:
        if is_resolved:
            conn.execute(
                "UPDATE agendas SET progress = ?, resolved_at = ? WHERE id = ?",
                (new_progress, int(time.time()), agenda_id),
            )
        else:
            conn.execute("UPDATE agendas SET progress = ? WHERE id = ?", (new_progress, agenda_id))
        conn.commit()
    finally:
        conn.close()


def log_offscreen_event(session_id: str, turn_number: int, content: str):
    """Log an offscreen action to the events table."""
    ensure_schema()
    conn = _connect()
    try:
        conn.execute(
            """
            INSERT INTO events (session_id, turn_number, type, content, created_at)
            VALUES (?, ?, 'offscreen', ?, 0)
            """,
            (session_id, turn_number, content),
        )
        conn.commit()
    finally:
        conn.close()


def evaluate_agenda_impact(agenda: Dict[str, Any], recent_events_text: str, ask_fn: Callable) -> Dict[str, Any]:
    """Uses LLM to determine if recent events affected this agenda."""
    system = "You are an NPC logic engine. Return ONLY valid JSON."
    prompt = f"""NPC Agenda Evaluation
Entity: {agenda['entity_name']}
Current Goal: {agenda['goal']}
Current Progress: {agenda['progress']}
Blocking Condition: {agenda['blocking_condition'] or 'None'}

Recent World Events:
{recent_events_text}

Did the recent events advance, block, or resolve this goal? If the NPC is acting off-screen to advance a high-priority goal, describe the off-screen event.
Progress should be 0.0 to 1.0. If complete, set is_resolved to true.

Return JSON:
{{
  "progress": float,
  "is_resolved": bool,
  "offscreen_event": "string or null if no offscreen action happened"
}}
"""
    response, _, _, _ = ask_fn(prompt, system, temperature=0.2, max_tokens=256)
    try:
        clean = response.strip()
        if clean.startswith("```json"):
            clean = clean[7:]
        elif clean.startswith("```"):
            clean = clean[3:]
        if clean.endswith("```"):
            clean = clean[:-3]
        return json.loads(clean.strip())
    except Exception:
        return {"progress": agenda["progress"], "is_resolved": False, "offscreen_event": None}


def tick_agendas(session_id: str, context: Dict[str, Any], ask_fn: Callable) -> List[Dict[str, Any]]:
    """The World Tick. Runs after Analyst to update NPC agendas."""
    try:
        world_id = world_id_from_context(context)
    except ValueError:
        return []

    agendas = get_active_agendas(session_id, world_id=world_id)
    if not agendas:
        return []

    recent_events = context.get("event_log", [])
    if not recent_events:
        return []

    last_event = recent_events[-1].get("detail", "")
    turn_num = context.get("turn_count", 0)

    tick_results = []

    for agenda in agendas:
        res = evaluate_agenda_impact(agenda, last_event, ask_fn)

        progress_changed = res.get("progress") != agenda["progress"] or res.get("is_resolved")
        if progress_changed:
            update_agenda_progress(
                agenda["id"],
                res.get("progress", agenda["progress"]),
                res.get("is_resolved", False),
            )

        offscreen_happened = False
        if agenda["priority"] >= 4:
            active_chars = [c.get("name") for c in context.get("characters", [])]
            is_present = agenda["entity_name"] in active_chars

            if not is_present and res.get("offscreen_event"):
                log_offscreen_event(session_id, turn_num, res["offscreen_event"])
                offscreen_happened = True

        tick_results.append(
            {
                "entity": agenda["entity_name"],
                "goal": agenda["goal"],
                "old_progress": agenda["progress"],
                "new_progress": res.get("progress"),
                "resolved": res.get("is_resolved"),
                "offscreen_event": res.get("offscreen_event") if offscreen_happened else None,
            }
        )

    return tick_results
