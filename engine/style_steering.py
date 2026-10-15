"""Narration style steering from /good and /bad.

The narrator sees summarizer bullets (``prefer``) plus raw liked pairs.
Disliked rows are input to the summarizer only, not pasted as raw excerpts.
"""

from __future__ import annotations

import json
import logging
import re
import threading
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

DEFAULT_REFRESH_THRESHOLD = 3
MAX_PREFER_BULLETS = 4
MAX_BULLET_CHARS = 160
USER_EXEMPLAR_CHARS = 200
NARRATION_EXEMPLAR_CHARS = 420
SUMMARIZER_ROW_CAP = 8
_OOC_INLINE_RE = re.compile(r"\(OOC:[^)]*\)", re.IGNORECASE)

_SHORT_SENT = re.compile(r"[^.!?]+[.!?]")

_refresh_lock = threading.Lock()
_refresh_running = False

PREFER_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "prefer": {
            "type": "array",
            "items": {"type": "string"},
            "maxItems": MAX_PREFER_BULLETS,
        }
    },
    "required": ["prefer"],
}

SUMMARIZER_SYSTEM = """You write a short style cheat-sheet for a narrator.
Read liked and disliked samples. Infer what the player wants.
Output JSON only: {"prefer": ["...", "..."]}.
Rules:
- Up to four short bullets. Mix what to do and what to skip if dislikes are clear.
- No plot recap. No character names from the samples.
- Plain language. Cadence, dialogue, and staging only.
"""


def refresh_threshold(context: Optional[dict]) -> int:
    sp = (context or {}).get("session_prefs") if isinstance(context, dict) else {}
    if not isinstance(sp, dict):
        sp = {}
    try:
        n = int(sp.get("style_steering_refresh_threshold") or DEFAULT_REFRESH_THRESHOLD)
    except (TypeError, ValueError):
        n = DEFAULT_REFRESH_THRESHOLD
    return max(1, min(10, n))


def steering_enabled(context: Optional[dict]) -> bool:
    sp = (context or {}).get("session_prefs") if isinstance(context, dict) else {}
    if not isinstance(sp, dict):
        return True
    if "style_steering_enabled" not in sp:
        return True
    return bool(sp.get("style_steering_enabled"))


def inherit_world_defaults(context: Optional[dict]) -> bool:
    sp = (context or {}).get("session_prefs") if isinstance(context, dict) else {}
    if not isinstance(sp, dict) or "inherit_world_style_steering" not in sp:
        return True
    return bool(sp.get("inherit_world_style_steering"))


def world_name_from_context(context: Optional[dict]) -> str:
    ctx = context or {}
    sm = ctx.get("state_manager")
    name = getattr(sm, "world_name", None) if sm is not None else None
    if isinstance(name, str) and name.strip():
        return name.strip()
    return str(ctx.get("world") or ctx.get("world_name") or "").strip()


def sanitize_prefer_bullets(raw: Any) -> List[str]:
    """Normalize summarizer bullets (trim, dedupe, cap count and length)."""
    if isinstance(raw, str):
        items = [raw]
    elif isinstance(raw, list):
        items = raw
    else:
        items = []
    out: List[str] = []
    for item in items:
        text = " ".join(str(item or "").split()).strip().lstrip("-•").strip()
        if not text:
            continue
        if len(text) > MAX_BULLET_CHARS:
            text = text[: MAX_BULLET_CHARS - 1].rstrip() + "…"
        if text not in out:
            out.append(text)
        if len(out) >= MAX_PREFER_BULLETS:
            break
    return out


def parse_summarizer_payload(raw: str) -> List[str]:
    blob = str(raw or "").strip()
    if blob.startswith("```"):
        blob = re.sub(r"^```(?:json)?\s*", "", blob)
        blob = re.sub(r"\s*```$", "", blob)
    try:
        data = json.loads(blob)
    except json.JSONDecodeError:
        start = blob.find("{")
        end = blob.rfind("}")
        if start < 0 or end <= start:
            return []
        try:
            data = json.loads(blob[start : end + 1])
        except json.JSONDecodeError:
            return []
    if not isinstance(data, dict):
        return []
    return sanitize_prefer_bullets(data.get("prefer"))


def _clip(text: str, limit: int) -> str:
    from engine.message_format import neutralize_prompt_markup

    cleaned = neutralize_prompt_markup(" ".join(str(text or "").split()).strip())
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[: limit - 1].rstrip() + "…"


def pick_exemplars(
    session_goods: List[dict],
    world_goods: List[dict],
    *,
    inherit: bool,
    limit: int,
) -> List[dict]:
    """Most recent liked pairs. Session rows win; world fills the rest."""
    cap = max(0, int(limit or 0))
    if cap <= 0:
        return []
    chosen: List[dict] = []
    seen: set[int] = set()

    def _take(rows: List[dict]) -> None:
        for row in rows or []:
            if len(chosen) >= cap:
                return
            if not isinstance(row, dict):
                continue
            rid = int(row.get("id") or 0)
            if rid and rid in seen:
                continue
            user = _clip(row.get("user_input") or "", USER_EXEMPLAR_CHARS)
            narr = _clip(row.get("narration_excerpt") or "", NARRATION_EXEMPLAR_CHARS)
            if not narr:
                continue
            if rid:
                seen.add(rid)
            chosen.append({"user_input": user, "narration": narr})

    _take(session_goods)
    if inherit and len(chosen) < cap:
        _take(world_goods)
    return chosen


def bad_corpus_hints(rows: List[dict]) -> List[str]:
    """Short signals for the summarizer only (not shown to the narrator)."""
    hints: List[str] = []
    short_runs = 0
    for row in rows or []:
        text = str((row or {}).get("narration_excerpt") or "")
        sentences = [s.strip() for s in _SHORT_SENT.findall(text)]
        streak = 0
        for sent in sentences:
            words = sent.split()
            if 0 < len(words) <= 8:
                streak += 1
                if streak >= 3:
                    short_runs += 1
                    break
            else:
                streak = 0
    if short_runs:
        hints.append(
            f"{short_runs} disliked sample(s) use several very short sentences in a row."
        )
    return hints


def _exemplar_narration_for_prompt(narration: str) -> str:
    """Liked-turn narration as marker JSON (never raw screenplay) for the narrator."""
    from engine.turn_history import history_narration_as_output_shape

    text = _OOC_INLINE_RE.sub("", str(narration or ""))
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        return ""
    shaped = history_narration_as_output_shape(text)
    if len(shaped) > NARRATION_EXEMPLAR_CHARS:
        return shaped[: NARRATION_EXEMPLAR_CHARS - 1].rstrip() + "…"
    return shaped


def build_style_steering_block(
    context: Optional[dict],
    *,
    prefer: Optional[List[str]] = None,
    exemplars: Optional[List[dict]] = None,
) -> str:
    """Narrator block: affirmative bullets plus raw liked pairs. Never /bad text."""
    if not steering_enabled(context):
        return ""
    ctx = context if isinstance(context, dict) else {}
    cache = ctx.get("style_steering_cache") if isinstance(ctx.get("style_steering_cache"), dict) else {}
    bullets = sanitize_prefer_bullets(prefer if prefer is not None else cache.get("prefer"))
    pairs = exemplars
    if pairs is None:
        pairs = _load_exemplars(ctx, limit=2 if bullets else 1)
    if not bullets and not pairs:
        return ""
    lines = ["<style_steering>"]
    if bullets:
        lines.append("WRITE LIKE (from this player's feedback):")
        for bullet in bullets:
            lines.append(f"- {bullet}")
        lines.append("")
    if pairs:
        lines.append("EXAMPLES (cadence only; new scene; do not copy plot, names, or props):")
        for index, pair in enumerate(pairs, start=1):
            user = str(pair.get("user_input") or "").strip()
            narr = _exemplar_narration_for_prompt(str(pair.get("narration") or ""))
            if user:
                lines.append(f'[{index}] Player: "{user}"')
            else:
                lines.append(f"[{index}] Player: (unstated)")
            if narr:
                lines.append(f"    Reply: {narr}")
    lines.append("</style_steering>")
    return "\n".join(lines) + "\n\n"


def _load_exemplars(context: dict, *, limit: int) -> List[dict]:
    from engine.session_store import list_narration_feedback

    world = world_name_from_context(context)
    if not world:
        return []
    sid = str(context.get("session_id") or "").strip()
    inherit = inherit_world_defaults(context)
    session_rows = list_narration_feedback(
        world, session_id=sid, sentiment="good", scope="session", limit=4
    ) if sid else []
    world_rows = (
        list_narration_feedback(world, sentiment="good", scope="world", limit=4)
        if inherit
        else []
    )
    return pick_exemplars(session_rows, world_rows, inherit=inherit, limit=limit)


def _cache_floor(context: dict) -> int:
    cache = context.get("style_steering_cache")
    if not isinstance(cache, dict):
        return 0
    try:
        return int(cache.get("last_refresh_max_id") or 0)
    except (TypeError, ValueError):
        return 0


def pending_feedback_count(context: dict) -> int:
    from engine.session_store import count_narration_feedback_since

    world = world_name_from_context(context)
    if not world:
        return 0
    return count_narration_feedback_since(
        world,
        _cache_floor(context),
        session_id=str(context.get("session_id") or "").strip() or None,
        inherit_world=inherit_world_defaults(context),
    )


def note_feedback_recorded(context: dict, *, force: bool = False) -> Dict[str, Any]:
    """Update the queue flag after a new /good or /bad (or a forced refresh)."""
    pending = pending_feedback_count(context)
    threshold = refresh_threshold(context)
    queued = bool(force or pending >= threshold)
    if queued and steering_enabled(context):
        context["style_steering_refresh_queued"] = True
    return {"pending": pending, "threshold": threshold, "queued": queued and steering_enabled(context)}


def _feedback_rows_for_summarizer(context: dict) -> List[dict]:
    from engine.session_store import list_narration_feedback

    world = world_name_from_context(context)
    sid = str(context.get("session_id") or "").strip()
    inherit = inherit_world_defaults(context)
    scope = "both" if inherit else "session"
    if not sid and inherit:
        scope = "world"
    return list_narration_feedback(
        world,
        session_id=sid or None,
        scope=scope,
        limit=SUMMARIZER_ROW_CAP,
    )


def build_summarizer_user_prompt(rows: List[dict]) -> str:
    chunks: List[str] = []
    disliked = [r for r in rows if str(r.get("sentiment") or "") == "bad"]
    hints = bad_corpus_hints(disliked)
    if hints:
        chunks.append("SIGNALS (optional context from disliked samples):")
        chunks.extend(f"- {h}" for h in hints)
        chunks.append("")
    for row in rows:
        sentiment = "LIKED" if str(row.get("sentiment") or "") == "good" else "DISLIKED"
        note = _clip(row.get("note") or "", 180)
        user = _clip(row.get("user_input") or "", 180)
        narr = _clip(row.get("narration_excerpt") or "", 320)
        chunks.append(f"{sentiment}")
        if note:
            chunks.append(f"Note: {note}")
        if user:
            chunks.append(f"Player: {user}")
        if narr:
            chunks.append(f"Narration: {narr}")
        chunks.append("")
    chunks.append('Return JSON: {"prefer": ["bullet", "..."]} (max 4 strings)')
    return "\n".join(chunks).strip()


def run_style_steering_refresh(
    context: dict,
    ask_fn: Optional[Callable[..., Tuple[str, int, int, str]]] = None,
) -> Dict[str, Any]:
    """One summarizer call. Writes prefer bullets; leaves exemplars to Python."""
    from engine.session_store import narration_feedback_max_id

    if not isinstance(context, dict) or not steering_enabled(context):
        return {"status": "skipped"}
    rows = _feedback_rows_for_summarizer(context)
    if not rows:
        context["style_steering_refresh_queued"] = False
        return {"status": "empty"}
    prompt = build_summarizer_user_prompt(rows)
    caller = ask_fn or _default_ask
    try:
        content, _p, _c, status = caller(
            prompt,
            SUMMARIZER_SYSTEM,
            json_schema=PREFER_SCHEMA,
            max_tokens=384,
            temperature=0.2,
        )
    except Exception as ex:
        logger.warning("[style_steering] refresh failed: %s", ex)
        context["style_steering_refresh_queued"] = False
        return {"status": "error", "error": str(ex)}
    prefer = parse_summarizer_payload(content)
    if not prefer:
        context["style_steering_refresh_queued"] = False
        return {"status": "unparsed", "raw_status": status}
    world = world_name_from_context(context)
    sid = str(context.get("session_id") or "").strip() or None
    max_id = narration_feedback_max_id(
        world,
        session_id=sid,
        inherit_world=inherit_world_defaults(context),
    )
    context["style_steering_cache"] = {
        "feedback_fingerprint": f"{sid or 'world'}:{max_id}",
        "prefer": prefer,
        "refreshed_at": datetime.now().isoformat(timespec="seconds"),
        "last_refresh_max_id": max_id,
    }
    context["style_steering_refresh_queued"] = False
    return {"status": "ok", "prefer": prefer}


def _default_ask(prompt: str, system: str = "", **kwargs) -> Tuple[str, int, int, str]:
    from engine.llm_router import make_style_steering_ask_fn

    return make_style_steering_ask_fn()(prompt, system, **kwargs)


def schedule_style_steering_refresh(context: Optional[dict]) -> bool:
    """Background summarizer. Does not take the analyst worker lock."""
    global _refresh_running
    if not isinstance(context, dict):
        return False
    if not context.get("style_steering_refresh_queued"):
        return False
    if not steering_enabled(context):
        return False
    with _refresh_lock:
        if _refresh_running:
            return False
        _refresh_running = True

    def _worker() -> None:
        global _refresh_running
        try:
            run_style_steering_refresh(context)
        finally:
            with _refresh_lock:
                _refresh_running = False

    threading.Thread(target=_worker, name="style-steering", daemon=True).start()
    return True
