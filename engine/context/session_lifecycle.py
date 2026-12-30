"""Session context create, history, and pending-turn commit."""

import re
import uuid
from typing import Optional

from engine.message_format import format_episodic_turn_content
from engine.context.prompts import compose_narrator_brief, resolve_token_economy
from engine.context.roster_labels import user_character_label_for_prompt


def enqueue_event_embedding(context, event_id, content) -> None:
    """Background-embed a canonical event when the session has a live embedder."""
    if not event_id or not context or not context.get("memory_embeddings_enabled"):
        return
    text = str(content or "").strip()
    if not text:
        return
    from engine.memory.retrieval import _embed_and_store_event
    from engine.memory.schema import spawn_db_thread

    sm_cfg = getattr(context.get("state_manager"), "config", None)
    spawn_db_thread(lambda: _embed_and_store_event(event_id, text, sm_cfg), name="event-embed")


_embedding_sessions: set = set()


def embed_missing_turns(context) -> None:
    """Embed, in the background, turns and notes that have no vector yet.

    An imported story arrives without vectors, and so do turns played while the
    embedder was missing. Without this they can only be found by exact words.
    """
    if not isinstance(context, dict) or not context.get("memory_embeddings_enabled"):
        return
    from engine.memory.retrieval import backfill_embeddings
    from engine.memory.schema import spawn_db_thread
    from engine.memory.turn_notes import refresh_vectors
    from engine.memory_store import resolve_memory_event_id

    sid = resolve_memory_event_id(context)
    if not sid or sid in _embedding_sessions:
        return
    config = getattr(context.get("state_manager"), "config", None)

    def _run() -> None:
        try:
            backfill_embeddings(config=config, session_id=int(sid))
            refresh_vectors(int(sid), config, limit=-1)
        except Exception as ex:
            print(f"[memory] embedding older turns stopped: {ex}")
        finally:
            _embedding_sessions.discard(sid)

    _embedding_sessions.add(sid)
    spawn_db_thread(_run, name="embed-missing-turns")


def create_context(
    state_manager,
    characters=None,
    response_length="medium",
    user_character="",
    scene="",
    starting_scenario: str = "",
    mode="api",
    rp_style: str = "balanced",
    use_inventory: Optional[bool] = None,
    memory_isolated: bool = False,
):
    if characters is None:
        characters = []
    # Live turns rebuild context["system"] via compile_system_prompt (YAML library
    # + this world narrator brief). Persist the brief so it is not lost.
    config = state_manager.config
    brief = compose_narrator_brief(config)
    system = brief or "You are a roleplay engine."

    token_economy = resolve_token_economy(config)
    max_hist = token_economy.get("max_history_turns")
    _hist_turns = int(max_hist) if max_hist is not None else 5
    max_his_size = max(2, _hist_turns * 2)
    
    runtime_cfg = (config.get("system_runtime") or {})
    chrono_cfg = runtime_cfg.get("chrono_tracker") or {}
    start_minutes = int(chrono_cfg.get("start_minutes", 9 * 60))
    day_start = int(chrono_cfg.get("start_day", 1))
    start_weekday = int(chrono_cfg.get("start_weekday", 0)) % 7
    try:
        authored_pace = int(chrono_cfg.get("minutes_per_turn", 0) or 0)
    except (TypeError, ValueError):
        authored_pace = 0
    if authored_pace == 5:
        authored_pace = 0
    from engine.chrono.bands import opening_clock_minutes

    start_minutes = opening_clock_minutes(start_minutes, starting_scenario)

    if use_inventory is None:
        use_inventory = rp_style not in {"romance", "slice", "slice_of_life"}

    global_inv_seed = runtime_cfg.get("global_inventory") or []
    if not isinstance(global_inv_seed, list):
        global_inv_seed = []

    ctx = {
        "state_manager": state_manager,
        "system": system,
        "narrator_brief": brief,
        "mode": mode,
        "history": [],
        "max_his_size": max_his_size,
        "important":[],
        "characters": characters,
        "response_length": response_length,
        "world_state": "",
        "scene": scene,
        "starting_scenario": str(starting_scenario or "").strip(),
        "starting_scenario_active": bool(str(starting_scenario or "").strip()),
        "user_character": user_character,
        "user_character_label": "",
        "seen_techniques": [],
        "turn_count": 0,
        "event_log": [],
        "token_economy": token_economy,
        "rp_style": rp_style,
        "use_inventory": bool(use_inventory),
        "global_inventory": list(global_inv_seed),
        "memory_isolated": bool(memory_isolated),
        "chrono": {
            "enabled": bool(chrono_cfg.get("enabled", True)),
            "minutes_per_turn": authored_pace,
            "tick_opt_in": authored_pace > 0,
            "day": day_start,
            "minutes": max(0, min(24 * 60 - 1, start_minutes)),
            "start_weekday": start_weekday,
            "last_tick_turn": 0,
        },
        "session_prefs": {
            "chapter_turns": 20,
            "chapter_names": {},
            "weather": "",
            "temp": "",
            "narration_verbosity": "normal",
            "narration_cast": "focused",
            "prose_format": "asterisk",
            "offscreen_every_turns": 12,
            "offscreen_enabled": True,
            "relation_neutral_below": 0.35,
        },
        "inference": {},
        "memory_session_id": str(uuid.uuid4()),
        "memory_migrated": False,
        "style_sample": "",
        "memory_embeddings_enabled": False,
        "nce_active": [],
        "nce_muted_entries": {},
        "combat_active": False,
    }
    from engine.memory_store import ensure_memory_event_id

    ensure_memory_event_id(ctx)
    from engine.agenda_manager import hydrate_agendas_for_context

    hydrate_agendas_for_context(ctx)
    return ctx


def add_to_history(context, message):
    """Append a history row (role-tagged dict or legacy plain string)."""
    from engine.turn_history import ingest_narrator_turn, ingest_player_turn, normalize_history_entry

    hist = context.setdefault("history", [])
    if isinstance(message, dict) and message.get("role"):
        hist.append(normalize_history_entry(message, index=len(hist)))
    else:
        text = str(message or "").strip()
        if not text:
            return
        if len(hist) % 2 == 0:
            hist.append(ingest_player_turn(text))
        else:
            hist.append(ingest_narrator_turn(text))
    if len(hist) % 2 == 0:
        from engine.turn_history import compact_live_history

        compact_live_history(context)


def set_pending_turn(
    context,
    user_input: str,
    narration: str,
    *,
    turn_number: int = 0,
    witnesses: Optional[list] = None,
) -> None:
    """Hold the latest turn until the player submits the next input (regen-safe)."""
    user = str(user_input or "").strip()
    narr = str(narration or "").strip()
    if not user and not narr:
        context.pop("_pending_turn", None)
        return
    context["_pending_turn"] = {
        "user_input": user,
        "narration": narr,
        "turn_number": int(turn_number or context.get("turn_count") or 0),
        "witnesses": list(witnesses or []),
        "degraded": bool(context.pop("_narration_fallback_used", False)),
    }


def _episodic_turn_content_complete(user_input: str, narration: str) -> bool:
    narr = str(narration or "").strip()
    if not narr:
        return False
    if narr == "(No narration block returned.)":
        return False
    user = str(user_input or "").strip()
    return bool(user or narr)


def _narration_from_turn_entry(entry: dict) -> str:
    bits: list[str] = []
    for panel in entry.get("panels") or []:
        if not isinstance(panel, dict):
            continue
        if str(panel.get("type") or "") == "user_action":
            continue
        text = str(panel.get("text") or "").strip()
        if text:
            bits.append(text)
    if bits:
        return "\n".join(bits)
    return str(entry.get("narration") or "").strip()


def seed_episodic_turns_from_turn_log(context, turn_log) -> int:
    """Write canonical ``events`` type=turn rows from a parked turn_log.

    Chat import and session import persist ``session_turns`` via save documents,
    but Lane B / pointer retrieval read ``events``. Without this, imported
    history is invisible to episodic search until a live turn commits.
    Does not enqueue embeddings (import can be thousands of turns).
    """
    if not isinstance(context, dict):
        return 0
    systems = context.get("systems") or {}
    if systems.get("memory") is False:
        return 0

    from engine.memory.policy import enable_event_sourced_mode
    from engine.memory_store import replace_turn_episodic_event, resolve_memory_event_id
    from engine.witness_utils import live_roster_witnesses, witnesses_from_context

    enable_event_sourced_mode(context)
    mem_sid_int = resolve_memory_event_id(context)
    if not mem_sid_int:
        return 0
    witnesses = witnesses_from_context(context)
    player = user_character_label_for_prompt(context)
    written = 0
    for entry in turn_log or []:
        if not isinstance(entry, dict):
            continue
        try:
            turn_no = int(entry.get("turn") or 0)
        except (TypeError, ValueError):
            turn_no = 0
        if turn_no <= 0:
            continue
        user = str(entry.get("user_input") or "").strip()
        narr = _narration_from_turn_entry(entry)
        if not _episodic_turn_content_complete(user, narr):
            continue
        content = format_episodic_turn_content(player, user, narr)
        try:
            replace_turn_episodic_event(
                mem_sid_int,
                turn_no,
                content,
                # Who was there then, not who is there now.
                witnesses=live_roster_witnesses(entry) or witnesses,
                context=context,
            )
        except Exception:
            continue
        written += 1
    return written


def maybe_seed_episodic_turns_from_turn_log(context, turn_log, memory_graph=None) -> int:
    """Seed Lane B turns from turn_log unless a 1.2 graph already has them."""
    from engine.memory.transfer import memory_graph_has_turn_events

    if memory_graph_has_turn_events(memory_graph):
        return 0
    return seed_episodic_turns_from_turn_log(context, turn_log)


def commit_episodic_for_pending_turn(context) -> bool:
    """
    Persist episodic memory when a provisional turn is committed to <history>.
    Writes this context's ``memory_session_id`` only. Skips empty narration
    and duplicate graph-only rows.
    """
    systems = context.get("systems") or {}
    if systems.get("memory") is False:
        return False

    pending = context.get("_pending_turn")
    if not isinstance(pending, dict):
        return False

    user = str(pending.get("user_input") or "").strip()
    narr = str(pending.get("narration") or "").strip()
    from engine.continuation import is_continuation_turn

    # Sentinel must not land in FTS / embeddings (pollutes later recall).
    if is_continuation_turn(user):
        user = ""
    if not _episodic_turn_content_complete(user, narr):
        return False

    from engine.memory_store import replace_turn_episodic_event, resolve_memory_event_id

    mem_sid_int = resolve_memory_event_id(context)
    if not mem_sid_int:
        return False

    turn_no = int(pending.get("turn_number") or context.get("turn_count") or 0)
    if turn_no <= 0:
        return False

    if pending.get("degraded"):
        try:
            from engine.memory.events import delete_turn_episodic_event

            delete_turn_episodic_event(mem_sid_int, turn_no)
        except Exception:
            return False
        return False

    witnesses = pending.get("witnesses")
    if not isinstance(witnesses, list) or not witnesses:
        from engine.witness_utils import witnesses_from_context

        witnesses = witnesses_from_context(context)

    content = format_episodic_turn_content(
        user_character_label_for_prompt(context),
        user,
        narr,
    )
    try:
        event_id = replace_turn_episodic_event(
            mem_sid_int,
            turn_no,
            content,
            witnesses=witnesses,
            context=context,
        )
        enqueue_event_embedding(context, event_id, content)
        return bool(event_id)
    except Exception:
        return False


def _history_row_of_turn(
    context, turn_log: Optional[list], turn_number: int, narration: str, user_input: Optional[str]
) -> Optional[int]:
    """Index of a turn's narrator row in ``<history>``, or None when that is not certain.

    Counted from the end, because old rows are trimmed from the front. The row holds
    the reply as the model wrote it (speech tags, ledger) and the log holds it as
    shown, so the words are compared, not the text.
    """
    from engine.message_format import without_ledger_block

    history = context.get("history") if isinstance(context.get("history"), list) else []
    pending = context.get("_pending_turn") if isinstance(context.get("_pending_turn"), dict) else {}
    row = len(history) - 1
    for entry in reversed(turn_log or []):
        turn = int(entry.get("turn") or 0)
        if turn == turn_number:
            break
        if turn != int(pending.get("turn_number") or 0):
            row -= 2 if str(entry.get("user_input") or "").strip() else 1
    else:
        return None
    line = str(user_input or "").strip()
    if row < (1 if line else 0) or not all(isinstance(r, dict) for r in history):
        return None
    if history[row].get("role") != "narrator":
        return None
    if line and history[row - 1] != {"role": "player", "content": line}:
        return None
    said = re.findall(r"\w+", without_ledger_block(history[row].get("content")).lower())
    shown = re.findall(r"\w+", str(narration or "").lower())
    return row if shown and len(set(shown) & set(said)) >= 0.9 * len(set(shown)) else None


def edit_remembered_turn(
    context,
    turn_number: int,
    *,
    old_narration: str = "",
    narration: Optional[str] = None,
    user_input: Optional[str] = None,
    old_user_input: Optional[str] = None,
    turn_log: Optional[list] = None,
) -> None:
    """The player rewrote a turn's text. The narrator reads it from three places:
    the held latest turn, ``<history>``, and the quote on file."""
    from engine.continuation import is_continuation_turn
    from engine.memory.events import edit_turn_quote
    from engine.memory_store import resolve_memory_event_id

    pending = context.get("_pending_turn")
    if isinstance(pending, dict) and int(pending.get("turn_number") or 0) == int(turn_number):
        if narration is not None:
            pending["narration"] = str(narration).strip()
            pending["degraded"] = False
        if user_input is not None and not is_continuation_turn(pending.get("user_input")):
            pending["user_input"] = str(user_input).strip()
        commit_episodic_for_pending_turn(context)
        return
    from engine.turn_history import ingest_narrator_turn, ingest_player_turn

    history = context.get("history") if isinstance(context.get("history"), list) else []
    row = _history_row_of_turn(context, turn_log, int(turn_number), old_narration, old_user_input)
    if row is not None:
        if narration is not None:
            history[row] = ingest_narrator_turn(str(narration).strip())
        if user_input is not None and str(old_user_input or "").strip():
            history[row - 1] = ingest_player_turn(user_input)
    sid = resolve_memory_event_id(context)
    if not sid or (context.get("systems") or {}).get("memory") is False:
        return
    content = format_episodic_turn_content(
        user_character_label_for_prompt(context),
        str((old_user_input if user_input is None else user_input) or "").strip(),
        str(old_narration if narration is None else narration).strip(),
    )
    enqueue_event_embedding(context, edit_turn_quote(sid, int(turn_number), content, context), content)


def commit_pending_turn_to_history(context) -> bool:
    """Commit a provisional turn when the player advances to the next input."""
    from engine.continuation import is_continuation_turn

    pending = context.get("_pending_turn")
    if not isinstance(pending, dict):
        return False
    user = str(pending.get("user_input") or "").strip()
    narr = str(pending.get("narration") or "").strip()
    commit_episodic_for_pending_turn(context)
    from engine.turn_history import ingest_narrator_turn, ingest_player_turn

    if user and not is_continuation_turn(user):
        add_to_history(context, ingest_player_turn(user))
    if narr:
        add_to_history(context, ingest_narrator_turn(narr))
    context.pop("_pending_turn", None)
    return bool((user and not is_continuation_turn(user)) or narr)

def add_to_pinned(context, message):
    context["important"].append(message)

def unpin(context, message):
    context["important"].remove(message)
