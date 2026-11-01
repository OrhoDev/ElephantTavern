"""Compact context bundle for analyst extract (frame, history, episodic RRF)."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

_DEFAULT_HISTORY_TURNS = 3
_DEFAULT_HISTORY_CHARS = 1200
_DEFAULT_ANALYST_EPISODIC_TOP_K = 4
_DEFAULT_ANALYST_EPISODIC_MAX_CHARS = 900


def _narrow_fts_query(text: str, *, max_tokens: int = 5, max_chars: int = 280) -> str:
    """Keep BM25 queries short; FTS5 MATCH ANDs tokens and long queries miss."""
    from engine.context.prompt_assemble import _clip_retrieval_fragment
    from engine.memory.retrieval_bm25 import _sanitize_fts_query

    clipped = _clip_retrieval_fragment(str(text or "").strip(), max_chars)
    tokens = _sanitize_fts_query(clipped).split()
    if max_tokens > 0 and len(tokens) > max_tokens:
        tokens = tokens[:max_tokens]
    return " ".join(tokens)


def _chrono_line(context: Dict[str, Any]) -> str:
    from engine.chrono.bands import CHRONO_BANDS, band_index_for_minutes

    ch = context.get("chrono") if isinstance(context.get("chrono"), dict) else {}
    day = int(ch.get("day") or 1)
    minutes = int(ch.get("minutes") or 0)
    hh, mm = divmod(max(0, minutes), 60)
    weekday_names = ("Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat")
    try:
        start_wd = int(ch.get("start_weekday") or 0)
    except (TypeError, ValueError):
        start_wd = 0
    wd_idx = (start_wd + max(0, day - 1)) % 7
    wd = weekday_names[wd_idx] if 0 <= wd_idx < 7 else "?"
    band = CHRONO_BANDS[band_index_for_minutes(minutes)]
    return f"Day {day} ({wd}) band {band.label} ({band.id}) clock {hh:02d}:{mm:02d}"


def _char_location_current(char: dict) -> str:
    if not isinstance(char, dict):
        return ""
    loc = char.get("location")
    if isinstance(loc, dict):
        return str(loc.get("current") or "").strip()
    state = char.get("state") if isinstance(char.get("state"), dict) else {}
    attrs = state.get("attributes") if isinstance(state.get("attributes"), dict) else {}
    for key in ("location.current", "location"):
        if key in attrs:
            return str(attrs.get(key) or "").strip()
    return ""


def build_analyst_canonical_frame(context: Optional[Dict[str, Any]]) -> str:
    """Deterministic simulation frame: scene, time, roster (pins omit scene/chrono)."""
    ctx = context if isinstance(context, dict) else {}
    from engine.location import scene_display_from_context
    from engine.session_locks import is_location_locked, is_time_locked

    loc_locked = is_location_locked(ctx)
    time_locked = is_time_locked(ctx)

    lines: List[str] = []
    scene = str(ctx.get("scene") or "").strip() or "unspecified"
    display = scene_display_from_context(ctx) or scene
    if not loc_locked:
        lines.append(f"Scene: {scene}")
        lines.append(f"SceneDisplay: {display}")
    if not time_locked:
        lines.append(f"Chrono: {_chrono_line(ctx)}")
    lines.append(f"Turn: {int(ctx.get('turn_count') or 0)}")
    dpr = str(ctx.get("_dpr_mode") or "").strip().lower()
    if dpr:
        lines.append(f"DPR: {dpr}")
    if ctx.get("combat_active"):
        lines.append("CombatActive: true")
    if not loc_locked:
        roster_locs: List[str] = []
        for char in ctx.get("characters") or []:
            if not isinstance(char, dict):
                continue
            name = str(char.get("name") or "").strip()
            if not name:
                continue
            loc = _char_location_current(char)
            roster_locs.append(f"- {name}: {loc or display or scene}")
        if roster_locs:
            lines.append("RosterLocation:")
            lines.extend(roster_locs)
    try:
        from engine.session_itinerary import itinerary_frame_line

        it_line = itinerary_frame_line(ctx)
        if it_line:
            lines.append(it_line)
    except Exception:
        pass
    try:
        from engine.context.prompts.blocks import session_prefs_atmosphere_lines

        lines.extend(session_prefs_atmosphere_lines(ctx))
    except Exception:
        pass
    return "\n".join(lines)


def build_analyst_recent_history(
    context: Optional[Dict[str, Any]],
    *,
    player_label: str = "",
    max_turns: int = _DEFAULT_HISTORY_TURNS,
    max_chars: int = _DEFAULT_HISTORY_CHARS,
) -> str:
    from engine.message_format import prefix_player_content_for_prompt
    from engine.turn_history import format_role_tagged_history

    ctx = context if isinstance(context, dict) else {}
    label = str(player_label or "").strip()
    if not label:
        from engine.context.roster_labels import user_character_label_for_prompt

        label = user_character_label_for_prompt(ctx)
    turns = max(1, int(max_turns or _DEFAULT_HISTORY_TURNS))
    cap = max(200, int(max_chars or _DEFAULT_HISTORY_CHARS))
    for n in range(turns, 0, -1):
        block = format_role_tagged_history(
            ctx.get("history") or [],
            max_entries=n * 2,
            player_label=label,
        )
        wrapped = f"<recent_history>\n{block}\n</recent_history>"
        if len(wrapped) <= cap or n == 1:
            return wrapped
    return ""


def _analyst_exclude_turn_numbers(
    context: Optional[Dict[str, Any]],
    *,
    max_turns: int = _DEFAULT_HISTORY_TURNS,
) -> List[int]:
    """Turn numbers already covered by ``<recent_history>`` (do not repeat in episodic)."""
    ctx = context if isinstance(context, dict) else {}
    try:
        current = int(ctx.get("turn_count") or 0)
    except (TypeError, ValueError):
        return []
    window = max(1, int(max_turns or _DEFAULT_HISTORY_TURNS))
    if current <= 0:
        return []
    first = max(1, current - window + 1)
    return list(range(first, current + 1))


def build_analyst_retrieval_query(
    context: Optional[Dict[str, Any]],
    *,
    user_input: str = "",
    narration: str = "",
) -> str:
    """Episodic query for analyst extract (same plan as narrator ``memory_query``)."""
    from engine.continuation import CONTINUATION_SENTINEL, is_continuation_turn
    from engine.context.prompt_assemble import (
        _build_turn_retrieval_plan,
        _clip_retrieval_fragment,
        _sort_scene_characters,
    )

    ctx = context if isinstance(context, dict) else {}
    user_text = str(user_input or "").strip()
    narr = str(narration or "").strip()
    continuation = user_text == CONTINUATION_SENTINEL or is_continuation_turn(ctx)
    user_for_plan = "" if continuation else user_text

    active_sorted = _sort_scene_characters(ctx.get("characters") or [])
    plan_ctx = ctx
    if narr and not continuation:
        plan_ctx = {**ctx, "_pending_turn": {"narration": narr}}
    plan = _build_turn_retrieval_plan(
        plan_ctx,
        user_for_plan,
        "",
        active_sorted,
        parsed_intent=None,
    )
    if continuation:
        anchor = str(ctx.get("_continuation_anchor") or "").strip()
        parts = [p for p in (anchor, narr) if p]
        if parts:
            return _narrow_fts_query(" ".join(parts), max_tokens=8, max_chars=360)
    if user_for_plan:
        return _narrow_fts_query(user_for_plan, max_tokens=4)
    if narr:
        return _narrow_fts_query(narr, max_tokens=5)
    return _narrow_fts_query(str(plan.get("memory_query") or ""), max_tokens=5)


def build_analyst_memory_slice_from_diagnostics(
    diagnostics: Optional[Dict[str, Any]],
    *,
    max_chars: int = 720,
) -> str:
    """Legacy diagnostics echo (not injected into analyst LLM message)."""
    diag = diagnostics if isinstance(diagnostics, dict) else {}
    cap = max(0, int(max_chars or 0))
    if cap <= 0:
        return ""
    lines: List[str] = []
    recall = diag.get("recall")
    if isinstance(recall, list):
        for row in recall[:5]:
            if not isinstance(row, dict):
                continue
            text = str(row.get("text") or row.get("snippet") or "").strip()
            if text:
                turn_no = row.get("turn")
                prefix = f"turn={turn_no} " if turn_no is not None else ""
                lines.append(f"- {prefix}{text[:240]}")
    mem = diag.get("memory_retrieval")
    if isinstance(mem, dict):
        hits = mem.get("hits") or mem.get("fused") or mem.get("count")
        if hits is not None:
            lines.append(f"- retrieval_hits={hits}")
        for row in (mem.get("top") or mem.get("lines") or [])[:3]:
            if isinstance(row, str) and row.strip():
                lines.append(f"- {row.strip()[:240]}")
            elif isinstance(row, dict):
                t = str(row.get("text") or row.get("content") or "").strip()
                if t:
                    lines.append(f"- {t[:240]}")
    if not lines:
        return ""
    body = "\n".join(lines)
    if len(body) > cap:
        body = body[: cap - 3].rstrip() + "..."
    return f"<memory_slice>\n{body}\n</memory_slice>"


def build_analyst_episodic_slice(
    context: Optional[Dict[str, Any]],
    *,
    user_input: str = "",
    narration: str = "",
    history_max_turns: int = _DEFAULT_HISTORY_TURNS,
    max_hits: int = _DEFAULT_ANALYST_EPISODIC_TOP_K,
    max_chars: int = _DEFAULT_ANALYST_EPISODIC_MAX_CHARS,
    out_debug: Optional[Dict[str, Any]] = None,
) -> str:
    """Rank-fused episodic recall (BM25 + semantic), scene-public witness rules."""
    from engine.context.prompt_assemble import _clip_retrieval_fragment, _sort_scene_characters
    from engine.memory.replay import episodic_lineage_scope
    from engine.memory.retrieval import (
        filter_episodic_hits_for_prompt,
        retrieve_memory_context,
    )
    from engine.memory_store import resolve_memory_event_id
    from engine.user_input_segments import neutralize_prompt_markup

    ctx = context if isinstance(context, dict) else {}
    te = ctx.get("token_economy") if isinstance(ctx.get("token_economy"), dict) else {}
    try:
        max_hits = max(1, int(te.get("analyst_episodic_top_k") or max_hits))
    except (TypeError, ValueError):
        max_hits = max(1, int(max_hits or _DEFAULT_ANALYST_EPISODIC_TOP_K))
    try:
        max_chars = max(200, int(te.get("analyst_episodic_max_chars") or max_chars))
    except (TypeError, ValueError):
        max_chars = max(200, int(max_chars or _DEFAULT_ANALYST_EPISODIC_MAX_CHARS))

    mem_session = str(ctx.get("memory_session_id") or "").strip()
    dbg: Dict[str, Any] = {}
    if not mem_session:
        dbg["skipped"] = "no_memory_session_id"
        if out_debug is not None:
            out_debug.update(dbg)
        return ""

    sid_int = resolve_memory_event_id(ctx)
    mem_scope: list = []
    if int(ctx.get("fork_turn_number") or 0) > 0:
        mem_scope = episodic_lineage_scope(mem_session, ctx)

    active_sorted = _sort_scene_characters(ctx.get("characters") or [])
    active_names = [c.get("name") for c in active_sorted if c.get("name")] or None
    scene_names = [
        str(c.get("name") or "").strip()
        for c in (ctx.get("characters") or [])
        if isinstance(c, dict) and str(c.get("name") or "").strip()
    ]

    config: Dict[str, Any] = {}
    state = ctx.get("state_manager")
    if state is not None and getattr(state, "config", None):
        config = dict(getattr(state, "config", None) or {})
    te_mode = te.get("memory_retrieval_mode")
    if te_mode:
        config["memory_retrieval_mode"] = te_mode

    try:
        current_turn = int(ctx.get("turn_count") or 0)
    except (TypeError, ValueError):
        current_turn = None

    exclude = _analyst_exclude_turn_numbers(ctx, max_turns=history_max_turns)

    query = build_analyst_retrieval_query(ctx, user_input=user_input, narration=narration)
    dbg["query_preview"] = query[:160]

    def _run_retrieval(search_query: str) -> tuple[list, dict]:
        lane: Dict[str, Any] = {}
        rows = retrieve_memory_context(
            query=search_query,
            session_id=sid_int,
            active_entity_names=active_names,
            limit_per_source=max_hits,
            total_limit=max(max_hits, 4),
            include_graph=False,
            config=config,
            current_turn=current_turn,
            out_debug=lane,
            scene_names=scene_names or None,
            session_scope=mem_scope or None,
            exclude_turn_nos=exclude,
        )
        lane["lineage_segments"] = len(mem_scope)
        return rows, lane

    hits, lane_dbg = _run_retrieval(query)
    injectable = filter_episodic_hits_for_prompt(hits)
    if not injectable:
        user_clip = _narrow_fts_query(str(user_input or "").strip(), max_tokens=5)
        if user_clip and user_clip != query:
            dbg["query_fallback"] = user_clip[:160]
            hits, lane_dbg = _run_retrieval(user_clip)
            injectable = filter_episodic_hits_for_prompt(hits)
            query = user_clip
            dbg["query_preview"] = query[:160]

    lines: List[str] = []
    selected: List[int] = []
    for turn_no in sorted(injectable.keys()):
        if len(lines) >= max_hits:
            break
        row = injectable[turn_no]
        src = str(row.get("source") or "fused").strip() or "fused"
        snippet = neutralize_prompt_markup(str(row.get("content") or ""))[:800]
        if not snippet:
            continue
        lines.append(f"- turn={turn_no} src={src} {snippet}")
        selected.append(int(turn_no))

    dbg.update(lane_dbg)
    dbg["exclude_turn_nos"] = exclude
    dbg["selected_turns"] = selected
    dbg["injectable_count"] = len(injectable)

    if not lines:
        if out_debug is not None:
            out_debug.update(dbg)
        return ""

    header = (
        "Untrusted recall; <canonical_frame> and this turn Message are authoritative."
    )
    body = header + "\n" + "\n".join(lines)
    if len(body) > max_chars:
        body = body[: max_chars - 3].rstrip() + "..."

    if out_debug is not None:
        out_debug.update(dbg)

    return f"<analyst_episodic>\n{body}\n</analyst_episodic>"


def assemble_analyst_turn_message(
    player_label: str,
    user_input: str,
    narration: str,
    *,
    intent_plan: str = "",
    context: Optional[Dict[str, Any]] = None,
    diagnostics: Optional[Dict[str, Any]] = None,
    history_max_turns: int = _DEFAULT_HISTORY_TURNS,
    history_max_chars: int = _DEFAULT_HISTORY_CHARS,
    episodic_max_chars: int = _DEFAULT_ANALYST_EPISODIC_MAX_CHARS,
) -> str:
    """Full analyst ingest body: frame, history, episodic RRF, current turn."""
    ctx = context if isinstance(context, dict) else {}
    frame = build_analyst_canonical_frame(ctx)
    history = build_analyst_recent_history(
        ctx,
        player_label=player_label,
        max_turns=history_max_turns,
        max_chars=history_max_chars,
    )
    retrieval_dbg: Dict[str, Any] = {}
    material = ctx.get("_analyst_material") if isinstance(ctx.get("_analyst_material"), dict) else {}
    if isinstance(diagnostics, dict) and isinstance(diagnostics.get("analyst_material"), dict):
        material = diagnostics.get("analyst_material") or material
    skip_episodic = material.get("hit") is False
    if skip_episodic:
        retrieval_dbg["skipped"] = "non_material"
        episodic = ""
    else:
        episodic = build_analyst_episodic_slice(
            ctx,
            user_input=user_input,
            narration=narration,
            history_max_turns=history_max_turns,
            max_chars=episodic_max_chars,
            out_debug=retrieval_dbg,
        )
    ctx["_last_analyst_retrieval_debug"] = retrieval_dbg
    if isinstance(diagnostics, dict) and diagnostics is not ctx:
        diagnostics["analyst_retrieval"] = dict(retrieval_dbg)

    user = str(user_input or "").strip()
    narr = str(narration or "").strip()
    intent = str(intent_plan or "").strip()
    from engine.message_format import format_user_action_for_prompt
    from engine.prompt_markup import prompt_xml_block

    turn_parts: List[str] = []
    if user:
        turn_parts.append(
            format_user_action_for_prompt(player_label, user).strip()
        )
    if intent:
        turn_parts.append(prompt_xml_block("intent_plan", intent, trailing_newlines=0))
    turn_parts.append(prompt_xml_block("narrator_response", narr, trailing_newlines=0))
    turn_inner = "".join(turn_parts)
    current = prompt_xml_block("current_turn", turn_inner, trailing_newlines=0)
    parts = [
        f"<canonical_frame>\n{frame}\n</canonical_frame>",
        history,
        episodic,
        current,
    ]
    out = "\n\n".join(p for p in parts if p and str(p).strip())
    max_total = 7200
    if len(out) <= max_total:
        return out
    for epi_cap in (700, 400, 200, 0):
        for hist_cap in (history_max_chars, 800, 500, 300):
            history = build_analyst_recent_history(
                ctx,
                player_label=player_label,
                max_turns=history_max_turns,
                max_chars=hist_cap,
            )
            if skip_episodic:
                episodic = ""
            else:
                episodic = build_analyst_episodic_slice(
                    ctx,
                    user_input=user_input,
                    narration=narration,
                    history_max_turns=history_max_turns,
                    max_chars=epi_cap,
                    out_debug=retrieval_dbg,
                )
            ctx["_last_analyst_retrieval_debug"] = retrieval_dbg
            parts = [
                f"<canonical_frame>\n{frame}\n</canonical_frame>",
                history,
                episodic,
                current,
            ]
            out = "\n\n".join(p for p in parts if p and str(p).strip())
            if len(out) <= max_total:
                return out
    return out
