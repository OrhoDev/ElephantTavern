"""Turn log hygiene: three jobs on the same ``turn_log`` rows.

1. **Client** — ``sanitize_turn_log_for_client`` / ``_sanitize_turn_entry_for_client``:
   strip ``_runtime``, resolve portraits, attach slim ``state_proof``, and drop heavy
   diagnostics on older turns before API responses.

2. **Persist** — ``sanitize_turn_log_for_persistence``: deep-copy entries for durable
   saves, strip prompt dumps, keep disk-safe ``_runtime`` snapshots on recent turns.

3. **Live prune** — ``prune_live_turn_log_runtime``: drop in-RAM ``_runtime`` from
   older turn_log rows between turns (autosave still persists recent snapshots).
"""
from __future__ import annotations

import copy
from typing import Any, Dict, List, Optional

from api.validators import default_world_slug as _default_world_slug

_PROMPT_DUMP_KEYS = ("narration_prompt", "decision_prompt", "prompt_blocks", "system_prompt")


# Only the debug panels show these, and only for the newest turns. They were most of a
# long story's save, which is written again on every turn.
FULL_DIAGNOSTICS_TURNS = 10
_DEBUG_ONLY_DIAGNOSTICS = (
    "analyst_retrieval", "injected_state", "llm_raw_responses", "llm_routes", "narration_format_shadow",
    "narrator_reasoning", "narrator_system", "nce", "player_turn_ingest", "prompt_budget", "prompt_build_ms",
    "raw_response", "referenced_entities", "retrieval", "social_stage", "stage_timing_ms",
    "tagged_narration_canonical", "token_economy", "waterfall",
)
_DEBUG_ONLY_CONTEXT = ("_narrator_prompt_parts", "_last_nce_debug", "_last_injected_state")


def _drop_debug_diagnostics(entry: Dict[str, Any]) -> None:
    drafts = entry.get("drafts")
    for row in [entry, *(drafts if isinstance(drafts, list) else [])]:
        diagnostics = row.get("diagnostics") if isinstance(row, dict) else None
        if isinstance(diagnostics, dict):
            for key in _DEBUG_ONLY_DIAGNOSTICS:
                diagnostics.pop(key, None)


def _strip_prompt_dumps(obj: Any) -> None:
    if not isinstance(obj, dict):
        return
    for key in _PROMPT_DUMP_KEYS:
        obj.pop(key, None)
    diagnostics = obj.get("diagnostics")
    if isinstance(diagnostics, dict):
        for key in _PROMPT_DUMP_KEYS:
            diagnostics.pop(key, None)
    drafts = obj.get("drafts")
    if isinstance(drafts, list):
        for draft in drafts:
            _strip_prompt_dumps(draft)


def _context_for_runtime_snapshot(ctx: Dict[str, Any]) -> Dict[str, Any]:
    """Persistable context slice for turn runtime (no live sqlite handles)."""
    if not isinstance(ctx, dict):
        return {}
    sm = ctx.get("state_manager")
    world_name = _default_world_slug()
    if sm is not None and hasattr(sm, "world_name") and str(sm.world_name or "").strip():
        world_name = str(sm.world_name).strip()
    elif isinstance(ctx.get("_rehydrate_world"), str) and ctx["_rehydrate_world"].strip():
        world_name = ctx["_rehydrate_world"].strip()
    stripped = {k: v for k, v in ctx.items() if k != "state_manager" and k not in _DEBUG_ONLY_CONTEXT}
    out = copy.deepcopy(stripped)
    out["_rehydrate_world"] = world_name
    return out


def _clone_runtime_dict(runtime: Dict[str, Any]) -> Dict[str, Any]:
    """Copy a turn runtime blob without deep-copying sqlite-backed state managers."""
    if not isinstance(runtime, dict):
        return {}
    return {
        "turn": int(runtime.get("turn") or 0),
        "user_input": str(runtime.get("user_input") or ""),
        "pre_context": _context_for_runtime_snapshot(runtime.get("pre_context") or {}),
        "draft_contexts": [
            _context_for_runtime_snapshot(c)
            for c in (runtime.get("draft_contexts") or [])
            if isinstance(c, dict)
        ],
        "degraded": bool(runtime.get("degraded")),
    }


def _sanitize_runtime_for_persistence(runtime: Dict[str, Any]) -> Dict[str, Any]:
    """Disk-safe runtime blob (no state_manager handles, no prompt dumps)."""
    if not isinstance(runtime, dict):
        return {}
    out = _clone_runtime_dict(runtime)
    _strip_prompt_dumps(out)
    pre = out.get("pre_context")
    if isinstance(pre, dict):
        _strip_prompt_dumps(pre)
    for ctx in out.get("draft_contexts") or []:
        if isinstance(ctx, dict):
            _strip_prompt_dumps(ctx)
    return out


def sanitize_turn_log_for_persistence(turn_log: list[Dict[str, Any]]) -> list[Dict[str, Any]]:
    """Drop prompt dumps from the durable turn log; keep per-draft runtime snapshots.

    Recent turns still carrying ``_runtime`` in live RAM (see ``prune_live_turn_log_runtime``)
    are written to disk so load/regen/draft-select can restore slots without guessing
    from live context alone.
    """
    sanitized: list[Dict[str, Any]] = []
    for entry in turn_log or []:
        if not isinstance(entry, dict):
            continue
        row = copy.deepcopy(entry)
        runtime = row.pop("_runtime", None)
        if isinstance(runtime, dict) and runtime:
            row["_runtime"] = _sanitize_runtime_for_persistence(runtime)
        _strip_prompt_dumps(row)
        sanitized.append(row)
    return sanitized


def prune_live_turn_log_runtime(turn_log: Any, *, keep_last: Optional[int] = None) -> None:
    """Drop in-RAM ``_runtime`` from older turn_log entries before autosave.

    The latest ``keep_last`` rows keep snapshots for regen; autosave persists those
    blobs on disk. Older rows rely on ``drafts[i]`` fields + coerce rebuild.
    Turns further back than ``FULL_DIAGNOSTICS_TURNS`` also lose what only the debug
    panels show.
    """
    if not isinstance(turn_log, list):
        return
    from engine.memory.replay import DENSE_RETENTION_TURNS

    keep = DENSE_RETENTION_TURNS if keep_last is None else int(keep_last)
    if keep < 1:
        keep = 1
    cutoff = max(0, len(turn_log) - keep)
    for i in range(cutoff):
        entry = turn_log[i]
        if isinstance(entry, dict):
            entry.pop("_runtime", None)
    for entry in turn_log[: max(0, len(turn_log) - FULL_DIAGNOSTICS_TURNS)]:
        if isinstance(entry, dict):
            _drop_debug_diagnostics(entry)


def _attach_state_proof(row: Dict[str, Any]) -> Dict[str, Any]:
    """Write state_proof onto the turn and each draft from their diagnostics."""
    from api.init_runtime import build_state_proof

    out = dict(row)
    diag = out.get("diagnostics")
    if isinstance(diag, dict):
        out["state_proof"] = build_state_proof(diag)
    drafts = out.get("drafts")
    if isinstance(drafts, list):
        next_drafts: List[Any] = []
        for d in drafts:
            if not isinstance(d, dict):
                next_drafts.append(d)
                continue
            dd = dict(d)
            draft_diag = dd.get("diagnostics")
            if isinstance(draft_diag, dict):
                dd["state_proof"] = build_state_proof(draft_diag)
            # Do not copy the turn-level proof onto sibling drafts — that leaks
            # "Now at …" place receipts across takes that never moved.
            next_drafts.append(dd)
        out["drafts"] = next_drafts
    return out


def _strip_heavy_client_diagnostics(row: Dict[str, Any], *, keep: bool) -> Dict[str, Any]:
    if keep:
        return row
    out = dict(row)
    out.pop("diagnostics", None)
    drafts = out.get("drafts")
    if isinstance(drafts, list):
        cleaned: List[Any] = []
        for d in drafts:
            if not isinstance(d, dict):
                cleaned.append(d)
                continue
            dd = dict(d)
            dd.pop("diagnostics", None)
            cleaned.append(dd)
        out["drafts"] = cleaned
    return out


def _sanitize_turn_entry_for_client(
    entry: Any,
    *,
    world_id: str,
    latest_no: int,
    strip_heavy_diagnostics: bool = True,
) -> Any:
    from api.init_runtime import sanitize_characters_for_client, turn_engine_number

    if not isinstance(entry, dict):
        return entry
    row = dict(entry)
    row.pop("_runtime", None)
    if isinstance(row.get("characters"), list):
        row["characters"] = sanitize_characters_for_client(row["characters"], world_id)
    drafts = row.get("drafts")
    if isinstance(drafts, list):
        row["drafts"] = [
            (
                {
                    **d,
                    "characters": sanitize_characters_for_client(d["characters"], world_id),
                }
                if isinstance(d, dict) and isinstance(d.get("characters"), list)
                else d
            )
            for d in drafts
        ]
    row = _attach_state_proof(row)
    if strip_heavy_diagnostics:
        return _strip_heavy_client_diagnostics(
            row,
            keep=turn_engine_number(row) == latest_no,
        )
    return row


def sanitize_turn_log_for_client(
    turn_log: List[Dict[str, Any]], world_id: str = ""
) -> List[Dict[str, Any]]:
    """Strip dead portrait URLs from turn snapshots before sending to the client."""
    from api.init_runtime import turn_engine_number

    rows = list(turn_log or [])
    latest_no = max((turn_engine_number(e) for e in rows if isinstance(e, dict)), default=0)
    return [
        _sanitize_turn_entry_for_client(
            entry,
            world_id=world_id,
            latest_no=latest_no,
            strip_heavy_diagnostics=False,
        )
        for entry in rows
    ]