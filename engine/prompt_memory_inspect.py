"""Measure raw short-term memory injected into narrator prompts (for tests and CLI compare)."""

from __future__ import annotations

import re
from typing import Any, Dict

_HISTORY_RE = re.compile(
    r"<history>\s*(.*?)\s*</history>",
    re.DOTALL | re.IGNORECASE,
)
_MEMORY_RE = re.compile(
    r"<memory_context>\s*(.*?)\s*</memory_context>",
    re.DOTALL | re.IGNORECASE,
)


def extract_tag_block(prompt: str, pattern: re.Pattern[str]) -> str:
    m = pattern.search(str(prompt or ""))
    return (m.group(1) or "").strip() if m else ""


_SHARE_TAGS = {
    "story": ("history",),
    "memory": ("memory_context", "recall", "story_objects", "story_people"),
    "turn": ("turn_frame",),
}


def prompt_shares(prompt: str) -> Dict[str, int]:
    """Characters per part of the story prompt. ``world`` is what no other part covers."""
    text = str(prompt or "")
    out: Dict[str, int] = {}
    for part, tags in _SHARE_TAGS.items():
        out[part] = sum(
            len(m.group(0)) for tag in tags for m in re.finditer(rf"<{tag}\b[^>]*>.*?</{tag}>", text, re.DOTALL)
        )
    out["world"] = max(0, len(text) - sum(out.values()))
    return out


def episodic_snippet_lengths(memory_block: str) -> list[int]:
    lines = [ln.strip() for ln in memory_block.splitlines() if ln.strip().startswith("- Turn")]
    out: list[int] = []
    for ln in lines:
        if ":" in ln:
            body = ln.split(":", 1)[1].strip()
            out.append(len(body))
    return out


def summarize_prompt_memory(context: dict, *, assembled_prompt: str = "") -> Dict[str, Any]:
    te = context.get("token_economy") if isinstance(context.get("token_economy"), dict) else {}
    hist_block = extract_tag_block(assembled_prompt, _HISTORY_RE)
    mem_block = extract_tag_block(assembled_prompt, _MEMORY_RE)
    mem_dbg = context.get("_last_memory_retrieval_debug") if isinstance(context.get("_last_memory_retrieval_debug"), dict) else {}
    pb_dbg = context.get("_last_prompt_budget_debug") if isinstance(context.get("_last_prompt_budget_debug"), dict) else {}
    pack = te.get("_context_pack") if isinstance(te.get("_context_pack"), dict) else {}
    hist_rows = len(context.get("history") or [])
    try:
        max_rows = int(context.get("max_his_size") or 0)
    except (TypeError, ValueError):
        max_rows = 0
    snippet_lens = episodic_snippet_lengths(mem_block)
    return {
        "max_his_size_rows": max_rows,
        "history_rows_in_context": hist_rows,
        "history_block_chars": len(hist_block),
        "history_truncated_by_cap": bool(pb_dbg.get("truncated")),
        "memory_block_chars": len(mem_block),
        "memory_hit_count": int(mem_dbg.get("hit_count") or 0),
        "episodic_snippet_max_chars": int(te.get("episodic_snippet_max_chars") or 0),
        "episodic_snippet_lengths": snippet_lens,
        "episodic_snippet_max_seen": max(snippet_lens) if snippet_lens else 0,
        "prompt_total_max_chars": int(te.get("prompt_total_max_chars") or pb_dbg.get("cap") or 0),
        "assembled_user_chars": len(assembled_prompt or ""),
        "context_pack_window": pack.get("window_tokens"),
        "context_pack_history_turns": pack.get("history_turns"),
    }


def attach_prompt_memory_debug(context: dict, *, assembled_prompt: str) -> None:
    if not isinstance(context, dict):
        return
    context["_last_prompt_memory_debug"] = summarize_prompt_memory(
        context, assembled_prompt=assembled_prompt
    )


def apply_legacy_memory_caps(context: dict) -> None:
    """Simulate pre-fix caps for A/B comparison (tests and CLI only)."""
    if not isinstance(context, dict):
        return
    te = dict(context.get("token_economy") or {})
    try:
        turns = int(te.get("max_history_turns") or 10)
    except (TypeError, ValueError):
        turns = 10
    context["max_his_size"] = turns
    hist = context.get("history")
    if isinstance(hist, list) and len(hist) > turns:
        context["history"] = hist[-turns:]
    te["episodic_snippet_max_chars"] = 220
    te["_legacy_memory_sim"] = True
    context["token_economy"] = te
