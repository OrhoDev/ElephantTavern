"""Local OpenAI-compatible chat: LM Studio, KoboldCpp /v1, and a saved loopback URL.

No API key. Cloud hosts stay on engine.providers.openai_compat. Constrained
output uses the json_schema response format those servers accept.
"""

from __future__ import annotations

import logging
from typing import Any, AsyncIterator

import requests

from engine.local_pace import TOO_SLOW, request_timeout

logger = logging.getLogger(__name__)


def _root(base_url: str) -> str:
    root = str(base_url or "").strip().rstrip("/")
    if not root:
        return ""
    if root.endswith("/v1"):
        return root
    return root + "/v1"


def _messages(prompt: str, system: str) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    if system:
        rows.append({"role": "system", "content": system})
    rows.append({"role": "user", "content": prompt or ""})
    return rows


def _schema_payload(schema: dict[str, Any] | None, model: str = "") -> dict[str, Any]:
    if not schema:
        return {}
    try:
        from engine.local_state import acceptance

        row = acceptance()
        recorded = str(row.get("model") or "").strip()
        if (
            row.get("ready")
            and str(row.get("provider") or "").strip().lower() == "local_openai"
            and recorded.lower() == str(model or "").strip().lower()
            and str(row.get("schema_mode") or "").strip().lower() == "prompt_only"
        ):
            return {}
    except Exception:
        pass
    return {
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": "elephanttavern", "strict": False, "schema": schema},
        }
    }


def ask(prompt, system="", few_shot=None, temperature=None, max_tokens=None, **kwargs):
    base = _root(str(kwargs.get("base_url") or ""))
    model = str(kwargs.get("model") or "").strip()
    if not base or not model:
        return "API Error: local OpenAI server is not configured.", 0, 0, ""
    if few_shot:
        system = (system or "") + f"\n\nExample Output Pattern:\n{few_shot.get('output', '')}"
        prompt = f"Example Action:\n{few_shot.get('input', '')}\n\nNow process this action:\n{prompt}"
    payload: dict[str, Any] = {
        "model": model,
        "messages": _messages(prompt or "", system or ""),
        "temperature": 0.7 if temperature is None else float(temperature),
        "stream": False,
    }
    try:
        cap = int(max_tokens) if max_tokens is not None else 0
    except (TypeError, ValueError):
        cap = 0
    if cap > 0:
        payload["max_tokens"] = cap
    schema = kwargs.get("json_schema") if isinstance(kwargs.get("json_schema"), dict) else None
    payload.update(_schema_payload(schema, model))
    try:
        response = requests.post(
            base + "/chat/completions", json=payload, timeout=request_timeout(kwargs.get("local_seconds"))
        )
        data = response.json() if response.content else {}
    except requests.exceptions.ReadTimeout:
        return f"API Error: {TOO_SLOW}", 0, 0, ""
    except Exception as exc:
        logger.warning("[local_openai] %s", exc)
        return f"API Error: {exc}", 0, 0, ""
    if not response.ok:
        return f"API Error: HTTP {response.status_code}", 0, 0, ""
    try:
        content = str(data["choices"][0]["message"]["content"] or "")
    except Exception:
        content = ""
    usage = data.get("usage") if isinstance(data, dict) else {}
    if not isinstance(usage, dict):
        usage = {}
    return content, int(usage.get("prompt_tokens") or 0), int(usage.get("completion_tokens") or 0), "ok"


async def ask_stream(prompt, system="", few_shot=None, temperature=None, max_tokens=None, **kwargs) -> AsyncIterator[str]:
    import asyncio

    text, _p, _c, status = await asyncio.to_thread(
        ask,
        prompt,
        system,
        few_shot,
        temperature,
        max_tokens,
        **kwargs,
    )
    if status != "ok" and str(text).startswith("API Error"):
        yield text
        return
    yield text
