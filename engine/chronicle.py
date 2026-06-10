"""Session chronicle summaries via the summarizer routing task."""

from __future__ import annotations

from typing import Any, Dict, List, Optional


def _recent_turn_excerpt(turn_log: List[Dict[str, Any]], *, max_turns: int = 12) -> str:
    lines: List[str] = []
    for entry in (turn_log or [])[-max_turns:]:
        if not isinstance(entry, dict):
            continue
        turn_no = entry.get("turn")
        user = str(entry.get("user_input") or "").strip()
        if user:
            lines.append(f"Turn {turn_no} - Player: {user[:400]}")
        panels = entry.get("panels") if isinstance(entry.get("panels"), list) else []
        for p in panels:
            if not isinstance(p, dict):
                continue
            if p.get("type") == "narration":
                text = str(p.get("text") or "").strip()
                if text:
                    lines.append(f"Turn {turn_no} - Narrator: {text[:600]}")
                    break
    return "\n".join(lines).strip()


def maybe_refresh_chronicle(
    context: Dict[str, Any],
    turn_log: Optional[List[Dict[str, Any]]] = None,
    *,
    force: bool = False,
) -> Optional[str]:
    """
    Append a short chronicle memo using the summarizer task.
    Stores result on context['session_chronicle']; returns new text or None.
    """
    if not isinstance(context, dict):
        return None
    turns = turn_log if turn_log is not None else []
    turn_count = int(context.get("turn_count") or 0)
    if turn_count < 2 and not force:
        return None
    if not force and turn_count % 5 != 0:
        return context.get("session_chronicle")

    excerpt = _recent_turn_excerpt(turns)
    if not excerpt:
        return context.get("session_chronicle")

    scene = str(context.get("scene") or "").strip()
    prior = str(context.get("session_chronicle") or "").strip()
    system = (
        "You write concise campaign chronicles for a tabletop RPG engine. "
        "Return plain prose only - no markdown, no bullet lists."
    )
    prompt = f"""Scene: {scene or 'unknown'}
Turn count: {turn_count}

Prior chronicle:
{prior or '(none yet)'}

Recent play:
{excerpt[:6000]}

Write 2-4 sentences summarizing what changed in the story. Merge with the prior chronicle when useful."""

    try:
        from engine.llm_router import ask_sync

        content, _, _, _ = ask_sync(
            "summarizer",
            prompt,
            system=system,
            max_tokens=220,
            temperature=0.3,
        )
        summary = str(content or "").strip()
        if not summary or summary.startswith("["):
            return context.get("session_chronicle")
        context["session_chronicle"] = summary[:4000]
        return context["session_chronicle"]
    except Exception:
        return context.get("session_chronicle")
