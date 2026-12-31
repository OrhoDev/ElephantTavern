"""Episodic memory, facts, and session recall lanes."""

import re
from typing import Any, Callable

from engine.continuation import is_continuation_turn
from engine.context.prompts.blocks import history_window_turn_numbers, strip_injectable_history_overlap
from engine.context.prompts.system import (
    _clamp_plain_text,
    _last_narrator_narration_string,
    _truncate_at_word_boundary,
)
from engine.message_format import neutralize_prompt_markup
from engine.turn_history import speech_tags_as_quotes
from engine.tuning import knob
from engine.memory.campaign_facts import (
    build_subject_query,
    clip_fact_text,
    facts_for_prompt,
    last_player_line as _last_player_line,
    names_in_text,
    packet_subjects_for_turn,
    resolve_fact_subjects,
    roster_names,
)

# Scenes found by meaning alone that keyword matches would crowd out: two through
# their notes, two as whole scenes. Reworded questions with the right scene in the
# prompt went from 25 to 58 of 85 at 114 turns, and from 7 to 14 of 20 at 1,000.
_MEANING_EXTRA = 4
# When memory is tight: the shortest useful quote, and the most settled facts may take.
_MIN_QUOTE_CHARS = 300
# Lasting facts from old turns, the closest first: about 15 lines, on top of the memory cap.
# A list of 5,000 inside the cap cost old scenes their room: 74 instead of 80 of 86 ordinary
# questions, for 32 instead of 30 of 46 about personal facts.
_LASTING_CHARS = 1500
_LASTING_SHARE = 0.15
# The best picks are said again right after the player's message. Further up they were often overlooked.
_NEEDED_FACTS = 2


def _fair_cap(lengths: list[int], room: int) -> int:
    """The longest any quote may be so that all of them fit. Short ones leave room."""
    left, cap = room, 0
    for count, length in zip(range(len(lengths), 0, -1), sorted(lengths)):
        cap = left // count
        if length > cap:
            return cap
        left -= length
    return max(lengths, default=0)


def assemble_memory_recall(
    *,
    context: dict,
    user_input: str,
    state: Any,
    active_sorted: list,
    retrieval_plan: dict,
    te: dict,
    waterfall: Any,
    turn_count: Any,
    pb_tick: Callable[[str], None],
) -> dict[str, Any]:
    mechanics_block = ""

    from engine.context.roster_labels import get_active_character

    user_char = get_active_character(context, context.get("user_character", ""))
    allowed_for_user = []
    if user_char:
        allowed_for_user = user_char.get("base_techniques", []) + user_char.get("state", {}).get("unlocked_techniques", [])

    _fact_scene_names = [
        str(c.get("name") or "").strip()
        for c in (context.get("characters") or [])
        if isinstance(c, dict) and str(c.get("name") or "").strip()
    ]
    _fact_last_narr = _last_narrator_narration_string(context.get("history") or [])
    _fact_pending = context.get("_pending_turn")
    if isinstance(_fact_pending, dict):
        _fact_pending_text = str(_fact_pending.get("narration") or "").strip()
        if _fact_pending_text:
            _fact_last_narr = _fact_pending_text
    _resolved_subjects = resolve_fact_subjects(
        user_input,
        _fact_last_narr,
        roster_names(getattr(state, "characters", None) or {}),
        _fact_scene_names,
        previous_player_line=_last_player_line(context.get("history") or []),
    )
    _cont = is_continuation_turn(user_input) or is_continuation_turn(context)
    # Non-continue turns always refresh sticky subjects (including clear-to-empty).
    # Continue keeps the last named beat via packet_subjects_for_turn remembered list.
    if not _cont:
        if _resolved_subjects:
            context["_named_packet_subjects"] = list(_resolved_subjects)
        else:
            context.pop("_named_packet_subjects", None)
    elif _resolved_subjects:
        context["_named_packet_subjects"] = list(_resolved_subjects)
    _fact_subjects = packet_subjects_for_turn(
        _resolved_subjects,
        context.get("_named_packet_subjects"),
        continuation=_cont,
    )
    # Continue with sticky cleared: soft-subjects from the beat we are
    # extending. Prefer off-scene names (fact packets are off-scene only).
    if _cont and not _fact_subjects and _fact_last_narr:
        _roster = roster_names(getattr(state, "characters", None) or {})
        _named_in_beat = names_in_text(_fact_last_narr, _roster)
        _scene_l = {n.lower() for n in _fact_scene_names}
        _offstage = [n for n in _named_in_beat if n.lower() not in _scene_l]
        _fact_subjects = _offstage or [
            n for n in _named_in_beat if n.lower() in _scene_l
        ]
        if _fact_subjects:
            context["_named_packet_subjects"] = list(_fact_subjects)
    _subject_line = "" if _cont else user_input
    _subject_query = build_subject_query(_subject_line, _fact_subjects)
    _fact_rows = facts_for_prompt(context, _subject_query, _fact_subjects)
    _fact_lines: list[str] = []
    for _fact in _fact_rows:
        _fact_text = clip_fact_text(str(_fact.get("text") or ""))
        if not _fact_text:
            continue
        _fact_lines.append(f"- {neutralize_prompt_markup(_fact_text)}")

    _mem_session = (context.get("memory_session_id") or "").strip()
    _mem_k = te.get("memory_top_k")
    _mem_k_i = int(_mem_k) if _mem_k is not None else 5

    # A branch owns only its post-fork events; without lineage it would read as a
    # session with no past. The save row's parent is enough when the context
    # lost fork_turn_number. Unforked saves get an empty scope.
    _mem_scope: list = []
    if _mem_session:
        from engine.memory.replay import episodic_retrieval_scope

        _mem_scope = episodic_retrieval_scope(_mem_session, context)

    _mem_hits: list = []
    _mem_broaden_dbg: dict = {}
    _injectable: dict = {}
    _mem_lane_dbg: dict = {}
    _mem_sid_int = None
    _scene_names: list[str] = []
    _lasting: list[dict] = []
    _picked: list[dict] | None = None
    _best_first: list[int] = []
    _hist_exclude: set = set()
    if _mem_session:
        from engine.memory.retrieval import (
            broaden_memory_query,
            filter_episodic_hits_for_prompt,
            merge_retrieval_windows,
            retrieve_memory_context,
        )
        from engine.memory_store import resolve_memory_event_id

        _mem_sid_int = resolve_memory_event_id(context)
        _active_names = [c.get("name") for c in active_sorted if c.get("name")] or None
        _scene_names = [
            str(c.get("name") or "").strip()
            for c in (context.get("characters") or [])
            if isinstance(c, dict) and str(c.get("name") or "").strip()
        ]
        _mem_query = retrieval_plan["memory_query"]
        _mem_cfg = dict(getattr(state, "config", None) or {})
        _te_mode = te.get("memory_retrieval_mode")
        if _te_mode:
            _mem_cfg["memory_retrieval_mode"] = _te_mode
        try:
            _mem_turn = int(turn_count) if turn_count is not None else None
        except (TypeError, ValueError):
            _mem_turn = None

        from engine.memory.note_fixes import corrections, forgotten_turns

        _hist_exclude = set(history_window_turn_numbers(context)) | forgotten_turns(_mem_sid_int, _mem_scope or None)
        _mem_total = max(_mem_k_i, 5)
        _primary = str(retrieval_plan.get("primary_query") or "").strip()
        _recent_q = str(_mem_query or "").strip()
        _recall_plan_q = str(retrieval_plan.get("recall_query") or "").strip()
        # Continuation strips the sentinel from primary; search recent prose /
        # subject names so the beat is not a blank retrieval turn.
        _bm25_current = _primary or _subject_query
        if _cont and not _bm25_current:
            _bm25_current = _recent_q or _recall_plan_q
        _semantic_current = _subject_query or _primary
        if _cont and not _semantic_current:
            _semantic_current = _subject_query or _recent_q or _recall_plan_q

        from engine.context.roster_labels import user_character_label_for_prompt
        from engine.witness_utils import (
            event_shared_with_absent,
            event_shared_with_present,
            told_in_confidence,
        )

        _player_label = str(user_character_label_for_prompt(context) or "").strip()

        def _player_remembers(row: dict) -> bool:
            seen_by = row.get("witnesses_json")
            return (
                event_shared_with_present(seen_by, _scene_names, player=_player_label)
                or event_shared_with_absent(
                    seen_by, _scene_names, player=_player_label, asked_about=_fact_subjects
                )
            ) and not told_in_confidence(row.get("content"), context)

        def _search_window(
            query: str,
            debug_out: dict,
            *,
            semantic_query: str | None = None,
            allow_embed: bool = True,
        ) -> list:
            if not query:
                return []
            return retrieve_memory_context(
                query=query,
                session_id=_mem_sid_int,
                active_entity_names=_active_names,
                limit_per_source=_mem_k_i,
                total_limit=_mem_total,
                include_graph=False,
                config=_mem_cfg,
                current_turn=_mem_turn,
                out_debug=debug_out,
                scene_names=_scene_names,
                session_scope=_mem_scope or None,
                exclude_turn_nos=_hist_exclude,
                allow_embed=allow_embed,
                semantic_query=semantic_query,
                context=context,
                also_allow=_player_remembers,
                meaning_extra=_MEANING_EXTRA if allow_embed else 0,
            )

        _current_dbg: dict = {}
        _recent_dbg: dict = {}
        _current_hits = _search_window(
            _bm25_current,
            _current_dbg,
            semantic_query=_semantic_current or _bm25_current,
            allow_embed=True,
        )
        _recent_hits = []
        if _recent_q and _recent_q != _bm25_current:
            _recent_hits = _search_window(_recent_q, _recent_dbg, allow_embed=False)

        def _injectable_rows(hits: list) -> list:
            by_turn = filter_episodic_hits_for_prompt(hits)
            rows = []
            seen: set[int] = set()
            for row in hits or []:
                if not isinstance(row, dict):
                    continue
                try:
                    turn_no = int(row.get("turn_number") or 0)
                except (TypeError, ValueError):
                    continue
                if turn_no <= 0 or turn_no not in by_turn or turn_no in seen:
                    continue
                seen.add(turn_no)
                rows.append(by_turn[turn_no])
            return rows

        _current_rows = _injectable_rows(_current_hits)
        _mem_hits = merge_retrieval_windows(
            _current_rows,
            _injectable_rows(_recent_hits),
            total_limit=max(_mem_total, len(_current_rows)),
        )
        _mem_lane_dbg.update(_current_dbg)
        _mem_lane_dbg["lineage_segments"] = len(_mem_scope)
        _mem_lane_dbg["windows"] = {
            "current": len(_current_hits),
            "recent": len(_recent_hits),
            "merged": len(_mem_hits),
            "current_query": (_bm25_current or _primary)[:160],
            "recent_query": _recent_q[:160],
        }

        _injectable = {
            int(row["turn_number"]): row
            for row in _mem_hits
            if int(row.get("turn_number") or 0) > 0
        }
        _used_query = _bm25_current or _primary or _recent_q
        _injectable = strip_injectable_history_overlap(_injectable, context)
        # Continue often matches only the history window (then strips to empty).
        # Broaden to roster/scene recall so older public turns can still inject.
        _should_broaden = (not _injectable) and (
            bool(te.get("memory_broaden_once")) or _cont
        )
        if _should_broaden:
            _broad_q = broaden_memory_query(retrieval_plan)
            if _cont and _recall_plan_q:
                _broad_q = _broad_q or _recall_plan_q
            if _broad_q and _broad_q not in {_primary, _recent_q, _bm25_current, _used_query}:
                _hit_count_before = len(_mem_hits)
                _second_dbg: dict = {}
                _second = _search_window(_broad_q, _second_dbg)
                _second_dbg["lineage_segments"] = len(_mem_scope)
                _second_injectable = filter_episodic_hits_for_prompt(_second)
                _second_injectable = strip_injectable_history_overlap(
                    _second_injectable, context
                )
                _mem_broaden_dbg = {
                    "broadened": True,
                    "broaden_reason": (
                        "continuation_empty" if _cont else "empty_after_filter"
                    ),
                    "query_preview_before": _used_query[:160],
                    "query_preview_after": str(_broad_q or "")[:160],
                    "hit_count_before": _hit_count_before,
                }
                _used_query = str(_broad_q or "").strip()
                if _second_injectable:
                    _injectable = _second_injectable
                    _mem_lane_dbg = _second_dbg
        from engine.director.promises import session_commitments_list
        from engine.memory.lasting_facts import CLOSE_NOTES, lasting_facts, pick_needed
        from engine.memory.retrieval_prompt import _filter_scene_public_rows, exclude_turn_numbers

        _lasting = exclude_turn_numbers(
            _filter_scene_public_rows(
                lasting_facts(
                    _mem_sid_int,
                    query=_semantic_current or _used_query,
                    people=[_player_label, *_scene_names, *_fact_subjects],
                    config=_mem_cfg,
                    session_scope=_mem_scope or None,
                    current_turn=_mem_turn,
                    close_notes=0 if _cont else CLOSE_NOTES,
                ),
                _scene_names,
                _player_remembers,
            ),
            _hist_exclude,
        )
        _picked = None if _cont or not knob("picks.on") else pick_needed(
            str(user_input or ""),
            _lasting,
            last_reply=_fact_last_narr or "",
            called_off=[row["what"] for row in session_commitments_list(context) if row["status"] == "dropped"],
        )
        _lasting = [row for row in _lasting if row["about"]] if _picked is None else _picked
        _best_first = [int(row["turn_number"]) for row in _injectable.values()]
        _mem_hits = [_injectable[t] for t in sorted(_injectable.keys())]

    def _turn_label(row: dict) -> str:
        """The turn, and who here missed it. The player may bring it up; they cannot."""
        from engine.witness_utils import absent_from_event, told_in_confidence

        notes = []
        missed = absent_from_event(row.get("witnesses_json"), _scene_names)
        if missed:
            notes.append(f"{', '.join(missed)} not present and has not heard this")
        if told_in_confidence(row.get("content"), context):
            notes.append("said in confidence, only to the person addressed")
        extra = f" ({'; '.join(notes)})" if notes else ""
        return f"- Turn {row['turn_number']}{extra}: "

    # (turn, line), most useful first
    _lasting_lines = [
        (
            int(row["turn_number"]),
            _turn_label(row)
            + neutralize_prompt_markup(row["fact"])
            + (" (Corrected by the player: this is the true version.)" if row.get("edited") else ""),
        )
        for row in _lasting
    ]
    _needed = [line for _turn, line in _lasting_lines[:_NEEDED_FACTS]] if _picked else []
    needed_block = (
        "<needed>\nFrom earlier in the story, and most likely what this message is about. Whoever here knows it "
        "says it plainly. If the message means something else, leave it.\n" + "\n".join(_needed) + "\n</needed>\n"
        if _needed else ""
    )
    if _injectable:
        try:
            _snippet_cap = int((te or {}).get("episodic_snippet_max_chars") or 1600)
        except (TypeError, ValueError):
            _snippet_cap = 1600
        _snippet_cap = max(220, _snippet_cap)
        from engine.memory.quote_scrub import excerpt_for_question, scrub_retrieved_quote

        _corrected = corrections(row.get("id") for row in _injectable.values())
        # (label, text, what to cut it around), oldest first
        _quotes: dict[int, tuple[str, str, str]] = {}
        for turn_no in sorted(_injectable.keys()):
            _about = f"{_used_query} {_injectable[turn_no].get('note') or ''}".strip()
            cleaned = scrub_retrieved_quote(
                speech_tags_as_quotes(_injectable[turn_no].get("content") or ""),
                context,
                _about,
            )
            if not cleaned:
                continue
            _fixes = _corrected.get(int(_injectable[turn_no].get("id") or 0))
            _label = _turn_label(_injectable[turn_no])
            if _fixes:
                _label += f"(Corrected by the player, and this wins over the quote: {neutralize_prompt_markup(' '.join(_fixes))}) "
            _quotes[turn_no] = (_label, cleaned, _about)

        def _quote_line(quote: tuple[str, str, str], cap: int) -> str:
            label, text, about = quote
            text = _truncate_at_word_boundary(excerpt_for_question(text, about, cap), cap)
            return label + neutralize_prompt_markup(text)
    else:
        _quotes = {}

    _facts_part = ""
    if _fact_lines:
        _facts_part = (
            "[FACTS]\n"
            "The name before the arrow is whose record the line is.\n"
            "Those lines are that person's public record for this beat. "
            "Do not invent extra named people, groups or factions, or relationship "
            "claims about them unless they already appear in [FACTS], <history>, or "
            "character cards already in this prompt.\n"
            + "\n".join(_fact_lines)
        )
    _known: list[str] = []
    _witness_block = ""
    if _mem_session:
        from engine.goal_moves import news_section
        from engine.ledger_view import known_facts_for_prompt
        from engine.storylines.telling import storylines_section
        from engine.world_events.recall import witnessed_section

        _known = [
            f"- {neutralize_prompt_markup(line)}"
            for line in known_facts_for_prompt(
                context, [*_fact_scene_names, *_fact_subjects], scene_names=_fact_scene_names
            )
        ]
        _witness_block = "\n".join(filter(None, (
            witnessed_section(context, _fact_scene_names), news_section(context), storylines_section(context, _fact_scene_names),
        )))

    def _closest_facts(room: int) -> list[tuple[int, str]]:
        kept: list[tuple[int, str]] = []
        room = min(room, _LASTING_CHARS)
        for turn_no, line in _lasting_lines:
            room -= len(line) + 1
            if room < 0:
                break
            kept.append((turn_no, line))
        return kept

    def _render_memory(cap: int | None) -> str:
        """The memory block in at most ``cap`` characters."""
        known, quotes = list(_known), dict(_quotes)
        parts = [_facts_part] if _facts_part else []
        if cap is not None:
            while len(known) > 1 and sum(len(line) + 1 for line in known) > int(cap * knob("facts.room")):
                known.pop()
        if known:
            parts.append(
                "[ESTABLISHED]\nWhat play has already settled about these people. "
                "It still holds; do not contradict it.\n" + "\n".join(known)
            )
        lasting = _closest_facts(_LASTING_CHARS if cap is None else int(cap * _LASTING_SHARE))
        if lasting:
            use = (
                "" if _picked is None else
                " The player's message touches on these. Someone here who knows one answers from it and "
                "says it plainly, in their own voice, instead of hinting, guessing, or asking for it again. "
                "A line marked not present or in confidence stays unknown to whoever the mark leaves out."
            )
            parts.append(
                "[LASTING]\nSaid or settled earlier, oldest first. It still holds unless a later line changes it."
                + use + "\n"
                + "\n".join(line for _turn, line in sorted(lasting, key=lambda item: item[0]))
            )
        if quotes:
            longest = _snippet_cap
            if cap is not None:
                # Shorter quotes before fewer scenes. Then the least relevant scene goes, not the newest.
                room = cap - len("\n".join([*parts, _witness_block])) - 60
                for turn_no in [*reversed(_best_first), None]:
                    labels = sum(len(label) + 1 for label, _text, _about in quotes.values())
                    lengths = [min(len(text), _snippet_cap) for _label, text, _about in quotes.values()]
                    fits = _fair_cap(lengths, room - labels)
                    if turn_no is None or len(quotes) < 2 or fits >= min(_MIN_QUOTE_CHARS, max(lengths)):
                        break
                    quotes.pop(turn_no, None)
                longest = min(_snippet_cap, max(_MIN_QUOTE_CHARS, fits))
            parts.append("[EPISODIC]\n" + "\n".join(_quote_line(q, longest) for q in quotes.values()))
        if _witness_block:
            parts.append(_witness_block)
        block = "<memory_context>\n" + "\n".join(parts) + "\n</memory_context>\n" if parts else ""
        return _clamp_plain_text(block, cap) if cap is not None and block.strip() else block

    _mem_char_cap = te.get("memory_context_max_chars")
    if _mem_char_cap is not None:
        _mem_char_cap = int(_mem_char_cap)
        _mem_char_cap += sum(len(line) + 1 for _turn, line in _closest_facts(int(_mem_char_cap * _LASTING_SHARE)))
    memory_block = _render_memory(_mem_char_cap)

    mech_proc_extra = ""
    mem_dbg = {
        "mode": _mem_lane_dbg.get("mode") or "rrf",
        "session_id": _mem_session,
        "query_preview": str(
            _subject_query
            or retrieval_plan.get("primary_query")
            or retrieval_plan.get("memory_query")
            or ""
        )[:160],
        "fact_count": len(_fact_lines),
        "fact_subjects": list(_fact_subjects),
        "facts": [
            {
                "kind": row.get("kind") or "",
                "score": row.get("score"),
                "snippet": str(row.get("text") or "").strip().replace("\n", " ")[:180],
            }
            for row in _fact_rows[:8]
            if str(row.get("text") or "").strip()
        ],
        "hit_count": len(_mem_hits),
        "bm25_candidates": int(_mem_lane_dbg.get("bm25_candidates") or 0),
        "semantic_candidates": int(_mem_lane_dbg.get("semantic_candidates") or 0),
        "fused_count": int(_mem_lane_dbg.get("fused_count") or 0),
        "bm25_hits": len(_mem_hits),
        "lasting": [
            {"note_id": row["note_id"], "turn_number": row["turn_number"], "text": row["fact"]}
            for row in _lasting[:12]
        ],
        "hits": [
            {
                "id": r.get("id"),
                "turn_number": r.get("turn_number"),
                "type": r.get("type"),
                "source": r.get("source"),
                "fusion_score": r.get("fusion_score"),
                "bm25_rank": r.get("bm25_rank"),
                "semantic_rank": r.get("semantic_rank"),
                "snippet": str(r.get("content") or "").strip().replace("\n", " ")[:180],
            }
            for r in _mem_hits[:12]
            if str(r.get("content") or "").strip()
        ],
    }
    if _mem_broaden_dbg:
        mem_dbg.update(_mem_broaden_dbg)
    context["_last_memory_retrieval_debug"] = mem_dbg
    if (mech_proc_extra or "").strip():
        mechanics_block = (mechanics_block or "").rstrip() + "\n\n" + mech_proc_extra.strip()

    # Donate unused memory budget into NCE before packing lore.
    if waterfall is not None:
        try:
            from engine.prompt_budget import reallocate_unused

            reallocate_unused(
                waterfall,
                nce_used=0,
                memory_used=len(memory_block or ""),
                favor="nce",
            )
            if waterfall.memory_budget > 0:
                te["memory_context_max_chars"] = int(waterfall.memory_budget)
            context["token_economy"] = te
            context["_last_waterfall_debug"] = waterfall.to_debug()
        except Exception as ex:
            context["_waterfall_realloc_error"] = str(ex)

    recall_block = ""
    recall_limit = int(te.get("recall_top_k") or 3)
    # Session recall: player line only, and only when episodic hits are empty.
    # History-window turns are dropped inside recall_hits_for_prompt.
    if _mem_session and recall_limit > 0 and len(_injectable) < 1:
        from engine.memory.retrieval import recall_hits_for_prompt
        # Look up on the prompts barrel so runtime's patch bridge still applies.
        from engine.context.prompts import search_session_turns

        _recall_skip = set(_injectable.keys()) | set(_hist_exclude)
        _recall_dbg: dict = {}
        _session_recall_q = (
            str(retrieval_plan.get("primary_query") or "").strip()
            or str(retrieval_plan.get("memory_query") or "").strip()
            or str(retrieval_plan.get("recall_query") or "").strip()
        )
        recall_hits = recall_hits_for_prompt(
            _mem_session,
            _session_recall_q,
            memory_session_id=_mem_sid_int,
            scene_names=_scene_names,
            session_scope=_mem_scope or None,
            injectable_turns=_recall_skip,
            limit=recall_limit,
            search_fn=search_session_turns,
            out_debug=_recall_dbg,
        )
        user_needle = re.sub(r"\s+", " ", str(user_input or "")).strip().lower()
        if is_continuation_turn(user_needle):
            user_needle = ""
        filtered_hits = []
        for row in recall_hits:
            snippet = str(row.get("snippet") or "").replace("\n", " ").strip()
            if not snippet:
                continue
            hay = re.sub(r"[\[\]]", "", snippet).lower()
            if (
                user_needle
                and len(user_needle) >= 20
                and user_needle[:80] in hay
            ):
                continue
            filtered_hits.append(row)
        recall_hits = filtered_hits

        context["_last_recall_debug"] = {
            "session_id": _mem_session,
            "query_preview": str(_session_recall_q or "")[:160],
            "hit_count": len(recall_hits),
            "hits": len(recall_hits),
            "witness_dropped": int(_recall_dbg.get("witness_dropped") or 0),
            "limit": recall_limit,
            "selected": [
                {
                    "turn_number": int(r.get("turn_no") or 0),
                    "snippet": str(r.get("snippet") or "").replace("\n", " ").strip()[:180],
                }
                for r in recall_hits
                if str(r.get("snippet") or "").strip()
            ],
        }
        if recall_hits:
            recall_lines = []
            for r in recall_hits:
                turn_no = int(r.get("turn_no") or 0)
                snippet = str(r.get("snippet") or "").replace("\n", " ").strip()
                if snippet:
                    recall_lines.append(
                        f"- Turn {turn_no}: {neutralize_prompt_markup(speech_tags_as_quotes(snippet)[:260])}"
                    )
            if recall_lines:
                recall_block = (
                    "<recall_context>\n[SESSION_RECALL]\n"
                    + "\n".join(recall_lines)
                    + "\n</recall_context>\n"
                )
            # Episodic may be empty after history strip; session recall still engaged.
            _mem_dbg = context.get("_last_memory_retrieval_debug")
            if isinstance(_mem_dbg, dict) and int(_mem_dbg.get("hit_count") or 0) < 1:
                _mem_dbg["hit_count"] = len(recall_hits)
                _mem_dbg["bm25_hits"] = len(recall_hits)
                _mem_dbg["recall_fallback"] = True
                _mem_dbg["hits"] = [
                    {
                        "turn_number": int(r.get("turn_no") or 0),
                        "source": "session_recall",
                        "snippet": str(r.get("snippet") or "")
                        .strip()
                        .replace("\n", " ")[:180],
                    }
                    for r in recall_hits[:12]
                    if str(r.get("snippet") or "").strip()
                ]
                context["_last_memory_retrieval_debug"] = _mem_dbg
    else:
        context["_last_recall_debug"] = {
            "session_id": _mem_session,
            "query_preview": str(
                retrieval_plan.get("primary_query")
                or retrieval_plan.get("memory_query")
                or ""
            )[:160],
            "hit_count": 0,
            "hits": 0,
            "limit": recall_limit,
            "selected": [],
            "skipped": True,
            "reason": (
                "no_session"
                if not _mem_session
                else ("recall_disabled" if recall_limit <= 0 else "episodic_sufficient")
            ),
        }

    pb_tick("memory_ms")

    return {
        "memory_block": memory_block,
        "render_memory": _render_memory,
        "needed_block": needed_block,
        "recall_block": recall_block,
        "mechanics_block": mechanics_block,
        "allowed_for_user": allowed_for_user,
        "te": te,
    }