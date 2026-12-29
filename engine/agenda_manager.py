import re
import time
from typing import Any, Dict, List, Optional, Set, Tuple

from engine.memory.schema import owned_write_conn
from engine.memory_store import _connect, ensure_schema, get_entity_id_by_name, world_id_from_context

_AGENDA_KEY_RE = re.compile(r"^[^\W\d_]\w{0,79}$")


def _clamp_priority(value: Any) -> int:
    try:
        n = int(value)
    except (TypeError, ValueError):
        n = 3
    return max(1, min(5, n))


def slugify_agenda_key(goal: str, explicit: Optional[str] = None) -> str:
    """Stable slug for agenda completion matching."""
    raw = str(explicit or "").strip().lower()
    if raw:
        key = re.sub(r"\W+", "_", raw)
        key = re.sub(r"_+", "_", key).strip("_")
        if key and _AGENDA_KEY_RE.match(key):
            return key[:80]
    base = re.sub(r"\W+", "_", str(goal or "").strip().lower())
    base = re.sub(r"_+", "_", base).strip("_")
    if not base:
        base = "goal"
    if not base[0].isalpha():
        base = f"g_{base}"
    return base[:80]


def _ascii_key(goal: str) -> str:
    """The key 0.9 made from this goal text."""
    base = re.sub(r"[^a-z0-9]+", "_", goal.lower()).strip("_") or "goal"
    return (base if base[0].isalpha() else f"g_{base}")[:80]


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
            akey = str(item.get("agenda_key") or "").strip()
            if akey:
                row["agenda_key"] = slugify_agenda_key(goal, akey)
            else:
                row["agenda_key"] = slugify_agenda_key(goal)
            prereq = str(item.get("requires_agenda_key") or "").strip()
            if prereq:
                row["requires_agenda_key"] = slugify_agenda_key("", prereq)
            out.append(row)
        if out:
            return out

    goals = cdata.get("goals")
    if isinstance(goals, list):
        return [
            {
                "goal": str(g).strip(),
                "priority": 3,
                "agenda_key": slugify_agenda_key(str(g).strip()),
            }
            for g in goals
            if str(g).strip()
        ]
    return []


def backfill_agenda_keys_for_world(world_id: str, conn: Any = None) -> int:
    """Assign slugs to legacy template rows missing agenda_key (same world)."""
    ensure_schema()
    wid = str(world_id or "").strip()
    if not wid:
        return 0
    sql_select = """
        SELECT a.id, a.goal
        FROM agendas a
        JOIN entities e ON a.entity_id = e.id
        WHERE e.world_id = ? AND a.resolved_at IS NULL
          AND (a.agenda_key IS NULL OR TRIM(a.agenda_key) = '')
        """
    updated = 0

    def _run(db: Any) -> int:
        n = 0
        for row in db.execute(sql_select, (wid,)).fetchall():
            key = slugify_agenda_key(str(row["goal"] or ""))
            db.execute("UPDATE agendas SET agenda_key = ? WHERE id = ?", (key, int(row["id"])))
            n += 1
        return n

    if conn is not None:
        updated = _run(conn)
        return updated
    db = _connect()
    try:
        updated = _run(db)
        db.commit()
        return updated
    finally:
        db.close()


def hydrate_session_agendas(session_event_id: int, world_id: str, conn: Any = None) -> int:
    """Ensure session rows exist for every unresolved agenda template in the world.

    Pass ``conn`` when already inside a write transaction; a second connection would
    block on the caller's write lock.
    """
    ensure_schema()
    wid = str(world_id or "").strip()
    if not wid:
        return 0
    sid = int(session_event_id)
    with owned_write_conn(conn) as db:
        backfill_agenda_keys_for_world(wid, conn=db)
        cur = db.execute(
            """
            INSERT OR IGNORE INTO agenda_session_state (session_id, agenda_id, status)
            SELECT ?, a.id, 'active'
            FROM agendas a
            JOIN entities e ON a.entity_id = e.id
            WHERE e.world_id = ? AND a.resolved_at IS NULL
            """,
            (sid, wid),
        )
        return int(cur.rowcount or 0)


def _session_done_keys(
    conn: Any, session_event_id: int, entity_id: int
) -> Set[str]:
    rows = conn.execute(
        """
        SELECT a.agenda_key
        FROM agenda_session_state s
        JOIN agendas a ON a.id = s.agenda_id
        WHERE s.session_id = ? AND a.entity_id = ? AND s.status = 'done'
          AND a.agenda_key IS NOT NULL AND TRIM(a.agenda_key) != ''
        """,
        (int(session_event_id), int(entity_id)),
    ).fetchall()
    return {str(r["agenda_key"]).strip().lower() for r in rows if r["agenda_key"]}


def _prereq_satisfied(requires_key: Optional[str], done_keys: Set[str]) -> bool:
    req = str(requires_key or "").strip().lower()
    if not req:
        return True
    return req in done_keys


def get_session_agendas(
    session_event_id: int,
    world_id: str,
    *,
    include_done: bool = False,
    prompt_visible_only: bool = True,
    entity_names: Optional[List[str]] = None,
) -> List[Dict[str, Any]]:
    """Join world templates with per-session status."""
    ensure_schema()
    wid = str(world_id or "").strip()
    if not wid:
        return []
    sid = int(session_event_id)
    hydrate_session_agendas(sid, wid)
    name_filter: Set[str] = set()
    if entity_names:
        name_filter = {str(n).strip().lower() for n in entity_names if str(n).strip()}

    conn = _connect()
    try:
        cur = conn.execute(
            """
            SELECT a.id, a.entity_id, e.name AS entity_name, a.goal, a.priority,
                   a.deadline, a.blocking_condition, a.agenda_key, a.requires_agenda_key,
                   s.status, s.resolved_turn
            FROM agendas a
            JOIN entities e ON a.entity_id = e.id
            JOIN agenda_session_state s ON s.agenda_id = a.id AND s.session_id = ?
            WHERE e.world_id = ? AND a.resolved_at IS NULL
            ORDER BY a.priority DESC, a.id ASC
            """,
            (sid, wid),
        )
        rows = [dict(r) for r in cur.fetchall()]
        out: List[Dict[str, Any]] = []
        done_by_entity: Dict[int, Set[str]] = {}
        for row in rows:
            eid = int(row["entity_id"])
            if eid not in done_by_entity:
                done_by_entity[eid] = _session_done_keys(conn, sid, eid)

        for row in rows:
            status = str(row.get("status") or "active").strip().lower()
            if status == "done" and not include_done:
                continue
            if status not in {"active", "blocked", "done"}:
                continue
            ename = str(row.get("entity_name") or "").strip()
            if name_filter and ename.lower() not in name_filter:
                continue
            eid = int(row["entity_id"])
            if prompt_visible_only and status == "active":
                if not _prereq_satisfied(row.get("requires_agenda_key"), done_by_entity[eid]):
                    continue
            item = dict(row)
            item["progress"] = 1.0 if status == "done" else 0.0
            out.append(item)
        return out
    finally:
        conn.close()


def get_active_agendas(
    session_id: str = "",
    *,
    world_id: Optional[str] = None,
    context: Optional[Dict[str, Any]] = None,
    include_done: bool = False,
) -> List[Dict[str, Any]]:
    """Session-scoped agendas for prompts, God Mode, and API."""
    from engine.memory.identity import normalize_memory_event_id

    if context is not None and world_id is None:
        try:
            world_id = world_id_from_context(context)
        except ValueError:
            return []
    if not world_id:
        return []
    sid = normalize_memory_event_id(session_id or (context or {}).get("memory_session_id"), context)
    return get_session_agendas(
        sid,
        str(world_id),
        include_done=include_done,
        prompt_visible_only=not include_done,
    )


def active_agendas_for_extractor(
    session_event_id: int,
    world_id: str,
    entity_names: List[str],
) -> List[Dict[str, str]]:
    """Active keyed goals for analyst allowlist (scene + witnesses)."""
    rows = get_session_agendas(
        session_event_id,
        world_id,
        include_done=False,
        prompt_visible_only=True,
        entity_names=entity_names,
    )
    out: List[Dict[str, str]] = []
    for row in rows:
        if str(row.get("status") or "").lower() != "active":
            continue
        key = str(row.get("agenda_key") or "").strip()
        if not key:
            continue
        out.append(
            {
                "entity": str(row.get("entity_name") or ""),
                "agenda_key": key,
                "goal": str(row.get("goal") or ""),
            }
        )
    return out


def complete_agenda_allowlist(
    session_event_id: int,
    world_id: str,
    entity_names: Optional[List[str]] = None,
) -> Set[Tuple[str, str]]:
    """Lowercased (entity_name, agenda_key) pairs completable this turn (scene + witnesses)."""
    rows = get_session_agendas(
        session_event_id,
        world_id,
        include_done=False,
        prompt_visible_only=True,
        entity_names=entity_names,
    )
    pairs: Set[Tuple[str, str]] = set()
    for row in rows:
        if str(row.get("status") or "").lower() != "active":
            continue
        en = str(row.get("entity_name") or "").strip().lower()
        key = str(row.get("agenda_key") or "").strip().lower()
        if en and key:
            pairs.add((en, key))
    return pairs


def preview_completable_agenda_goal(
    session_event_id: int,
    entity_id: int,
    agenda_key: str,
    *,
    world_id: Optional[str] = None,
) -> Optional[str]:
    """Read-only: goal text if this agenda could be marked done now (no SQLite write)."""
    ensure_schema()
    key = str(agenda_key or "").strip().lower()
    if not key:
        return None
    sid = int(session_event_id)
    eid = int(entity_id)
    if world_id:
        hydrate_session_agendas(sid, str(world_id))
    conn = _connect()
    try:
        row = conn.execute(
            """
            SELECT a.id, a.goal, a.requires_agenda_key, s.status
            FROM agendas a
            JOIN agenda_session_state s ON s.agenda_id = a.id AND s.session_id = ?
            WHERE a.entity_id = ? AND LOWER(a.agenda_key) = ? AND a.resolved_at IS NULL
            ORDER BY s.status = 'done', a.id
            LIMIT 1
            """,
            (sid, eid, key),
        ).fetchone()
        if not row:
            return None
        status = str(row["status"] or "active").strip().lower()
        if status == "done":
            return None
        done_keys = _session_done_keys(conn, sid, eid)
        if not _prereq_satisfied(row["requires_agenda_key"], done_keys):
            return None
        return str(row["goal"] or "")
    finally:
        conn.close()


def complete_session_agenda(
    session_event_id: int,
    entity_id: int,
    agenda_key: str,
    turn_number: int,
    *,
    world_id: Optional[str] = None,
    conn: Any = None,
) -> Optional[str]:
    """Mark one agenda done for this session; idempotent. Returns goal text if newly committed."""
    ensure_schema()
    key = str(agenda_key or "").strip().lower()
    if not key:
        return None
    sid = int(session_event_id)
    eid = int(entity_id)

    def _write(db: Any) -> Optional[str]:
        if world_id:
            hydrate_session_agendas(sid, str(world_id), conn=db)
        row = db.execute(
            """
            SELECT a.id, a.goal, a.requires_agenda_key, s.status
            FROM agendas a
            JOIN agenda_session_state s ON s.agenda_id = a.id AND s.session_id = ?
            WHERE a.entity_id = ? AND LOWER(a.agenda_key) = ? AND a.resolved_at IS NULL
            ORDER BY s.status = 'done', a.id
            LIMIT 1
            """,
            (sid, eid, key),
        ).fetchone()
        if not row:
            return None
        status = str(row["status"] or "active").strip().lower()
        if status == "done":
            return None
        done_keys = _session_done_keys(db, sid, eid)
        if not _prereq_satisfied(row["requires_agenda_key"], done_keys):
            return None
        now = int(time.time())
        cur = db.execute(
            """
            UPDATE agenda_session_state
            SET status = 'done', resolved_turn = ?, resolved_at = ?
            WHERE session_id = ? AND status = 'active' AND agenda_id IN (
                SELECT id FROM agendas WHERE entity_id = ? AND LOWER(agenda_key) = ?
            )
            """,
            (int(turn_number), now, sid, eid, key),
        )
        if cur.rowcount:
            return str(row["goal"] or "")
        return None

    with owned_write_conn(conn) as db:
        return _write(db)


def complete_session_agenda_by_template_id(
    session_event_id: int,
    agenda_template_id: int,
    turn_number: int,
    *,
    world_id: Optional[str] = None,
) -> Optional[str]:
    ensure_schema()
    sid = int(session_event_id)
    aid = int(agenda_template_id)
    if world_id:
        hydrate_session_agendas(sid, str(world_id))
    conn = _connect()
    try:
        row = conn.execute(
            """
            SELECT a.entity_id, a.agenda_key, a.goal, a.requires_agenda_key, s.status
            FROM agendas a
            JOIN agenda_session_state s ON s.agenda_id = a.id AND s.session_id = ?
            WHERE a.id = ?
            """,
            (sid, aid),
        ).fetchone()
        if not row:
            return None
        key = str(row["agenda_key"] or "").strip()
        if not key:
            return None
        return complete_session_agenda(
            sid,
            int(row["entity_id"]),
            key,
            turn_number,
            world_id=world_id,
        )
    finally:
        conn.close()


def purge_agenda_state_after_turn(
    session_event_id: int, turn_number: int, conn: Any = None
) -> None:
    """Rewind agenda completions after a replay cut."""
    ensure_schema()
    params = (int(session_event_id), int(turn_number))
    sql = """
            UPDATE agenda_session_state
            SET status = 'active', resolved_turn = NULL, resolved_at = NULL
            WHERE session_id = ? AND COALESCE(resolved_turn, 0) > ?
            """
    if conn is not None:
        conn.execute(sql, params)
        return
    db = _connect()
    try:
        db.execute(sql, params)
        db.commit()
    finally:
        db.close()


def purge_agenda_state_at_turn(
    session_event_id: int, turn_number: int, conn: Any = None
) -> None:
    """Revert completions recorded on exactly this turn (same-turn regen)."""
    ensure_schema()
    params = (int(session_event_id), int(turn_number))
    sql = """
            UPDATE agenda_session_state
            SET status = 'active', resolved_turn = NULL, resolved_at = NULL
            WHERE session_id = ? AND resolved_turn = ?
            """
    if conn is not None:
        conn.execute(sql, params)
        return
    db = _connect()
    try:
        db.execute(sql, params)
        db.commit()
    finally:
        db.close()


def seed_entity_agendas(entity_id: int, agendas: List[Dict[str, Any]]) -> int:
    """
    Upsert authored agendas for one entity.

    Existing unresolved rows with the same goal text are left untouched; missing
    agenda_key columns on existing rows are backfilled. A goal reworded under the same
    key is the same goal: its text changes and its progress stays.
    """
    ensure_schema()
    if not agendas:
        return 0
    conn = _connect()
    created = 0
    seen_keys: Set[str] = set()
    try:
        for row in agendas:
            goal = str(row.get("goal") or "").strip()
            if not goal:
                continue
            agenda_key = slugify_agenda_key(goal, row.get("agenda_key"))
            requires = str(row.get("requires_agenda_key") or "").strip()
            requires_key = slugify_agenda_key("", requires) if requires else None
            existing = conn.execute(
                """
                SELECT id, agenda_key FROM agendas
                WHERE entity_id = ? AND goal = ? AND resolved_at IS NULL
                LIMIT 1
                """,
                (int(entity_id), goal),
            ).fetchone()
            if not existing and agenda_key not in seen_keys:
                existing = conn.execute(
                    """
                    SELECT id, agenda_key FROM agendas
                    WHERE entity_id = ? AND agenda_key = ? AND resolved_at IS NULL
                    ORDER BY id DESC LIMIT 1
                    """,
                    (int(entity_id), agenda_key),
                ).fetchone()
                if existing:
                    conn.execute("UPDATE agendas SET goal = ? WHERE id = ?", (goal, int(existing["id"])))
            seen_keys.add(agenda_key)
            if existing:
                # 0.9 cut keys down to a-z: "prot_ger" for "protéger", "goal" for "долг".
                # A goal that requires this one looks for the full key. A key made from
                # the goal text never replaces one the author chose.
                old_key = existing["agenda_key"]
                if not old_key or str(row.get("agenda_key") or "").strip() or old_key == _ascii_key(goal):
                    conn.execute(
                        "UPDATE agendas SET agenda_key = ? WHERE id = ?",
                        (agenda_key, int(existing["id"])),
                    )
                if requires_key:
                    conn.execute(
                        "UPDATE agendas SET requires_agenda_key = ? WHERE id = ?",
                        (requires_key, int(existing["id"])),
                    )
                continue
            conn.execute(
                """
                INSERT INTO agendas (
                    entity_id, goal, priority, deadline, progress,
                    blocking_condition, triggered_by, resolved_at, created_at,
                    agenda_key, requires_agenda_key
                ) VALUES (?, ?, ?, NULL, 0.0, ?, NULL, NULL, ?, ?, ?)
                """,
                (
                    int(entity_id),
                    goal,
                    _clamp_priority(row.get("priority", 3)),
                    str(row.get("blocking_condition") or "").strip() or None,
                    int(time.time()),
                    agenda_key,
                    requires_key,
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


def hydrate_agendas_for_context(context: Dict[str, Any]) -> None:
    """Call after memory session id is established."""
    try:
        from engine.memory.identity import ensure_memory_event_id

        sid = ensure_memory_event_id(context)
        wid = world_id_from_context(context)
        hydrate_session_agendas(sid, wid)
    except Exception:
        return
