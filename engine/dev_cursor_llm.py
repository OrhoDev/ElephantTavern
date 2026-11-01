"""Dev-only Cursor SDK backend for narrator/analyst (opt-in via env)."""

from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

logger = logging.getLogger(__name__)

_ALLOWED_TASKS = frozenset({"narrator", "analyst", "architect", "style_steering"})
_TRUTHY = frozenset({"1", "true", "yes", "on"})
_PROJECT_ROOT = Path(__file__).resolve().parent.parent

_BRIDGE_COOLDOWN_UNTIL: float = 0.0

_FAST_PREAMBLE = (
    "Completion-only: answer from the message below. "
    "Do not search the repo, list files, or run tools unless explicitly required.\n\n"
)


def _env_truthy(name: str, *, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None or str(raw).strip() == "":
        return default
    return str(raw).strip().lower() in _TRUTHY


def _cursor_api_key() -> str:
    try:
        from engine.keys import get_key

        return str(get_key("CURSOR_API_KEY") or "").strip()
    except Exception:
        return str(os.environ.get("CURSOR_API_KEY") or "").strip()


def cursor_dev_llm_configured() -> bool:
    if not _env_truthy("ET_ALLOW_DEV_CURSOR_LLM"):
        return False
    return bool(_cursor_api_key())


def cursor_dev_llm_enabled(task: str) -> bool:
    if str(task or "").strip().lower() not in _ALLOWED_TASKS:
        return False
    return cursor_dev_llm_configured()


def cursor_dev_primary() -> bool:
    return cursor_dev_llm_configured() and _env_truthy("ET_CURSOR_LLM_PRIMARY")


def cursor_dev_model_id(task: str = "") -> str:
    """Per-task model. Analyst uses the narrator class unless overridden."""
    t = str(task or "").strip().lower()
    if t in ("analyst", "architect"):
        return (
            os.environ.get("ET_CURSOR_LLM_MODEL_ANALYST")
            or os.environ.get("ET_CURSOR_LLM_MODEL_NARRATOR")
            or os.environ.get("ET_CURSOR_LLM_MODEL")
            or "auto"
        ).strip() or "auto"
    if t == "narrator":
        return (
            os.environ.get("ET_CURSOR_LLM_MODEL_NARRATOR")
            or os.environ.get("ET_CURSOR_LLM_MODEL")
            or "auto"
        ).strip() or "auto"
    if t == "style_steering":
        return (
            os.environ.get("ET_CURSOR_LLM_MODEL_STYLE_STEERING")
            or os.environ.get("ET_CURSOR_LLM_MODEL_ANALYST")
            or os.environ.get("ET_CURSOR_LLM_MODEL")
            or "composer-2.5"
        ).strip() or "composer-2.5"
    return (os.environ.get("ET_CURSOR_LLM_MODEL") or "auto").strip() or "auto"


def _use_subprocess_isolation() -> bool:
    explicit = str(os.environ.get("ET_CURSOR_LLM_SUBPROCESS") or "").strip().lower()
    if explicit in ("0", "false", "no", "off"):
        return False
    if explicit in ("1", "true", "yes", "on"):
        return True
    return os.name == "nt"


def _use_worker_pool() -> bool:
    if not _use_subprocess_isolation():
        return False
    return _env_truthy("ET_CURSOR_LLM_WORKER_POOL", default=True)


def _fast_mode() -> bool:
    return _env_truthy("ET_CURSOR_LLM_FAST", default=False)


def cursor_dev_status_line() -> str:
    if not _env_truthy("ET_ALLOW_DEV_CURSOR_LLM"):
        return "cursor_dev=off (set ET_ALLOW_DEV_CURSOR_LLM=1)"
    if not _cursor_api_key():
        return "cursor_dev=off (CURSOR_API_KEY missing)"
    try:
        import cursor_sdk  # noqa: F401
    except ImportError:
        return "cursor_dev=blocked (pip install cursor-sdk)"
    pool = "pool" if _use_worker_pool() else ("subprocess" if _use_subprocess_isolation() else "inprocess")
    return (
        f"cursor_dev=armed router=off narrator={cursor_dev_model_id('narrator')} "
        f"analyst={cursor_dev_model_id('analyst')} "
        f"architect={cursor_dev_model_id('architect')} pool={pool} fast={_fast_mode()}"
    )


def _mark_bridge_cooldown(seconds: float = 90.0) -> None:
    global _BRIDGE_COOLDOWN_UNTIL
    _BRIDGE_COOLDOWN_UNTIL = time.monotonic() + max(5.0, float(seconds))


def _bridge_on_cooldown() -> bool:
    return time.monotonic() < _BRIDGE_COOLDOWN_UNTIL


def _run_result_text(result: Any) -> str:
    if result is None:
        return ""
    for attr in ("result", "text", "output"):
        val = getattr(result, attr, None)
        if val is not None and str(val).strip():
            return str(val).strip()
    return str(result).strip()


def _build_agent_body(
    task: str,
    prompt: str,
    system: str,
    *,
    max_tokens: Optional[int] = None,
    json_schema: Optional[Dict[str, Any]] = None,
) -> str:
    body = str(prompt or "").strip()
    if system:
        body = f"{system.strip()}\n\n---\n\n{body}"
    if json_schema:
        body += (
            "\n\nReturn ONLY valid JSON matching the requested schema. "
            "No markdown fences or commentary."
        )
    if max_tokens:
        body += f"\n\n(Keep completion under ~{int(max_tokens)} tokens.)"
    if _fast_mode() and not json_schema:
        body = _FAST_PREAMBLE + body
    task_l = str(task or "").strip().lower()
    if task_l == "analyst":
        body = (
            "Extract durable simulation deltas only. Output JSON only.\n\n" + body
        )
    elif task_l == "architect":
        body = (
            "Studio Architect extraction only. Return JSON only. "
            "Use names that appear in the source.\n\n" + body
        )
    return body


def cursor_dev_ask_inprocess(
    task: str,
    prompt: str,
    system: str = "",
    *,
    max_tokens: Optional[int] = None,
    json_schema: Optional[Dict[str, Any]] = None,
    cwd: str = "",
) -> Tuple[str, int, int, str, Dict[str, Any]]:
    """Run Cursor Agent in this process (worker subprocess or tests)."""
    t0 = time.monotonic()
    meta: Dict[str, Any] = {}
    body = _build_agent_body(
        task, prompt, system, max_tokens=max_tokens, json_schema=json_schema
    )
    work_cwd = str(cwd or os.getcwd()).strip() or os.getcwd()
    model = cursor_dev_model_id(task)
    api_key = _cursor_api_key()

    from engine.cursor_sdk_bridge_win import patch_cursor_bridge_discovery_on_windows

    patch_cursor_bridge_discovery_on_windows()

    try:
        from cursor_sdk import Agent, AgentOptions, CloudAgentOptions, CloudRepository, LocalAgentOptions, Client
    except ImportError:
        return (
            "ERROR: cursor-sdk not installed (pip install cursor-sdk for dev Cursor LLM)",
            0,
            0,
            "cursor_sdk_missing",
            meta,
        )

    options_kw: Dict[str, Any] = {
        "api_key": api_key,
        "model": model,
        "disallowed_tools": [
            "shell",
            "edit",
            "delete",
            "piWrite",
            "piBash",
            "piEdit",
            "applyAgentDiff",
            "createAgent",
            "writeCanvas",
            "writeShellStdin",
            "grep",
            "glob",
            "semSearch",
            "read",
            "ls",
        ],
    }
    runtime = (os.environ.get("ET_CURSOR_LLM_RUNTIME") or "local").strip().lower() or "local"
    repo_url = str(os.environ.get("ET_CURSOR_CLOUD_REPO_URL") or "").strip()
    if runtime == "cloud" and repo_url:
        ref = str(os.environ.get("ET_CURSOR_CLOUD_REPO_REF") or "main").strip() or "main"
        options_kw["cloud"] = CloudAgentOptions(
            repos=[CloudRepository(url=repo_url, starting_ref=ref)],
        )
    else:
        options_kw["local"] = LocalAgentOptions(cwd=work_cwd)

    try:
        bridge_t0 = time.monotonic()
        stream_timeout = float(os.environ.get("ET_CURSOR_LLM_STREAM_TIMEOUT_S") or "900")
        with Client.launch_bridge(
            workspace=work_cwd,
            client_timeout=stream_timeout,
            allow_api_key_env_fallback=True,
        ) as client:
            meta["bridge_ms"] = int((time.monotonic() - bridge_t0) * 1000)
            run_t0 = time.monotonic()
            result = Agent.prompt(body, AgentOptions(**options_kw), client=client)
            meta["run_ms"] = int((time.monotonic() - run_t0) * 1000)
        text = _run_result_text(result)
        from engine.cursor_dev_usage import usage_from_run_result

        usage = usage_from_run_result(result)
        meta["usage"] = usage
        meta["model"] = model
        meta["duration_ms"] = int((time.monotonic() - t0) * 1000)
    except Exception as exc:
        meta["duration_ms"] = int((time.monotonic() - t0) * 1000)
        return f"ERROR: Cursor dev LLM failed: {exc}", 0, 0, "cursor_dev_error", meta

    if not text:
        return "ERROR: Cursor dev LLM returned empty output", 0, 0, "cursor_dev_empty", meta
    usage = meta.get("usage") or {}
    p_tok = int(usage.get("input_tokens") or max(1, (len(system) + len(prompt)) // 4))
    c_tok = int(usage.get("output_tokens") or max(1, len(text) // 4))
    return text, p_tok, c_tok, "cursor_dev_ok", meta


def _cursor_dev_ask_subprocess(
    task: str,
    prompt: str,
    system: str,
    *,
    max_tokens: Optional[int] = None,
    json_schema: Optional[Dict[str, Any]] = None,
) -> Tuple[str, int, int, str, Dict[str, Any]]:
    if _use_worker_pool():
        try:
            from engine.cursor_dev_llm_pool import ask_via_pool

            return ask_via_pool(
                task,
                prompt,
                system,
                max_tokens=max_tokens,
                json_schema=json_schema,
            )
        except Exception as exc:
            logger.warning("[dev_cursor_llm] worker pool failed (%s); one-shot worker", exc)

    timeout = int(os.environ.get("ET_CURSOR_LLM_TIMEOUT_S") or "900")
    payload = {
        "task": task,
        "prompt": prompt,
        "system": system,
        "max_tokens": max_tokens,
        "json_schema": json_schema,
        "cwd": os.getcwd(),
    }
    env = os.environ.copy()
    root = str(_PROJECT_ROOT)
    existing = env.get("PYTHONPATH") or ""
    env["PYTHONPATH"] = root if not existing else f"{root}{os.pathsep}{existing}"
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUTF8"] = "1"

    kwargs: dict = {
        "args": [sys.executable, "-m", "engine.dev_cursor_llm_worker"],
        "input": json.dumps(payload, ensure_ascii=False) + "\n",
        "capture_output": True,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
        "cwd": root,
        "env": env,
        "timeout": timeout,
    }
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)

    try:
        proc = subprocess.run(**kwargs)
    except subprocess.TimeoutExpired:
        return "ERROR: Cursor dev LLM timed out", 0, 0, "cursor_dev_timeout", {}
    except Exception as exc:
        return f"ERROR: Cursor worker spawn failed: {exc}", 0, 0, "cursor_dev_error", {}

    try:
        line = (proc.stdout or "").strip().splitlines()[-1] if proc.stdout else "{}"
        data = json.loads(line or "{}")
    except json.JSONDecodeError:
        err = (proc.stderr or proc.stdout or "")[:800]
        return f"ERROR: Cursor worker bad JSON: {err}", 0, 0, "cursor_dev_error", {}

    content = str(data.get("content") or "")
    status = str(data.get("status") or "cursor_dev_error")
    meta = data.get("meta") if isinstance(data.get("meta"), dict) else {}
    if status != "cursor_dev_ok":
        logger.error("[dev_cursor_llm] worker status=%s detail=%s", status, content[:500])
    return (
        content,
        int(data.get("p") or 0),
        int(data.get("c") or 0),
        status,
        meta,
    )


def cursor_dev_ask(
    task: str,
    prompt: str,
    system: str = "",
    *,
    max_tokens: Optional[int] = None,
    json_schema: Optional[Dict[str, Any]] = None,
) -> Tuple[str, int, int, str]:
    if not cursor_dev_llm_enabled(task):
        return "ERROR: Cursor dev LLM not enabled", 0, 0, "cursor_dev_disabled"
    if _bridge_on_cooldown():
        return "ERROR: Cursor dev LLM cooling down after bridge failure", 0, 0, "cursor_dev_cooldown"

    logger.warning(
        "[dev_cursor_llm] task=%s model=%s pool=%s",
        task,
        cursor_dev_model_id(task),
        _use_worker_pool(),
    )

    if _use_subprocess_isolation():
        content, p, c, status, meta = _cursor_dev_ask_subprocess(
            task,
            prompt,
            system,
            max_tokens=max_tokens,
            json_schema=json_schema,
        )
    else:
        content, p, c, status, meta = cursor_dev_ask_inprocess(
            task,
            prompt,
            system,
            max_tokens=max_tokens,
            json_schema=json_schema,
        )

    if status != "cursor_dev_ok":
        err_text = str(content or "")
        if status in ("cursor_dev_timeout",) or "Bridge" in err_text or "WinError" in err_text:
            _mark_bridge_cooldown()
        from engine.cursor_dev_usage import record_cursor_dev_call

        record_cursor_dev_call(
            task=task,
            model=cursor_dev_model_id(task),
            ok=False,
            duration_ms=meta.get("duration_ms") if isinstance(meta, dict) else None,
        )
    else:
        from engine.cursor_dev_usage import record_cursor_dev_call

        usage = meta.get("usage") if isinstance(meta, dict) else None
        record_cursor_dev_call(
            task=task,
            model=str((meta or {}).get("model") or cursor_dev_model_id(task)),
            ok=True,
            usage=usage if isinstance(usage, dict) else None,
            duration_ms=(meta or {}).get("duration_ms"),
            bridge_ms=(meta or {}).get("bridge_ms"),
        )
    return content, p, c, status
