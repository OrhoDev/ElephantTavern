"""Colored per-turn console dump for play debugging.

Shows player input, narrator output, routes/models, tokens, memory hits,
analyst skip/deltas, and timing — distinct from uvicorn access lines.

``narration`` is the committed **canonical** tagged text (after ``repair_tagged_narrator_raw``).
When it differs from the model, a **narrator raw** block shows ``diagnostics.raw_response``.

Enable (default on outside pytest): TURN_CONSOLE=1
Disable: TURN_CONSOLE=0

After each HTTP turn you get an immediate block (narrator + ``deferred=True`` when
Analyst is queued). When the background worker finishes, a second
``ANALYST BACKGROUND`` block lists extractions and whether live/SQLite merged.

Poll the running API: ``python scripts/analyst_live_watch.py`` (``GET /session/live``).

Raw LLM bodies still use LLM_DEBUG=1 (engine.llm_debug).
"""

from __future__ import annotations

import logging
import os
import re
import sys
from typing import Any, Dict, List, Optional

logger = logging.getLogger("elephanttavern.turn")

_RESET = "\033[0m"
_BOLD = "\033[1m"
_DIM = "\033[2m"
_CYAN = "\033[96m"
_MAGENTA = "\033[95m"
_YELLOW = "\033[93m"
_GREEN = "\033[92m"
_RED = "\033[91m"
_WHITE = "\033[97m"

_ANSI_READY = False


def turn_console_enabled() -> bool:
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return False
    raw = str(os.environ.get("TURN_CONSOLE", "1") or "1").strip().lower()
    return raw not in {"0", "false", "off", "no"}


def _want_color() -> bool:
    if str(os.environ.get("NO_COLOR", "") or "").strip():
        return False
    if str(os.environ.get("FORCE_COLOR", "") or "").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }:
        return True
    try:
        return bool(sys.stderr.isatty())
    except Exception:
        return False


def _ensure_windows_ansi() -> None:
    global _ANSI_READY
    try:
        from engine.stdio_utf8 import force_utf8_stdio

        # UTF-8 before ANSI so ─/→/· are not written as cp1252 into an OEM console.
        force_utf8_stdio()
    except Exception:
        pass
    if _ANSI_READY or sys.platform != "win32":
        _ANSI_READY = True
        return
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32
        handle = kernel32.GetStdHandle(-11)  # STD_OUTPUT_HANDLE
        mode = ctypes.c_uint32()
        if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            kernel32.SetConsoleMode(handle, mode.value | 0x0004)  # ENABLE_VIRTUAL_TERMINAL_PROCESSING
        err = kernel32.GetStdHandle(-12)  # STD_ERROR_HANDLE
        if kernel32.GetConsoleMode(err, ctypes.byref(mode)):
            kernel32.SetConsoleMode(err, mode.value | 0x0004)
    except Exception:
        pass
    _ANSI_READY = True


def _emit_console(text: str) -> None:
    """Print turn dump to stderr as UTF-8 (never ascii/backslashreplace)."""
    try:
        from engine.stdio_utf8 import emit_utf8

        emit_utf8(text, stream=sys.stderr)
    except Exception:
        try:
            print(text, file=sys.stderr, flush=True)
        except Exception:
            logger.info("%s", text)


def _c(text: str, *codes: str) -> str:
    if not _want_color():
        return text
    _ensure_windows_ansi()
    return f"{''.join(codes)}{text}{_RESET}"


def _normalize_turn_console_narration(text: str) -> str:
    """Loose compare for raw vs repaired narrator text in console dumps."""
    s = str(text or "").replace("\r\n", "\n").strip()
    return re.sub(r"\s+", " ", s)


def _clip(text: Any, limit: int = 900) -> str:
    s = str(text or "").replace("\r\n", "\n").strip()
    if len(s) <= limit:
        return s
    return s[: limit - 1] + "…"


def _indent_block(text: str, prefix: str = "    ") -> List[str]:
    body = str(text or "").rstrip()
    if not body:
        return [f"{prefix}(empty)"]
    return [f"{prefix}{line}" for line in body.splitlines()]


def _format_routes(routes: Any) -> str:
    if not isinstance(routes, list) or not routes:
        return "(none)"
    by_stage: Dict[str, dict] = {}
    for row in routes:
        if not isinstance(row, dict):
            continue
        stage = str(row.get("stage") or "").strip()
        if not stage:
            continue
        # Later entries win (stream path may log then pipeline re-records).
        by_stage[stage] = row
    bits: List[str] = []
    for stage, row in by_stage.items():
        provider = str(row.get("provider") or "")
        model = str(row.get("model") or "")
        route = f"{provider}/{model}" if provider or model else "?"
        fb = " [fallback]" if row.get("fallback_used") else ""
        bits.append(f"{stage}={route}{fb}")
    return ", ".join(bits) if bits else "(none)"


def _format_route_fallbacks(routes: Any) -> List[str]:
    """Show skipped/failed providers so chain fall-through is visible."""
    lines: List[str] = []
    if not isinstance(routes, list):
        return lines
    seen: set[str] = set()
    for row in routes:
        if not isinstance(row, dict):
            continue
        stage = str(row.get("stage") or "?")
        skipped = [str(x) for x in (row.get("skipped") or []) if str(x).strip()]
        failed = [str(x) for x in (row.get("failed") or []) if str(x).strip()]
        if not skipped and not failed:
            continue
        key = f"{stage}|{'|'.join(skipped)}|{'|'.join(failed)}"
        if key in seen:
            continue
        seen.add(key)
        if skipped:
            lines.append(f"    {stage} skipped: {', '.join(skipped)}")
        if failed:
            lines.append(f"    {stage} failed: {', '.join(failed)}")
    return lines


def _format_few_shot(fs: Any) -> List[str]:
    if not isinstance(fs, dict):
        return []
    if not fs.get("used"):
        if fs.get("reprime"):
            return ["  few-shot: reprime requested but no example loaded"]
        return []
    source = str(fs.get("source") or "").strip()
    src_bit = f" source={source}" if source else ""
    lines = [
        f"  few-shot: used"
        f"{' (repetition reprime)' if fs.get('reprime') else ''}"
        f"{src_bit}"
    ]
    inp = str(fs.get("input_preview") or "").strip()
    out = str(fs.get("output_preview") or "").strip()
    if inp:
        lines.append(f"    example in: {_clip(inp, 160)}")
    if out:
        lines.append(f"    example out: {_clip(out, 220)}")
    return lines


def _format_starting_scenario(preview: Any) -> List[str]:
    text = str(preview or "").strip()
    if not text:
        return []
    return [f"  starting_scenario: {_clip(text, 180)}"]


def _format_memory(mem: Any) -> List[str]:
    if not isinstance(mem, dict) or not mem:
        return ["  memory: (none)"]
    lines = [
        "  memory: "
        f"hits={mem.get('hit_count', 0)} "
        f"facts={mem.get('fact_count', 0)} "
        f"mode={mem.get('mode') or '?'} "
        f"bm25={mem.get('bm25_candidates', 0)} "
        f"sem={mem.get('semantic_candidates', 0)} "
        f"fused={mem.get('fused_count', 0)}"
    ]
    q = str(mem.get("query_preview") or "").strip()
    if q:
        lines.append(f"    query: {_clip(q, 160)}")
    subjects = [str(name).strip() for name in (mem.get("fact_subjects") or []) if str(name).strip()]
    if subjects:
        lines.append(f"    subjects: {_clip(', '.join(subjects), 160)}")
    for fact in (mem.get("facts") or [])[:8]:
        if not isinstance(fact, dict):
            continue
        snip = _clip(fact.get("snippet") or "", 140)
        if not snip:
            continue
        kind = str(fact.get("kind") or "fact").strip() or "fact"
        lines.append(f"    · fact={kind} {snip}")
    for hit in (mem.get("hits") or [])[:6]:
        if not isinstance(hit, dict):
            continue
        snip = _clip(hit.get("snippet") or "", 140)
        lines.append(
            f"    · turn={hit.get('turn_number')} "
            f"src={hit.get('source') or hit.get('type') or '?'} "
            f"{snip}"
        )
    return lines


def _format_analyst(diag: Dict[str, Any]) -> List[str]:
    skip = diag.get("analyst_skip") if isinstance(diag.get("analyst_skip"), dict) else {}
    material = diag.get("analyst_material") if isinstance(diag.get("analyst_material"), dict) else {}
    pipe = diag.get("analyst_pipeline") if isinstance(diag.get("analyst_pipeline"), dict) else {}
    lines = [
        "  analyst: "
        f"skip={skip.get('skipped')} ({skip.get('reason') or '-'}) "
        f"material={material.get('hit')} ({material.get('reason') or '-'})"
    ]
    if pipe.get("deferred") and not pipe.get("deferred_state_merged"):
        lines.append("    deferred=True (background — extract not finished yet)")
    if pipe.get("deferred_state_merged") or diag.get("deferred_state_merged"):
        lines.append("    deferred_state_merged=True (live roster + SQLite committed)")
    status = str(pipe.get("status") or "").strip()
    reason = str(pipe.get("reason") or "").strip()
    if status:
        lines.append(f"    status={status}" + (f" reason={reason}" if reason else ""))
    cache = diag.get("cache_telemetry") if isinstance(diag.get("cache_telemetry"), dict) else {}
    debug = pipe.get("extract_debug") if isinstance(pipe.get("extract_debug"), dict) else {}
    extract_cache = debug.get("cache_telemetry") if isinstance(debug.get("cache_telemetry"), dict) else {}
    hit = cache.get("analyst_cache_hit_tokens") or cache.get("analyst_cache_read_tokens")
    miss = cache.get("analyst_cache_miss_tokens")
    if hit is None:
        hit = extract_cache.get("cache_hit_tokens") or extract_cache.get("cache_read_tokens")
    if miss is None:
        miss = extract_cache.get("cache_miss_tokens")
    if hit not in (None, "", 0) or miss not in (None, ""):
        lines.append(f"    cache: hit={hit or 0} miss={miss if miss is not None else '-'}")
    coalesced = diag.get("analyst_coalesced")
    if isinstance(coalesced, dict):
        lines.append(
            "    coalesce: "
            f"dropped_turn={coalesced.get('dropped_turn')} "
            f"kept_turn={coalesced.get('kept_turn')}"
        )
    if pipe.get("skipped"):
        lines.append("    pipeline skipped")
    if pipe.get("error"):
        lines.append(f"    error={_clip(pipe.get('error'), 200)}")
    extractions = pipe.get("extractions")
    if isinstance(extractions, list) and extractions:
        committed = sum(1 for e in extractions if isinstance(e, dict) and e.get("committed"))
        lines.append(f"    changes={len(extractions)} committed={committed}")
        for ext in extractions[:8]:
            if not isinstance(ext, dict):
                continue
            et = str(ext.get("type") or "?")
            if et == "attribute":
                old_v = ext.get("old_value")
                new_v = ext.get("new_value")
                skip = ""
                if ext.get("committed") is False:
                    fl = ext.get("flag")
                    skip = f" [skip: {fl}]" if fl else " [skip]"
                lines.append(
                    f"    · attr {ext.get('entity')} "
                    f"{ext.get('attribute')}: {old_v} → {new_v}{skip}"
                )
            elif et == "relation":
                lines.append(
                    f"    · rel {ext.get('subject')} "
                    f"{ext.get('predicate')} {ext.get('object')}"
                )
            elif et == "vitals_delta":
                lines.append(
                    f"    · vitals {ext.get('entity')} "
                    f"sev={ext.get('impact_severity')} ce={ext.get('ce_delta')}"
                )
            else:
                lines.append(f"    · {et} {_clip(ext, 120)}")
    return lines


def format_turn_console_lines(
    *,
    user_input: str = "",
    narration: str = "",
    diagnostics: Optional[Dict[str, Any]] = None,
    result: Optional[Dict[str, Any]] = None,
) -> List[str]:
    diag = diagnostics if isinstance(diagnostics, dict) else {}
    res = result if isinstance(result, dict) else {}
    turn = res.get("turn_count")
    if turn is None:
        turn = diag.get("turn_count_after")
    if turn is None:
        turn = (diag.get("chrono") or {}).get("after", {}).get("turn")
    dpr = diag.get("dpr") if isinstance(diag.get("dpr"), dict) else {}
    cont_suffix = " continue" if diag.get("continuation_turn") else ""
    tokens = diag.get("turn_tokens") if isinstance(diag.get("turn_tokens"), dict) else {}
    timing = diag.get("stage_timing_ms") if isinstance(diag.get("stage_timing_ms"), dict) else {}
    stages = diag.get("llm_stages") if isinstance(diag.get("llm_stages"), dict) else {}

    header = (
        f"TURN #{turn if turn is not None else '?'}{cont_suffix} "
        f"mode={dpr.get('mode') or '?'} "
        f"tokens={tokens.get('prompt', 0)}P/{tokens.get('completion', 0)}C "
        f"total={timing.get('total_ms', '?')}ms"
        f"{' local' if str(diag.get('routing_mode') or '') == 'local' else ''}"
    )
    lines = [
        "",
        _c("═" * 64, _BOLD, _MAGENTA),
        _c(f"  {header}", _BOLD, _CYAN),
        _c("═" * 64, _BOLD, _MAGENTA),
        _c(f"  routes: {_format_routes(diag.get('llm_routes'))}", _YELLOW),
    ]
    fb_lines = _format_route_fallbacks(diag.get("llm_routes"))
    if fb_lines:
        lines.append(_c("  fallback chain:", _YELLOW))
        lines.extend(fb_lines)
        cooldowns = diag.get("provider_cooldowns_s")
        if not isinstance(cooldowns, dict) or not cooldowns:
            try:
                from engine.llm_router.cooldowns import active_cooldowns

                cooldowns = active_cooldowns()
            except Exception:
                cooldowns = {}
        if isinstance(cooldowns, dict) and cooldowns:
            bits = [f"{prov}={int(rem)}s" for prov, rem in sorted(cooldowns.items())]
            lines.append(_c(f"    cooldowns: {', '.join(bits)}", _DIM))
    lines.extend([
        f"  stages: referee={stages.get('referee')} intent={stages.get('intent')} "
        f"narrator={stages.get('narrator')} analyst={stages.get('analyst')}",
    ])

    lines.append(_c("  player:", _GREEN, _BOLD))
    lines.extend(_indent_block(_clip(user_input, 1200)))

    npc = str(diag.get("npc_decisions_raw") or "").strip()
    if not npc and isinstance(diag.get("npc_decisions_parsed"), dict):
        npc = str(diag.get("npc_decisions_parsed") or "").strip()
    if npc and npc != "{}":
        lines.append(_c("  intent:", _YELLOW))
        lines.extend(_indent_block(_clip(npc, 600)))

    narr = narration or res.get("narration_text") or ""
    if diag.get("command_mode"):
        lines.append(_c("  command:", _CYAN, _BOLD))
        cmd_panels = res.get("panels") or diag.get("command_panels") or []
        cmd_text = []
        for p in cmd_panels:
            if isinstance(p, dict) and str(p.get("text") or "").strip():
                cmd_text.append(str(p.get("text")).strip())
        if cmd_text:
            lines.extend(_indent_block(_clip("\n".join(cmd_text), 800)))
        else:
            lines.extend(_indent_block("(no output)"))
    raw_narr = str(diag.get("raw_response") or diag.get("narrator_raw") or "").strip()
    narr_label = "narration (canonical):"
    if raw_narr and _normalize_turn_console_narration(raw_narr) != _normalize_turn_console_narration(
        narr
    ):
        lines.append(_c("  narrator raw:", _DIM, _BOLD))
        lines.extend(_indent_block(_clip(raw_narr, 1200)))
        narr_label = "narration (canonical):"
    lines.append(_c(f"  {narr_label}", _WHITE, _BOLD))
    if narr.strip():
        lines.extend(_indent_block(_clip(narr, 2500)))
    elif not diag.get("command_mode"):
        lines.extend(_indent_block("(empty)"))
    else:
        lines.extend(_indent_block("(skipped — mechanical command)"))

    lines.extend(_format_starting_scenario(diag.get("starting_scenario_preview")))
    lines.extend(_format_few_shot(diag.get("narration_few_shot")))
    lines.extend(_format_memory(diag.get("memory_retrieval")))
    lines.extend(_format_analyst(diag))

    rail = diag.get("turn_rail")
    if isinstance(rail, list) and rail:
        bits = []
        for chip in rail:
            if isinstance(chip, dict):
                bits.append(f"{chip.get('id')}={'ran' if chip.get('ran') else chip.get('reason') or 'skip'}")
        if bits:
            lines.append(f"  rail: {', '.join(bits)}")

    if res.get("error") or diag.get("error_type"):
        lines.append(_c(f"  error: {res.get('error') or diag.get('error_type')}", _RED, _BOLD))

    lines.append(_c("═" * 64, _DIM, _MAGENTA))
    lines.append("")
    return lines


def log_turn_console(
    *,
    user_input: str = "",
    narration: str = "",
    diagnostics: Optional[Dict[str, Any]] = None,
    result: Optional[Dict[str, Any]] = None,
) -> None:
    if not turn_console_enabled():
        return
    lines = format_turn_console_lines(
        user_input=user_input,
        narration=narration,
        diagnostics=diagnostics,
        result=result,
    )
    # Print like [PIPELINE] lines so it always shows next to uvicorn access logs,
    # independent of logger level configuration.
    _emit_console("\n".join(lines))


def log_deferred_analyst_console(
    *,
    turn_no: int,
    user_input: str = "",
    diagnostics: Optional[Dict[str, Any]] = None,
    merged: bool = False,
    outcome: str = "complete",
    elapsed_ms: Optional[int] = None,
) -> None:
    """Second-chance turn dump when the background analyst worker finishes.

    The main ``log_turn_console`` run at HTTP response time only shows
    ``deferred=True``; this block prints extractions and merge outcome.
    """
    if not turn_console_enabled():
        return
    diag = dict(diagnostics or {})
    pipe = diag.get("analyst_pipeline") if isinstance(diag.get("analyst_pipeline"), dict) else {}
    tok = pipe.get("analyst_tokens") if isinstance(pipe.get("analyst_tokens"), dict) else {}
    timing_bit = ""
    if elapsed_ms is not None and elapsed_ms >= 0:
        timing_bit = f"  wall={int(elapsed_ms)}ms"
    if tok:
        by_task = tok.get("by_task") if isinstance(tok.get("by_task"), dict) else {}
        a_row = by_task.get("analyst") if isinstance(by_task.get("analyst"), dict) else {}
        c_row = by_task.get("classifier") if isinstance(by_task.get("classifier"), dict) else {}
        timing_bit += (
            f"  tokens analyst={a_row.get('prompt_tokens', 0)}P/"
            f"{a_row.get('completion_tokens', 0)}C"
            f" classifier={c_row.get('prompt_tokens', 0)}P/"
            f"{c_row.get('completion_tokens', 0)}C"
        )
    header = (
        f"ANALYST BACKGROUND  turn #{int(turn_no)}  "
        f"outcome={outcome}  merged={'yes' if merged else 'no'}"
        f"{timing_bit}"
    )
    lines = [
        "",
        _c("─" * 64, _DIM, _CYAN),
        _c(f"  {header}", _BOLD, _GREEN if merged else _YELLOW),
        _c("─" * 64, _DIM, _CYAN),
    ]
    if user_input.strip():
        lines.append(_c("  player (turn):", _GREEN, _BOLD))
        lines.extend(_indent_block(_clip(user_input, 400)))
    lines.extend(_format_analyst(diag))
    py_vitals = diag.get("python_vitals")
    if isinstance(py_vitals, dict) and py_vitals.get("applied"):
        lines.append(f"  python_vitals: {py_vitals.get('applied')}")
    vitals = diag.get("vitals_applied")
    if isinstance(vitals, dict) and vitals:
        lines.append(f"  vitals_applied: {vitals}")
    lines.append(_c("─" * 64, _DIM, _CYAN))
    lines.append("")
    _emit_console("\n".join(lines))
