"""Fit prompt packing to a model's usable context window.

Does not disable referee, intent, analyst, memory, NCE, or Lane R. Small windows
get a smaller *share* of the same blocks. Large API windows keep the global budget.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from typing import Any, Optional, Tuple

from engine.prompt_budget import estimate_tokens

# Usable windows we will actually send — not marketing maxima.
# Ollama `num_ctx` is VRAM; keep a modest default and grow toward the model max.
PROVIDER_DEFAULT_WINDOW = {
    "ollama": 8192,
    "local_openai": 8192,
    "groq": 32768,
    "gemini": 128000,
    "openai": 128000,
    "anthropic": 200000,
    "cerebras": 32768,
    "sambanova": 32768,
    "openrouter": 32768,
    "mistral": 32768,
    "github_models": 32768,
    "cohere": 32768,
}

# First matching substring wins (lowercase).
_MODEL_WINDOW_HINTS: Tuple[Tuple[str, int], ...] = (
    ("phi3:mini", 4096),
    ("phi3", 4096),
    ("phi-3", 4096),
    ("tinyllama", 2048),
    ("llama3.2:1b", 8192),
    ("llama3.2:3b", 8192),
    ("gemma2:2b", 8192),
    ("qwen2.5:0.5b", 8192),
    ("qwen2.5:1.5b", 8192),
    ("qwen2.5:3b", 16384),
    ("qwen2.5:7b", 32768),
    ("qwen2.5:14b", 32768),
    ("qwen2.5", 32768),
    ("mistral", 8192),
    ("mixtral", 32768),
    ("llama3.1:8b", 8192),
    ("llama3.1:70b", 8192),
    ("llama3.3", 8192),
    ("llama3.2", 8192),
    ("gpt-oss-20b", 8192),
    ("gpt-oss-120b", 32768),
)

# Ollama loads the model again whenever this number changes. Small jobs ask for what the
# story needs, so one turn does not load it three times.
_OLLAMA_NUM_CTX_MIN = 8192
_OLLAMA_NUM_CTX_MAX = 32768
_OLLAMA_CTX_BUCKETS = (2048, 4096, 8192, 16384, 32768)
_GLOBAL_USER_CHAR_DEFAULT = 24000
# Leave room for BOS/template and a completion that is not cut off.
_OVERHEAD_TOKENS = 256
_COMPLETION_RESERVE = 768
# Below this window, compact the YAML system prompt (style extras, not mechanics).
_COMPACT_SYSTEM_BELOW = 8192
# Per-task completion reserve and a default user-message ceiling (large windows).
_TASK_COMPLETION = {
    "narrator": 768,
    "referee": 192,
    "intent": 384,
    "analyst": 512,
    "classifier": 96,
}
_TASK_USER_CHAR_CEILING = {
    "narrator": _GLOBAL_USER_CHAR_DEFAULT,
    "referee": 4000,
    "intent": 5600,
    "analyst": 8000,
    "classifier": 2500,
}
_TASK_CRITICAL_TAIL = {
    "narrator": "<turn_frame>",
    "referee": "User Action:",
    "intent": "[PLANNER CHECKLIST]",
    "analyst": "Message:",
}


@dataclass(frozen=True)
class ContextPack:
    provider: str
    model: str
    window_tokens: int
    prompt_total_max_chars: int
    history_turns: int
    history_chars: int
    dialogue_chars: int
    memory_top_k: int
    compact_system: bool
    applied: bool
    reason: str


def is_small_generative_model(model: str) -> bool:
    """Heuristic for compact dialogue / small-window packing (slug-based)."""
    m = str(model or "").strip().lower()
    if not m:
        return False
    if re.search(r"(?:^|[/_-])120b|70b(?:[./_-]|$)", m):
        return False
    if re.search(r"20b", m):
        return True
    if re.search(r"8b", m) or "instant" in m:
        return True
    return context_window_tokens("", m) <= 8192


def context_window_tokens(provider: str, model: str) -> int:
    p = str(provider or "").strip().lower()
    m = str(model or "").strip().lower()
    hinted = 0
    for needle, tokens in _MODEL_WINDOW_HINTS:
        if needle in m:
            hinted = int(tokens)
            break
    if not hinted:
        hinted = int(PROVIDER_DEFAULT_WINDOW.get(p) or 32000)
    try:
        from engine.local_state import recorded_context_tokens

        recorded = recorded_context_tokens(p, m)
    except Exception:
        recorded = 0
    if recorded > 0:
        return min(hinted, recorded)
    return hinted


def primary_task_route(task: str = "narrator") -> Tuple[str, str]:
    try:
        from engine.model_config import get_routing_config

        chain = (get_routing_config() or {}).get(task)
        assignments = getattr(chain, "assignments", None) or []
        if assignments:
            a = assignments[0]
            return str(getattr(a, "provider", "") or ""), str(getattr(a, "model", "") or "")
    except Exception:
        pass
    return "", ""


def _smaller_int(current: Any, packed: int) -> int:
    """Keep an explicit smaller cap (including 0); fill only when unset."""
    if current is None:
        return int(packed)
    try:
        return min(int(current), int(packed))
    except (TypeError, ValueError):
        return int(packed)


def user_prompt_char_budget(
    window_tokens: int,
    *,
    system_text: str = "",
    completion_tokens: int = _COMPLETION_RESERVE,
    global_char_cap: int = _GLOBAL_USER_CHAR_DEFAULT,
) -> int:
    """Character ceiling for the narrator *user* message so system+user+output fit."""
    try:
        window = int(window_tokens or 0)
    except (TypeError, ValueError):
        window = 0
    # A missing window is unknown. A measured window, even under 1024, is real.
    if window <= 0:
        window = 1024
    sys_tok = estimate_tokens(system_text) if system_text else 0
    try:
        out_tok = max(64, int(completion_tokens or _COMPLETION_RESERVE))
    except (TypeError, ValueError):
        out_tok = _COMPLETION_RESERVE
    remaining = window - sys_tok - out_tok - _OVERHEAD_TOKENS
    try:
        global_cap = int(global_char_cap or _GLOBAL_USER_CHAR_DEFAULT)
    except (TypeError, ValueError):
        global_cap = _GLOBAL_USER_CHAR_DEFAULT
    if global_cap <= 0:
        global_cap = _GLOBAL_USER_CHAR_DEFAULT
    # char≈token*4 is conservative vs tiktoken; never raise the global API cap.
    # Do not invent leftover room. A ceiling above the window makes the provider
    # cut from the front and drop the turn frame.
    chars = max(0, remaining) * 4
    if chars < 1:
        # hard_cap_prompt treats 0 as unlimited and would send the whole prompt.
        chars = 1
    return min(global_cap, chars)


def narrator_prompt_room(context: dict, system_text: str) -> int:
    """Characters of the story prompt the narrator's model takes beside its rules and its reply.

    The same sum as ``fit_prompt_for_hop``. If this one were larger, the second cut would
    drop the running scene that the first one made room for.
    """
    from engine.model_config import get_routing_config
    from engine.narration_panels.pacing import resolve_narrator_max_tokens

    provider, model = primary_task_route("narrator")
    if not provider:
        return 0
    try:
        routed = int(get_routing_config()["narrator"].primary().max_tokens)
    except Exception:
        routed = None
    return user_prompt_char_budget(
        context_window_tokens(provider, model),
        system_text=system_text,
        completion_tokens=resolve_narrator_max_tokens(context, assignment_max=routed),
        global_char_cap=10**9,
    )


def ollama_num_ctx(
    model: str,
    *,
    prompt: str = "",
    system: str = "",
    max_tokens: int | None = None,
) -> int:
    """Request enough ctx for this call, clamped to the model's usable window."""
    window = context_window_tokens("ollama", model)
    window = max(1, min(_OLLAMA_NUM_CTX_MAX, window))
    try:
        completion = int(max_tokens) if max_tokens else _COMPLETION_RESERVE
    except (TypeError, ValueError):
        completion = _COMPLETION_RESERVE
    needed = (
        estimate_tokens(system)
        + estimate_tokens(prompt)
        + max(128, completion)
        + _OVERHEAD_TOKENS
    )
    # Snap up to a bucket so the runner is not reloaded for a slightly longer
    # prompt, but never past the window the recall check survived.
    needed = max(needed, min(_OLLAMA_NUM_CTX_MIN, window))
    chosen = window
    for bucket in _OLLAMA_CTX_BUCKETS:
        if bucket > window:
            break
        if needed <= bucket:
            chosen = bucket
            break
    return max(1, min(window, chosen))


def plan_context_pack(
    context: Optional[dict] = None,
    *,
    global_char_cap: int = _GLOBAL_USER_CHAR_DEFAULT,
    task: str = "narrator",
    provider: str | None = None,
    model: str | None = None,
) -> ContextPack:
    routed_provider, routed_model = primary_task_route(task)
    provider = str(provider or routed_provider or "").strip()
    model = str(model or routed_model or "").strip()
    window = context_window_tokens(provider, model) if provider else 32000
    ctx = context if isinstance(context, dict) else {}
    te = ctx.get("token_economy") if isinstance(ctx.get("token_economy"), dict) else {}
    system_text = str(ctx.get("system") or "")
    if te.get("compact_narration_system") is False:
        compact = False
    elif te.get("compact_narration_system"):
        compact = True
    else:
        compact = window <= _COMPACT_SYSTEM_BELOW
    if window <= 2048:
        history_turns, history_chars, dialogue_chars, mem_k = 2, 800, 280, 2
        completion = 256
        assumed_sys_tok = 800 if compact else 1600
    elif window <= 4096:
        history_turns, history_chars, dialogue_chars, mem_k = 3, 1200, 400, 3
        completion = 384
        assumed_sys_tok = 1200 if compact else 2400
    elif window <= 8192:
        history_turns, history_chars, dialogue_chars, mem_k = 4, 1600, 560, 4
        completion = int(te.get("narration_max_tokens") or _COMPLETION_RESERVE)
        assumed_sys_tok = 1200 if compact else 2800
    else:
        try:
            from engine.model_config import load_budget_config

            db = load_budget_config()
        except Exception:
            db = None
        try:
            history_turns = int(
                te.get("max_history_turns")
                or (getattr(db, "history_turns", None) if db else None)
                or 10
            )
        except (TypeError, ValueError):
            history_turns = 10
        try:
            history_chars = int(
                te.get("waterfall_tier1_history_chars")
                or (getattr(db, "waterfall_tier1_history_chars", None) if db else None)
                or 2000
            )
        except (TypeError, ValueError):
            history_chars = 2000
        try:
            dialogue_chars = int(
                te.get("dialogue_bank_max_chars")
                or (getattr(db, "waterfall_dialogue_chars", None) if db else None)
                or 800
            )
        except (TypeError, ValueError):
            dialogue_chars = 800
        try:
            mem_k = int(te.get("memory_top_k") or 5)
        except (TypeError, ValueError):
            mem_k = 5
        completion = int(te.get("narration_max_tokens") or _COMPLETION_RESERVE)
        assumed_sys_tok = 2800
        try:
            db_cap = int(getattr(db, "prompt_total_max_chars", 0) or 0) if db else 0
            te_cap = int(te.get("prompt_total_max_chars") or 0)
            if db_cap or te_cap:
                global_char_cap = max(global_char_cap, db_cap, te_cap)
        except (TypeError, ValueError):
            pass
    try:
        completion = max(64, int(completion))
    except (TypeError, ValueError):
        completion = _COMPLETION_RESERVE
    assumed_sys = system_text if system_text else ("x" * (assumed_sys_tok * 4))
    user_chars = user_prompt_char_budget(
        window,
        system_text=assumed_sys,
        completion_tokens=completion,
        global_char_cap=global_char_cap,
    )
    try:
        global_cap = int(global_char_cap or _GLOBAL_USER_CHAR_DEFAULT)
    except (TypeError, ValueError):
        global_cap = _GLOBAL_USER_CHAR_DEFAULT
    applied = user_chars < global_cap or compact or window <= 8192
    return ContextPack(
        provider=provider,
        model=model,
        window_tokens=window,
        prompt_total_max_chars=user_chars,
        history_turns=history_turns,
        history_chars=history_chars,
        dialogue_chars=dialogue_chars,
        memory_top_k=mem_k,
        compact_system=compact,
        applied=applied,
        reason="fit_primary_window" if applied else "window_holds_global_budget",
    )


def apply_context_window_pack(
    context: dict,
    *,
    global_char_cap: int = _GLOBAL_USER_CHAR_DEFAULT,
    provider: str | None = None,
    model: str | None = None,
) -> ContextPack:
    """Mutate token_economy so every lane still runs, just smaller on small windows."""
    pack = plan_context_pack(
        context, global_char_cap=global_char_cap, provider=provider, model=model
    )
    if not isinstance(context, dict):
        return pack
    incoming = context.get("token_economy") if isinstance(context.get("token_economy"), dict) else {}
    stored_base = context.get("_token_economy_base")
    if incoming.get("_context_pack") and isinstance(stored_base, dict):
        base = stored_base
    else:
        base = dict(incoming)
        base.pop("_context_pack", None)
        context["_token_economy_base"] = base
    te = dict(base)
    # Never disable lanes. Only shrink unset-or-larger caps (0 stays 0).
    if pack.compact_system:
        te["compact_narration_system"] = True
        te["light_dialogue_contract"] = True
    elif is_small_generative_model(model):
        te["light_dialogue_contract"] = True
    if pack.window_tokens <= 8192:
        te["prompt_total_max_chars"] = _smaller_int(
            te.get("prompt_total_max_chars"), pack.prompt_total_max_chars
        )
        te["max_history_turns"] = _smaller_int(te.get("max_history_turns"), pack.history_turns)
        te["memory_top_k"] = max(1, _smaller_int(te.get("memory_top_k"), pack.memory_top_k))
        rag_k = 2 if pack.window_tokens <= 4096 else 3
        if te.get("rag_top_k") is None:
            te["rag_top_k"] = rag_k
        else:
            try:
                current_rag = int(te.get("rag_top_k"))
            except (TypeError, ValueError):
                current_rag = rag_k
            if current_rag > 0:
                te["rag_top_k"] = max(1, min(current_rag, rag_k))
        if pack.window_tokens <= 2048:
            if te.get("narration_max_tokens") is not None:
                te["narration_max_tokens"] = _smaller_int(te.get("narration_max_tokens"), 256)
            te["decision_max_tokens"] = _smaller_int(te.get("decision_max_tokens"), 192)
            te["world_rules_max_chars"] = _smaller_int(te.get("world_rules_max_chars"), 1800)
            te["technique_text_max_chars"] = _smaller_int(te.get("technique_text_max_chars"), 160)
            te["item_text_max_chars"] = _smaller_int(te.get("item_text_max_chars"), 120)
            te["referenced_entities_max_hits"] = max(
                1, _smaller_int(te.get("referenced_entities_max_hits"), 2)
            )
            te["referenced_entities_max_chars"] = _smaller_int(
                te.get("referenced_entities_max_chars"), 280
            )
        elif pack.window_tokens <= 4096:
            if te.get("narration_max_tokens") is not None:
                te["narration_max_tokens"] = _smaller_int(te.get("narration_max_tokens"), 384)
            te["decision_max_tokens"] = _smaller_int(te.get("decision_max_tokens"), 256)
            te["world_rules_max_chars"] = _smaller_int(te.get("world_rules_max_chars"), 3200)
            te["technique_text_max_chars"] = _smaller_int(te.get("technique_text_max_chars"), 240)
            te["referenced_entities_max_hits"] = max(
                1, _smaller_int(te.get("referenced_entities_max_hits"), 3)
            )
            te["referenced_entities_max_chars"] = _smaller_int(
                te.get("referenced_entities_max_chars"), 480
            )
        else:
            te["decision_max_tokens"] = _smaller_int(te.get("decision_max_tokens"), 384)
            te["world_rules_max_chars"] = _smaller_int(te.get("world_rules_max_chars"), 5000)
            te["technique_text_max_chars"] = _smaller_int(te.get("technique_text_max_chars"), 320)
        entry_cap = max(2, int(pack.history_turns) * 2)
        try:
            current_hist = int(context.get("max_his_size") or entry_cap)
        except (TypeError, ValueError):
            current_hist = entry_cap
        context["max_his_size"] = min(current_hist, entry_cap)
    else:
        try:
            auth_hist = int(te.get("max_history_turns") or pack.history_turns or 10)
        except (TypeError, ValueError):
            auth_hist = int(pack.history_turns or 10)
        context["max_his_size"] = max(2, auth_hist * 2)
        if te.get("prompt_total_max_chars") is None:
            te["prompt_total_max_chars"] = int(pack.prompt_total_max_chars)
        else:
            try:
                cur = int(te.get("prompt_total_max_chars"))
                te["prompt_total_max_chars"] = max(cur, int(pack.prompt_total_max_chars))
            except (TypeError, ValueError):
                te["prompt_total_max_chars"] = int(pack.prompt_total_max_chars)
    te["_context_pack"] = {
        "provider": pack.provider,
        "model": pack.model,
        "window_tokens": pack.window_tokens,
        "prompt_total_max_chars": pack.prompt_total_max_chars,
        "history_turns": pack.history_turns,
        "memory_top_k": pack.memory_top_k,
        "compact_system": pack.compact_system,
        "applied": pack.applied,
        "reason": pack.reason,
    }
    context["token_economy"] = te
    return pack


def budget_for_pack(budget: Any, pack: ContextPack) -> Any:
    """Copy of TokenBudgetConfig with waterfall totals fitted to the window."""
    if budget is None:
        return None
    try:
        return replace(
            budget,
            prompt_total_max_chars=min(
                int(getattr(budget, "prompt_total_max_chars", pack.prompt_total_max_chars)),
                pack.prompt_total_max_chars,
            ),
            waterfall_tier1_history_chars=min(
                int(getattr(budget, "waterfall_tier1_history_chars", pack.history_chars)),
                pack.history_chars,
            ),
            waterfall_dialogue_chars=min(
                int(getattr(budget, "waterfall_dialogue_chars", pack.dialogue_chars)),
                pack.dialogue_chars,
            ),
        )
    except Exception:
        return budget


def task_completion_tokens(task: str, window_tokens: int | None = None) -> int:
    """Completion reserve for a pipeline task, shrunk on tiny windows."""
    name = str(task or "narrator").strip().lower() or "narrator"
    base = int(_TASK_COMPLETION.get(name, 384))
    window = int(window_tokens or 0)
    if window <= 0:
        provider, model = primary_task_route(name if name != "intent" else "intent")
        window = context_window_tokens(provider, model) if provider else 32000
    if window <= 2048:
        return min(base, 192 if name != "narrator" else 256)
    if window <= 4096:
        return min(base, 256 if name == "referee" else (384 if name != "narrator" else 384))
    return base


def referee_lore_char_budget() -> int:
    """NCE/world-rules slice for the referee — always > 0."""
    pack = plan_context_pack(task="referee")
    if pack.window_tokens <= 2048:
        return 240
    if pack.window_tokens <= 4096:
        return 400
    if pack.window_tokens <= 8192:
        return 600
    return 800


def intent_text_limits(window_tokens: int | None = None) -> dict:
    """Field clamps for the NPC planner. Lanes stay on; blurbs get shorter."""
    window = int(window_tokens or 0)
    if window <= 0:
        pack = plan_context_pack(task="intent")
        window = pack.window_tokens
    if window <= 2048:
        return {
            "goals": 80,
            "enemies": 60,
            "psych": 100,
            "combat": 80,
            "techs": 80,
            "voice": 60,
            "history_turns": 2,
            "history_chars": 600,
        }
    if window <= 4096:
        return {
            "goals": 140,
            "enemies": 100,
            "psych": 180,
            "combat": 140,
            "techs": 140,
            "voice": 90,
            "history_turns": 2,
            "history_chars": 1000,
        }
    if window <= 8192:
        return {
            "goals": 220,
            "enemies": 140,
            "psych": 280,
            "combat": 200,
            "techs": 220,
            "voice": 120,
            "history_turns": 3,
            "history_chars": 1600,
        }
    return {
        "goals": 280,
        "enemies": 200,
        "psych": 420,
        "combat": 280,
        "techs": 320,
        "voice": 180,
        "history_turns": 3,
        "history_chars": 2400,
    }


def fit_task_user_prompt(
    prompt: str,
    task: str,
    *,
    system_text: str = "",
) -> tuple[str, dict]:
    """Cap a non-narrator (or narrator) user message to that task's primary window."""
    name = str(task or "narrator").strip().lower() or "narrator"
    pack = plan_context_pack(task=name)
    ceiling = int(_TASK_USER_CHAR_CEILING.get(name, 8000))
    completion = task_completion_tokens(name, pack.window_tokens)
    assumed = system_text
    if not assumed:
        assumed = "x" * (800 * 4 if pack.window_tokens <= 8192 else 1600 * 4)
    cap = user_prompt_char_budget(
        pack.window_tokens,
        system_text=assumed,
        completion_tokens=completion,
        global_char_cap=ceiling,
    )
    from engine.prompt_budget import hard_cap_prompt

    marker = _TASK_CRITICAL_TAIL.get(name, "<turn_frame>")
    capped, debug = hard_cap_prompt(prompt, cap, critical_tail_marker=marker)
    debug["task"] = name
    debug["window_tokens"] = pack.window_tokens
    debug["provider"] = pack.provider
    debug["model"] = pack.model
    return capped, debug


def reply_room_tokens(task: str, prompt: str, system: str) -> int:
    """Reply tokens the task's window can spare without cutting this prompt."""
    provider, model = primary_task_route(task)
    window = context_window_tokens(provider, model)
    return window - estimate_tokens(system) - (len(prompt) + 3) // 4 - _OVERHEAD_TOKENS


_MIN_USEFUL_PROMPT_CHARS = 400


class ContextWindowTooSmall(RuntimeError):
    """The model cannot hold the rules, a reply, and any of the story."""

    def __init__(self, window: int) -> None:
        super().__init__(
            f"This model's context window ({window} tokens) is too small for the story. "
            "Load the model with 8192 tokens or more, then run local setup again."
        )


def fit_prompt_for_hop(
    prompt: str,
    task: str,
    *,
    provider: str,
    model: str,
    system_text: str = "",
    max_tokens: Any = None,
) -> tuple[str, dict]:
    """Re-fit a prompt packed for the primary hop to the hop that is about to answer.

    Packing sizes to the primary window so large-window hops keep full context.
    A smaller fallback (e.g. local Ollama behind Claude) would otherwise receive a
    prompt it silently truncates from the front, dropping state and the turn frame.
    """
    text = str(prompt or "")
    window = context_window_tokens(provider, model)
    try:
        completion = int(max_tokens) if max_tokens else _COMPLETION_RESERVE
    except (TypeError, ValueError):
        completion = _COMPLETION_RESERVE
    cap = user_prompt_char_budget(
        window,
        system_text=str(system_text or ""),
        completion_tokens=completion,
        global_char_cap=max(1, len(text)),
    )
    debug: dict = {"window_tokens": window, "cap_chars": cap, "truncated": False}
    if len(text) <= cap:
        return text, debug
    if cap < _MIN_USEFUL_PROMPT_CHARS:
        # The rules and the reply fill the window. Trimming further would send the
        # model a prompt without the player's own message.
        raise ContextWindowTooSmall(window)
    from engine.prompt_budget import hard_cap_prompt

    name = str(task or "narrator").strip().lower() or "narrator"
    marker = _TASK_CRITICAL_TAIL.get(name, "<turn_frame>")
    capped, cap_debug = hard_cap_prompt(text, cap, critical_tail_marker=marker)
    debug.update(cap_debug)
    debug["window_tokens"] = window
    return capped, debug
