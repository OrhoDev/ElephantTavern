"""Waterfall token budget for `build_prompt` (tiered char budget; see architecture docs)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Tuple

# Accurate token estimation - tiktoken when available, char-count fallback.
try:
    import tiktoken as _tiktoken
    _enc = _tiktoken.get_encoding("cl100k_base")
    _has_tiktoken = True
except Exception:
    _enc = None
    _has_tiktoken = False


def estimate_tokens(text: str | None) -> int:
    """Return approximate token count. Uses tiktoken (cl100k_base) when
    available; otherwise falls back to len(text) // 4."""
    if not isinstance(text, str) or not text:
        return 0
    if _has_tiktoken and _enc is not None:
        return len(_enc.encode(text, disallowed_special=()))
    return max(1, len(text) // 4)


def _estimate(text: str | None) -> int:
    """Character count used for internal waterfall budget allocation."""
    return len(text) if isinstance(text, str) else 0


def chars_to_tokens(chars: int | None) -> int | None:
    """Convert a char-denominated waterfall budget to the NCE's token units.

    Waterfall lanes are measured in characters; NCE chunks carry `len // 4`
    token estimates. Handing a lane's char budget straight to NCE would let it
    pack roughly four times its share.
    """
    if chars is None:
        return None
    return max(1, int(chars) // 4)


_HARD_CAP_MARKER = "\n[... lower-priority context omitted by hard prompt cap ...]\n"

# Lower number = keep first. History is last because Python owns simulation state.
_BLOCK_PRIORITY = {
    "<context_manifest>": 1,
    "<canon>": 2,
    "[1] STATIC WORLD STATE": 2,
    "<offscene_relations>": 0,
    "[3] ACTIVE RELATIONS": 0,
    "<active_entities>": 0,
    "<logic_constraints>": 0,
    "<now>": 0,
    "<live_roster>": 0,
    "<session_snapshot>": 3,
    "<memory_context>": 4,
    "<referenced_entities>": 4,
    "<recall_context>": 4,
    "<immediate_lore>": 4,
    "<story_objects>": 4,
    "<story_people>": 4,
    "<starting_scenario>": 4,
    "<style_steering>": 6,
    "<history>": 9,
}

_BLOCK_MARKERS = (
    "<context_manifest>",
    "<canon>",
    "[1] STATIC WORLD STATE",
    "<offscene_relations>",
    "[3] ACTIVE RELATIONS",
    "<active_entities>",
    "<logic_constraints>",
    "<memory_context>",
    "<referenced_entities>",
    "<recall_context>",
    "<immediate_lore>",
    "<story_objects>",
    "<story_people>",
    "<starting_scenario>",
    "<style_steering>",
    "<now>",
    "<live_roster>",
    "<session_snapshot>",
    "<history>",
)


def _block_priority(marker: str) -> int:
    return _BLOCK_PRIORITY.get(marker, 6)


def _split_prefix_blocks(prefix: str) -> List[Tuple[int, str]]:
    """Split the pre-turn_frame prefix into tagged blocks without cutting tags."""
    text = str(prefix or "")
    if not text:
        return []
    hits: List[Tuple[int, str]] = []
    for marker in _BLOCK_MARKERS:
        at = text.find(marker)
        if at >= 0:
            hits.append((at, marker))
    hits.sort(key=lambda item: item[0])
    if not hits:
        return [(_block_priority(""), text)]
    blocks: List[Tuple[int, str]] = []
    if hits[0][0] > 0:
        head = text[: hits[0][0]]
        if head.strip():
            blocks.append((_block_priority(""), head))
    for i, (at, marker) in enumerate(hits):
        end = hits[i + 1][0] if i + 1 < len(hits) else len(text)
        chunk = text[at:end]
        if chunk:
            blocks.append((_block_priority(marker), chunk))
    return blocks


_BEAT_RE = re.compile(r"(?=<player_action>|<narrator_response>)")


def _newest_history(chunk: str, room: int) -> str:
    """The newest whole beats that fit, so a full prompt never loses the last scene."""
    body, close, rest = chunk.partition("</history>")
    opener = "<history>\n"
    rows = [r for r in _BEAT_RE.split(body)[1:] if r.strip()]
    room -= len(opener) + len(close) + len(rest)
    kept: List[str] = []
    for row in reversed(rows):
        if len(row) > room:
            break
        kept.insert(0, row)
        room -= len(row)
    # An answer without the line it answers reads as a new scene.
    if 1 < len(kept) < len(rows) and kept[0].startswith("<narrator_response>"):
        kept.pop(0)
    return opener + "".join(kept) + close + rest if kept else ""


def _pack_prefix_blocks(blocks: List[Tuple[int, str]], budget: int) -> str:
    """Keep highest-priority whole blocks that fit; never slice mid-tag.

    ``<history>`` is the exception: it gives up its oldest beats, not all of them.
    """
    if budget <= 0 or not blocks:
        return ""
    ranked = sorted(enumerate(blocks), key=lambda item: (item[1][0], item[0]))
    chosen: set[int] = set()
    used = 0
    for original_i, (_prio, chunk) in ranked:
        if used + len(chunk) > budget and chunk.startswith("<history>"):
            chunk = _newest_history(chunk, budget - used)
            if not chunk:
                continue
            blocks[original_i] = (_prio, chunk)
        extra = len(chunk)
        if used + extra <= budget:
            chosen.add(original_i)
            used += extra
    kept = [blocks[i][1] for i in range(len(blocks)) if i in chosen]
    packed = "".join(kept)
    if packed:
        return packed
    # Even the highest-priority block is larger than the budget: keep a newline-aligned,
    # re-closed prefix.
    _prio, first = ranked[0][1]
    names = _paired_tag_names(first)
    size = budget
    while size > 0:
        head = _cut_head(first, size)
        closers = _closers_for(_open_tag_stack(head, names), head)
        if len(head) + len(closers) <= budget:
            return head + closers
        size -= max(1, len(head) + len(closers) - budget)
    return ""


_TAG_RE = re.compile(r"<(/?)([A-Za-z_][\w.\-]*)[^<>]*>")


def _paired_tag_names(text: str) -> set[str]:
    """Tag names that are actually closed somewhere (ignores stray ``<br>``-style text)."""
    return {m.group(2) for m in _TAG_RE.finditer(text) if m.group(1)}


def _open_tag_stack(text: str, names: set[str]) -> List[str]:
    stack: List[str] = []
    for m in _TAG_RE.finditer(text):
        name = m.group(2)
        if name not in names or m.group(0).endswith("/>"):
            continue
        if not m.group(1):
            stack.append(name)
        elif name in stack:
            while stack and stack.pop() != name:
                pass
    return stack


def _unmatched_closers(text: str, names: set[str]) -> List[str]:
    """Closing tags in ``text`` whose opener lies before it, innermost first."""
    stack: List[str] = []
    out: List[str] = []
    for m in _TAG_RE.finditer(text):
        name = m.group(2)
        if name not in names or m.group(0).endswith("/>"):
            continue
        if not m.group(1):
            stack.append(name)
        elif name in stack:
            while stack and stack.pop() != name:
                pass
        else:
            out.append(name)
    return out


def _closers_for(stack: List[str], head: str) -> str:
    if not stack:
        return ""
    sep = "" if not head or head.endswith("\n") else "\n"
    return sep + "".join(f"</{name}>\n" for name in reversed(stack))


def _cut_head(text: str, size: int) -> str:
    """Prefix of at most ``size`` chars that never ends inside a tag; line-aligned when close."""
    if size <= 0:
        return ""
    head = text[:size]
    lt = head.rfind("<")
    if lt > head.rfind(">"):
        head = head[:lt]
    nl = head.rfind("\n")
    if nl >= 0 and nl >= len(head) // 2:
        head = head[: nl + 1]
    return head


def _cut_tail(text: str, size: int) -> str:
    """Suffix of at most ``size`` chars that never starts inside a tag; line-aligned when close."""
    if size <= 0:
        return ""
    tail = text[-size:]
    gt, lt = tail.find(">"), tail.find("<")
    if gt >= 0 and (lt < 0 or gt < lt) and len(tail) < len(text):
        tail = tail[gt + 1 :]
    nl = tail.find("\n")
    if 0 <= nl <= len(tail) // 2 and len(tail) < len(text):
        tail = tail[nl + 1 :]
    return tail


_FRAME_BLOCKS_DROPPED_FIRST = ("encounter", "voice_reference", "ensemble")


def narrator_user_char_cap(total_cap: int, system_prompt: str) -> int:
    """Character budget left for the narrator user message after the system prompt."""
    try:
        cap = int(total_cap)
    except (TypeError, ValueError):
        cap = 0
    remaining = cap - len(str(system_prompt or ""))
    return max(1, remaining) if cap > 0 else 0


def _strip_xml_block(text: str, name: str) -> str:
    open_tag = f"<{name}>"
    close_tag = f"</{name}>"
    start = text.find(open_tag)
    if start < 0:
        return text
    end = text.find(close_tag, start)
    if end < 0:
        return text
    end += len(close_tag)
    if end < len(text) and text[end] == "\n":
        end += 1
    return text[:start] + text[end:]


def _drop_low_priority_frame_blocks(text: str, cap: int) -> tuple[str, list]:
    """Drop whole turn-frame blocks before any character slice."""
    dropped: list = []
    for name in _FRAME_BLOCKS_DROPPED_FIRST:
        if len(text) <= cap:
            break
        frame_at = text.find("<turn_frame>")
        block_at = text.find(f"<{name}>")
        if frame_at < 0 or block_at < frame_at:
            continue
        nxt = _strip_xml_block(text, name)
        if nxt == text:
            continue
        text = nxt
        dropped.append(name)
    return text, dropped


def _without_unclosed_tag(text: str) -> str:
    """A cut that opens a tag and never closes it does not ship."""
    if text.rfind("<") > text.rfind(">"):
        return text[: text.rfind("<")]
    return text


def _split_critical_tail(critical_tail: str, cap: int, marker: str) -> str:
    """Head + marker + tail of the turn frame within ``cap``, with tags balanced across the cut."""
    names = _paired_tag_names(critical_tail)
    available = cap - len(marker)
    left = max(1, available * 3 // 4)
    right = max(0, available - left)
    while True:
        head = _cut_head(critical_tail, left)
        tail = _cut_tail(critical_tail, right)
        opened = _open_tag_stack(head, names)
        expected = list(reversed(_unmatched_closers(tail, names)))
        common = 0
        while common < min(len(opened), len(expected)) and opened[common] == expected[common]:
            common += 1
        closers = _closers_for(opened[common:], head)
        openers = "".join(f"<{name}>\n" for name in expected[common:])
        capped = head + closers + marker + openers + tail
        over = len(capped) - cap
        if over <= 0 or (left <= 0 and right <= 0):
            shipped = _without_unclosed_tag(capped if over <= 0 else marker[:cap])
            return shipped if len(shipped) <= cap else marker[:cap]
        cut_right = min(right, max(1, over // 4))
        right -= cut_right
        left = max(0, left - max(0, over - cut_right))


_TURN_FRAME_MARKER = "<turn_frame>"
# History grows every turn. The world head in front of it is the cacheable prefix.
# A prompt with no history block still splits at the turn frame.
_CACHE_SPLIT_MARKERS = ("<history>", _TURN_FRAME_MARKER)
_ANALYST_CACHE_SPLIT_MARKERS = ("Message:",)


def split_prompt_at_first_marker(
    full: str,
    markers: tuple[str, ...],
    *,
    default_marker: str = "",
) -> tuple[str, str, dict]:
    """Split ``full`` at the earliest marker. Missing markers leave the text volatile."""
    text = str(full or "")
    debug: Dict[str, Any] = {
        "marker": default_marker or (markers[0] if markers else ""),
        "found": False,
        "stable_chars": 0,
        "volatile_chars": len(text),
    }
    idx = -1
    used = ""
    for marker in markers:
        at = text.find(marker)
        if at >= 0 and (idx < 0 or at < idx):
            idx = at
            used = marker
    if idx < 0:
        return "", text, {**debug, "reason": "marker_missing"}
    stable = text[:idx]
    volatile = text[idx:]
    debug.update(
        found=True,
        marker=used,
        stable_chars=len(stable),
        volatile_chars=len(volatile),
        reason="ok",
    )
    return stable, volatile, debug


def split_narrator_prompt_at_turn_frame(full: str) -> tuple[str, str, dict]:
    """
    Split capped narrator user prompt into cacheable prefix and volatile tail.

    The tail starts at ``<history>`` when that block is present, so canon and
    identity-only cast cards stay a reusable prefix while the transcript,
    live roster (vitals / combat flags), clock, retrieval, and ``<turn_frame>``
    stay volatile. With no ``<history>``, the split falls back to
    ``<turn_frame>``. If neither marker is present, the entire string is
    volatile (prefix cache disabled).
    """
    return split_prompt_at_first_marker(
        full,
        _CACHE_SPLIT_MARKERS,
        default_marker="<history>",
    )


def split_task_prompt_for_prefix_cache(task: str, full: str) -> tuple[str, str, dict]:
    """Task-specific prefix split. Unknown tasks are fully volatile."""
    name = str(task or "").strip().lower()
    if name == "narrator":
        return split_narrator_prompt_at_turn_frame(full)
    if name == "analyst":
        return split_prompt_at_first_marker(
            full,
            _ANALYST_CACHE_SPLIT_MARKERS,
            default_marker="Message:",
        )
    text = str(full or "")
    return "", text, {
        "marker": "",
        "found": False,
        "stable_chars": 0,
        "volatile_chars": len(text),
        "reason": "task_not_cached",
    }


def hard_cap_prompt(
    prompt: str,
    max_chars: int,
    *,
    critical_tail_marker: str = "<turn_frame>",
    prefix_share: float = 0.35,
) -> Tuple[str, Dict[str, Any]]:
    """
    Enforce an exact character ceiling on the assembled narrator *user* message.

    The system prompt is a separate request field and is not counted here.
    When truncation is required, keep ``<turn_frame>`` and whole high-priority
    simulation blocks ([2] state, relations, active entities, logic constraints)
    ahead of ``<history>``. Cuts land on block boundaries so tags stay balanced.
    """
    text = str(prompt or "")
    try:
        cap = max(0, int(max_chars))
    except (TypeError, ValueError):
        cap = 0

    debug: Dict[str, Any] = {
        "cap_chars": cap,
        "original_chars": len(text),
        "final_chars": len(text),
        "truncated": False,
        "strategy": "none",
        "reason": "within_cap",
        "omitted_chars": 0,
    }
    if cap <= 0 or len(text) <= cap:
        return text, debug

    text, dropped_blocks = _drop_low_priority_frame_blocks(text, cap)
    if dropped_blocks:
        debug["dropped_frame_blocks"] = dropped_blocks
    if len(text) <= cap:
        debug.update(
            final_chars=len(text),
            truncated=True,
            strategy="drop_frame_blocks",
            reason="assembled_prompt_exceeded_cap",
            omitted_chars=debug["original_chars"] - len(text),
        )
        return text, debug

    marker = _HARD_CAP_MARKER
    if cap <= len(marker):
        capped = _without_unclosed_tag(text[-cap:] if cap else "")
        debug.update(
            final_chars=len(capped),
            truncated=True,
            strategy="critical_tail_only",
            reason="assembled_prompt_exceeded_cap",
            omitted_chars=len(text) - len(capped),
        )
        return capped, debug

    tail_at = text.find(critical_tail_marker)
    if tail_at < 0:
        tail_at = len(text)
    prefix = text[:tail_at]
    critical_tail = text[tail_at:]
    available = cap - len(marker)

    if len(critical_tail) >= available:
        capped = _split_critical_tail(critical_tail, cap, marker)
        strategy = "turn_frame_split"
    else:
        prefix_budget = available - len(critical_tail)
        prefix_kept = _pack_prefix_blocks(_split_prefix_blocks(prefix), prefix_budget)
        capped = prefix_kept + marker + critical_tail
        if len(capped) > cap:
            capped = _split_critical_tail(critical_tail, cap, marker)
        strategy = "prefix_and_turn_frame"
        _ = prefix_share  # retained for call-site compatibility

    debug.update(
        final_chars=len(capped),
        truncated=True,
        strategy=strategy,
        reason="assembled_prompt_exceeded_cap",
        omitted_chars=len(text) - len(capped),
    )
    return capped, debug


@dataclass
class WaterfallBudget:
    """Resolved per-turn budget. All values are character counts."""

    total_cap: int = 24000
    dialogue_reserved: int = 800
    technique_share: float = 0.15
    nce_share: float = 0.70
    memory_share: float = 0.30

    tier1_used: int = 0
    tier2_used: int = 0
    tier3_remainder: int = 0
    technique_budget: int = 0
    nce_budget: int = 0
    memory_budget: int = 0
    nce_realloc_from_memory: int = 0
    memory_realloc_from_nce: int = 0

    def to_debug(self) -> Dict[str, Any]:
        return {
            "total_cap": self.total_cap,
            "tier1_used": self.tier1_used,
            "tier2_dialogue_used": self.tier2_used,
            "tier3_remainder": self.tier3_remainder,
            "technique_budget": self.technique_budget,
            "nce_budget": self.nce_budget,
            "memory_budget": self.memory_budget,
            "nce_realloc_from_memory": self.nce_realloc_from_memory,
            "memory_realloc_from_nce": self.memory_realloc_from_nce,
            "shares": {
                "dialogue_reserved": self.dialogue_reserved,
                "technique_share": self.technique_share,
                "nce_share": self.nce_share,
                "memory_share": self.memory_share,
            },
        }


@dataclass
class WaterfallSettings:
    total_cap: int = 24000
    dialogue_reserved: int = 800
    technique_share: float = 0.15
    nce_share: float = 0.70
    memory_share: float = 0.30

    @classmethod
    def from_token_budget(cls, budget) -> "WaterfallSettings":
        """Build settings from a `TokenBudgetConfig` instance (or any object
        that exposes the matching attributes). Missing attrs fall back to
        dataclass defaults."""
        if budget is None:
            return cls()
        return cls(
            total_cap=int(getattr(budget, "prompt_total_max_chars", cls.total_cap)),
            dialogue_reserved=int(getattr(budget, "waterfall_dialogue_chars", cls.dialogue_reserved)),
            technique_share=float(getattr(budget, "waterfall_technique_share", cls.technique_share)),
            nce_share=float(getattr(budget, "waterfall_nce_share", cls.nce_share)),
            memory_share=float(getattr(budget, "waterfall_memory_share", cls.memory_share)),
        )


def measure_tier1(parts: Iterable[str | None]) -> int:
    """Sum char counts for the fixed-tier blocks. Anything `None` counts as 0."""
    return sum(_estimate(p) for p in parts)


def capped_history_text(
    history_lines: Iterable[str] | None,
    *,
    max_turns: int = 4,
    max_chars: int = 2000,
) -> str:
    """
    Slice of chat history used only for waterfall tier-1 sizing.

    Full history still flows into the narrator prompt; this cap stops long
    transcripts from starving NCE / memory budget during allocation.
    """
    raw = list(history_lines or [])
    if raw and isinstance(raw[0], dict):
        from engine.turn_history import history_lines_for_budget

        lines = history_lines_for_budget(raw)
    else:
        lines = [str(x) for x in raw if str(x).strip()]
    if not lines:
        return ""
    if max_turns > 0:
        lines = lines[-(max_turns * 2) :]
    text = "\n".join(lines)
    if max_chars > 0 and len(text) > max_chars:
        text = text[-max_chars:]
    return text


def measure_tier1_for_waterfall(
    parts: Iterable[str | None],
    history_lines: Iterable[str] | None,
    *,
    max_history_turns: int = 4,
    max_history_chars: int = 2000,
) -> int:
    """Tier-1 char count for waterfall allocation (history capped)."""
    hist = capped_history_text(
        history_lines,
        max_turns=max_history_turns,
        max_chars=max_history_chars,
    )
    return measure_tier1([*parts, hist])


def allocate(
    settings: WaterfallSettings,
    tier1_chars: int,
    *,
    technique_ceiling: int | None = None,
) -> WaterfallBudget:
    """
    Compute the initial Tier 3 split. Caller still has to call
    `reallocate_unused` after running retrievers if memory came back empty.
    """
    budget = WaterfallBudget(
        total_cap=max(0, int(settings.total_cap)),
        dialogue_reserved=max(0, int(settings.dialogue_reserved)),
        technique_share=max(0.0, float(settings.technique_share)),
        nce_share=max(0.0, float(settings.nce_share)),
        memory_share=max(0.0, float(settings.memory_share)),
    )
    budget.tier1_used = max(0, int(tier1_chars))
    budget.tier2_used = min(budget.dialogue_reserved, max(0, budget.total_cap - budget.tier1_used))
    remainder = max(0, budget.total_cap - budget.tier1_used - budget.tier2_used)
    budget.tier3_remainder = remainder

    if remainder <= 0:
        budget.technique_budget = 0
        budget.nce_budget = 0
        budget.memory_budget = 0
        return budget

    tech_b = int(remainder * budget.technique_share)
    if technique_ceiling is not None:
        tech_b = min(tech_b, max(0, int(technique_ceiling)))
    budget.technique_budget = tech_b

    pool = max(0, remainder - tech_b)
    share_total = budget.nce_share + budget.memory_share
    if share_total <= 0:
        budget.nce_budget = pool
        budget.memory_budget = 0
    else:
        budget.nce_budget = int(pool * (budget.nce_share / share_total))
        budget.memory_budget = pool - budget.nce_budget
    return budget


def reallocate_unused(
    budget: WaterfallBudget,
    *,
    nce_used: int = 0,
    memory_used: int = 0,
    favor: str = "nce",
) -> WaterfallBudget:
    """
    Donate unused share between NCE and memory. `favor` controls which lane
    gets the leftovers when both are partially filled - defaults to NCE because
    canon lore is always relevant whereas session memory often saturates fast.
    """
    nce_used = max(0, int(nce_used))
    memory_used = max(0, int(memory_used))

    mem_slack = max(0, budget.memory_budget - memory_used)
    nce_slack = max(0, budget.nce_budget - nce_used)

    if memory_used == 0 and budget.memory_budget > 0:
        budget.nce_budget += budget.memory_budget
        budget.nce_realloc_from_memory += budget.memory_budget
        budget.memory_budget = 0
        return budget

    if favor == "nce" and mem_slack > 0:
        budget.nce_budget += mem_slack
        budget.nce_realloc_from_memory += mem_slack
        budget.memory_budget -= mem_slack
    elif favor == "memory" and nce_slack > 0:
        budget.memory_budget += nce_slack
        budget.memory_realloc_from_nce += nce_slack
        budget.nce_budget -= nce_slack
    return budget


__all__ = [
    "WaterfallBudget",
    "WaterfallSettings",
    "allocate",
    "capped_history_text",
    "estimate_tokens",
    "measure_tier1",
    "measure_tier1_for_waterfall",
    "reallocate_unused",
]
