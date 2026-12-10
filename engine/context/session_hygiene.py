"""Scan and reconcile live session RAM flags (not SQLite ESE replay)."""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

_EPHEMERAL_KEYS = (
    "_combat_technique_turn",
    "_parsed_intent",
    "_fast_path",
    "_turn_allowed_spawns",
)


def _turn_text_for_hygiene(
    context: Dict[str, Any],
    *,
    turn_log: Optional[List[Any]] = None,
    current_turn: Optional[Dict[str, str]] = None,
) -> Tuple[str, str]:
    if isinstance(current_turn, dict):
        user_in = str(current_turn.get("user_input") or "").strip()
        narr = str(current_turn.get("narration") or "").strip()
        if user_in or narr:
            return user_in, narr
    return _last_turn_player_and_narration(context, turn_log=turn_log)


def _last_turn_player_and_narration(
    context: Dict[str, Any],
    turn_log: Optional[List[Any]] = None,
) -> Tuple[str, str]:
    tl = turn_log if turn_log is not None else context.get("turn_log")
    if isinstance(tl, list) and tl:
        latest = tl[-1]
        if isinstance(latest, dict):
            user_in = str(latest.get("user_input") or "").strip()
            narr = str(
                latest.get("narration_text")
                or latest.get("narration")
                or ""
            ).strip()
            if not narr and isinstance(latest.get("panels"), list):
                parts: List[str] = []
                for p in latest["panels"]:
                    if not isinstance(p, dict):
                        continue
                    if p.get("type") == "narration":
                        parts.append(str(p.get("text") or ""))
                    elif p.get("type") == "dialogue":
                        sp = str(p.get("speaker") or "").strip()
                        tx = str(p.get("text") or "").strip()
                        if sp and tx:
                            parts.append(f"{sp}: {tx}")
                        elif tx:
                            parts.append(tx)
                narr = "\n".join(parts).strip()
            if user_in or narr:
                return user_in, narr

    hist = context.get("history")
    if isinstance(hist, list) and len(hist) >= 2:
        player = ""
        narrator = ""
        for entry in reversed(hist[-4:]):
            if not isinstance(entry, dict):
                continue
            role = str(entry.get("role") or "").lower()
            content = str(entry.get("content") or entry.get("text") or "").strip()
            if role in ("user", "player") and content and not player:
                player = content
            elif role in ("assistant", "narrator", "model") and content and not narrator:
                narrator = content
            if player and narrator:
                break
        return player, narrator
    return "", ""


def scan_simulation_hygiene(
    context: Dict[str, Any],
    *,
    turn_log: Optional[List[Any]] = None,
    current_turn: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    """Non-authoritative report of stale RAM simulation flags."""
    issues: List[Dict[str, str]] = []
    if not isinstance(context, dict):
        return {"issues": issues, "fixes_applied": []}

    if context.get("combat_active") and not context.get("_combat_manual"):
        user_in, narr = _turn_text_for_hygiene(
            context,
            turn_log=turn_log,
            current_turn=current_turn,
        )
        if user_in or narr:
            from engine.pipeline.dpr import turn_peaceful_for_combat_sync

            if turn_peaceful_for_combat_sync(
                user_input=user_in,
                narration=narr,
                is_combat_move=False,
                applied_ops=[],
                context=context,
            ):
                issues.append(
                    {
                        "code": "stuck_combat_active",
                        "detail": "combat_active true but last turn evidence is peaceful",
                    }
                )

    for key in _EPHEMERAL_KEYS:
        if key in context:
            issues.append({"code": "stale_ephemeral", "detail": key})

    return {"issues": issues, "fixes_applied": []}


def reconcile_simulation_hygiene(
    context: Dict[str, Any],
    *,
    apply: bool = True,
    turn_log: Optional[List[Any]] = None,
    current_turn: Optional[Dict[str, str]] = None,
    applied_ops: Optional[List[Dict[str, Any]]] = None,
    diagnostics: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Apply safe fixes to live context (combat flag + ephemeral keys only).

    An explicit ``applied_ops`` list is the committed extract from end-of-turn
    post-sync. Empty means the analyst was skipped or deferred, so sticky
    ``combat_active`` is held by ``sync_post_narration_combat`` until real ops
    exist. A non-empty peaceful extract may still clear the flag. When that
    write changes the flag and ``diagnostics`` is the pre-sync snapshot the
    client receives, the same helper mirrors ``diagnostics["dpr"]``.

    Omitting ``applied_ops`` is session load. No extract is in flight, so
    peaceful last-turn text may still clear a stuck flag.
    """
    report = scan_simulation_hygiene(
        context,
        turn_log=turn_log,
        current_turn=current_turn,
    )
    fixes: List[str] = []
    if not isinstance(context, dict) or not apply:
        report["fixes_applied"] = fixes
        return report

    user_in, narr = _turn_text_for_hygiene(
        context,
        turn_log=turn_log,
        current_turn=current_turn,
    )
    if context.get("combat_active") and (user_in or narr):
        before = bool(context.get("combat_active"))
        if applied_ops is None:
            from engine.pipeline.dpr import sync_combat_active_after_analyst

            sync_combat_active_after_analyst(
                context,
                [],
                user_input=user_in,
                narration=narr,
                is_combat_move=False,
            )
        else:
            from engine.pipeline.turn_post_sync import sync_post_narration_combat

            sync_post_narration_combat(
                context,
                applied_ops,
                user_input=user_in,
                narration=narr,
                is_combat_move=False,
                diagnostics=diagnostics,
            )
        if before and not context.get("combat_active"):
            fixes.append("cleared_combat_active")

    for key in _EPHEMERAL_KEYS:
        if key in context:
            context.pop(key, None)
            fixes.append(f"removed_{key}")

    report["fixes_applied"] = fixes
    report["issues"] = scan_simulation_hygiene(
        context,
        turn_log=turn_log,
        current_turn=current_turn,
    ).get("issues") or []
    return report
