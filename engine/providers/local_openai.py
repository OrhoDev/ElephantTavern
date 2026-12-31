"""Local OpenAI-compatible chat: LM Studio, KoboldCpp /v1, and a saved loopback URL.

No API key. Cloud hosts stay on engine.providers.openai_compat. Constrained
output uses the json_schema response format those servers accept.
"""

from __future__ import annotations

import json
import logging
from typing import Any, AsyncIterator

import httpx
import requests

from engine.local_pace import TOO_SLOW, request_timeout

logger = logging.getLogger(__name__)

NOT_SET_UP = "API Error: local OpenAI server is not configured."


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


def _payload(prompt, system, few_shot, temperature, max_tokens, kwargs) -> dict[str, Any]:
    if few_shot:
        system = (system or "") + f"\n\nExample Output Pattern:\n{few_shot.get('output', '')}"
        prompt = f"Example Action:\n{few_shot.get('input', '')}\n\nNow process this action:\n{prompt}"
    model = str(kwargs.get("model") or "").strip()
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
    return payload


def _usage(data: Any) -> tuple[int, int]:
    usage = data.get("usage") if isinstance(data, dict) else {}
    if not isinstance(usage, dict):
        usage = {}
    return int(usage.get("prompt_tokens") or 0), int(usage.get("completion_tokens") or 0)


def ask(prompt, system="", few_shot=None, temperature=None, max_tokens=None, **kwargs):
    base = _root(str(kwargs.get("base_url") or ""))
    if not base or not str(kwargs.get("model") or "").strip():
        return NOT_SET_UP, 0, 0, ""
    payload = _payload(prompt, system, few_shot, temperature, max_tokens, kwargs)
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
    return (content, *_usage(data), "ok")


async def ask_stream(prompt, system="", few_shot=None, temperature=None, max_tokens=None, **kwargs) -> AsyncIterator[str]:
    from engine.llm_router import set_last_stream_usage
    from engine.providers.stream_lines import post_local

    base = _root(str(kwargs.get("base_url") or ""))
    if not base or not str(kwargs.get("model") or "").strip():
        yield NOT_SET_UP
        return
    payload = _payload(prompt, system, few_shot, temperature, max_tokens, kwargs)
    payload.update(stream=True, stream_options={"include_usage": True})
    tokens = (0, 0)
    try:
        async with post_local(
            base + "/chat/completions", payload, request_timeout(kwargs.get("local_seconds"))
        ) as response:
            if response.status_code != 200:
                yield f"API Error: HTTP {response.status_code}"
                return
            async for line in response.aiter_lines():
                # A server that cannot stream answers with one plain JSON line.
                data = line[5:].strip() if line.startswith("data:") else line.strip()
                if data == "[DONE]":
                    break
                try:
                    chunk = json.loads(data)
                except json.JSONDecodeError:
                    continue
                if not isinstance(chunk, dict):
                    continue
                if chunk.get("error"):
                    yield f"API Error: {chunk['error']}"
                    return
                tokens = _usage(chunk) if chunk.get("usage") else tokens
                choice = (chunk.get("choices") or [{}])[0]
                text = (choice.get("delta") or choice.get("message") or {}).get("content")
                if text:
                    yield str(text)
        set_last_stream_usage(*tokens)
    except httpx.ReadTimeout:
        yield f"API Error: {TOO_SLOW}"
    except httpx.HTTPError as exc:
        logger.warning("[local_openai] %s: %s", type(exc).__name__, exc)
        yield f"API Error: {type(exc).__name__}: {exc}"
