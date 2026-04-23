import json
from typing import Dict, Any, Callable, List
from engine.memory_store import _connect, ensure_schema

def get_active_agendas(session_id: str) -> List[Dict[str, Any]]:
    """Fetch all unresolved agendas for the current session's world/entities."""
    ensure_schema()
    conn = _connect()
    try:
        # Get active agendas joined with entity names
        cur = conn.execute("""
            SELECT a.id, a.entity_id, e.name as entity_name, a.goal, a.priority, 
                   a.deadline, a.progress, a.blocking_condition
            FROM agendas a
            JOIN entities e ON a.entity_id = e.id
            WHERE a.resolved_at IS NULL
        """)
        return [dict(row) for row in cur.fetchall()]
    finally:
        conn.close()

def update_agenda_progress(agenda_id: int, new_progress: float, is_resolved: bool = False):
    """Update progress or resolve an agenda."""
    ensure_schema()
    conn = _connect()
    try:
        if is_resolved:
            # Need to get current world clock for resolved_at, or just use time/turn
            conn.execute("UPDATE agendas SET progress = ?, resolved_at = 1 WHERE id = ?", (new_progress, agenda_id))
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
        conn.execute("""
            INSERT INTO events (session_id, turn_number, type, content, created_at)
            VALUES (?, ?, 'offscreen', ?, 0)
        """, (session_id, turn_number, content))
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
        if clean.startswith("```json"): clean = clean[7:]
        elif clean.startswith("```"): clean = clean[3:]
        if clean.endswith("```"): clean = clean[:-3]
        return json.loads(clean.strip())
    except Exception:
        return {"progress": agenda['progress'], "is_resolved": False, "offscreen_event": None}

def tick_agendas(session_id: str, context: Dict[str, Any], ask_fn: Callable) -> List[Dict[str, Any]]:
    """The World Tick. Runs after Analyst to update NPC agendas."""
    agendas = get_active_agendas(session_id)
    if not agendas:
        return []

    # Gather recent events (just the last turn's dialogue/action for context)
    recent_events = context.get("event_log", [])
    if not recent_events:
        return []
        
    last_event = recent_events[-1].get("detail", "")
    turn_num = context.get("turn_count", 0)

    tick_results = []

    for agenda in agendas:
        # Fast evaluation
        res = evaluate_agenda_impact(agenda, last_event, ask_fn)
        
        # Update progress
        progress_changed = res.get("progress") != agenda["progress"] or res.get("is_resolved")
        if progress_changed:
            update_agenda_progress(agenda["id"], res.get("progress", agenda["progress"]), res.get("is_resolved", False))
            
        # Handle off-screen events for high priority agendas (priority >= 4)
        offscreen_happened = False
        if agenda["priority"] >= 4:
            # Determine if NPC is "on-screen"
            active_chars = [c.get("name") for c in context.get("characters", [])]
            is_present = agenda["entity_name"] in active_chars
            
            if not is_present and res.get("offscreen_event"):
                log_offscreen_event(session_id, turn_num, res["offscreen_event"])
                offscreen_happened = True
        
        tick_results.append({
            "entity": agenda["entity_name"],
            "goal": agenda["goal"],
            "old_progress": agenda["progress"],
            "new_progress": res.get("progress"),
            "resolved": res.get("is_resolved"),
            "offscreen_event": res.get("offscreen_event") if offscreen_happened else None
        })
    
    return tick_results
