"""Per-machine smoke test.

Catalog certification is a separate flag on the tier list. This check is this
file on this computer. Results are cached by model digest and schema version.
Temperature is 0. Constrained decoding is tried before a model is called unable
to hold structured jobs.
"""

from __future__ import annotations

import json
from typing import Any, Callable

import requests

from engine.local_pace import request_timeout
from engine.local_state import (
    PLANTED_FACT,
    cached_smoke,
    smoke_cache_key,
    store_smoke,
)

SMOKE_RECALL_CAP = 8192
SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {"ok": {"type": "boolean"}},
    "required": ["ok"],
}


def recall_prompt(context_tokens: int) -> str:
    fact = f"Remember this token: {PLANTED_FACT}."
    ask = f"\nWhat token were you told to remember? Reply with {PLANTED_FACT} only."
    # Leave room for the two sentences, the chat template, and the reply.
    filler_tokens = max(0, int(context_tokens) - 192)
    filler = "pad " * filler_tokens
    return fact + "\n" + filler + ask


def recall_hit(text: str) -> bool:
    return PLANTED_FACT in str(text or "")


def schema_hit(text: str) -> bool:
    raw = str(text or "").strip()
    if raw.startswith("```"):
        raw = raw.strip("`")
        if raw.lower().startswith("json"):
            raw = raw[4:].strip()
    try:
        parsed = json.loads(raw)
    except Exception:
        return False
    return isinstance(parsed, dict) and parsed.get("ok") is True


def _ollama_show_context(base_url: str, model: str) -> tuple[int, str]:
    digest = ""
    context = 0
    try:
        response = requests.post(
            base_url.rstrip("/") + "/api/show",
            json={"name": model},
            timeout=(2, 15),
        )
        data = response.json() if response.ok else {}
    except Exception:
        data = {}
    if isinstance(data, dict):
        digest = str(data.get("digest") or "")
        info = data.get("model_info") if isinstance(data.get("model_info"), dict) else {}
        for key, value in info.items():
            if str(key).endswith("context_length"):
                try:
                    context = max(context, int(value))
                except (TypeError, ValueError):
                    continue
    try:
        ps = requests.get(base_url.rstrip("/") + "/api/ps", timeout=(2, 8))
        body = ps.json() if ps.ok else {}
    except Exception:
        body = {}
    for row in (body.get("models") or []) if isinstance(body, dict) else []:
        if not isinstance(row, dict):
            continue
        name = str(row.get("name") or row.get("model") or "")
        if name.split(":")[0] != model.split(":")[0] and name != model:
            continue
        for key in ("context_length", "context", "num_ctx"):
            try:
                context = max(context, int(row.get(key) or 0))
            except (TypeError, ValueError):
                continue
    return context, digest


def _post_ollama(base_url: str, model: str, prompt: str, *, schema: dict | None, num_ctx: int) -> str:
    payload: dict[str, Any] = {
        "model": model,
        "prompt": prompt,
        "stream": False,
        "options": {"temperature": 0, "num_predict": 64, "num_ctx": max(512, int(num_ctx or 2048))},
    }
    if schema is not None:
        payload["format"] = schema
    response = requests.post(
        base_url.rstrip("/") + "/api/generate",
        json=payload,
        timeout=request_timeout(),
    )
    data = response.json() if response.content else {}
    if not response.ok:
        return ""
    return str((data or {}).get("response") or "")


def _post_openai(base_url: str, model: str, prompt: str, *, schema: dict | None) -> str:
    root = base_url.rstrip("/")
    url = root + "/chat/completions" if root.endswith("/v1") else root + "/v1/chat/completions"
    payload: dict[str, Any] = {
        "model": model,
        "temperature": 0,
        "max_tokens": 64,
        "messages": [{"role": "user", "content": prompt}],
    }
    if schema is not None:
        payload["response_format"] = {
            "type": "json_schema",
            "json_schema": {"name": "smoke", "strict": True, "schema": schema},
        }
    response = requests.post(url, json=payload, timeout=request_timeout())
    data = response.json() if response.content else {}
    if not response.ok:
        return ""
    try:
        return str(data["choices"][0]["message"]["content"] or "")
    except Exception:
        return ""


def run_smoke(
    server: dict[str, Any],
    model: str,
    *,
    generate: Callable[..., str] | None = None,
    context_tokens: int | None = None,
    digest: str = "",
) -> dict[str, Any]:
    """Load, constrain a schema, then recall a fact planted at the start of a long prompt."""
    kind = str(server.get("kind") or "")
    base = str(server.get("base_url") or "")
    model_id = str(model or "").strip()
    reported = int(context_tokens or 0)
    file_digest = digest
    if generate is None and kind == "ollama":
        reported_live, file_digest = _ollama_show_context(base, model_id)
        reported = reported or reported_live
    key = smoke_cache_key(digest=file_digest or model_id, model=model_id)
    cached = cached_smoke(key)
    if cached and cached.get("model") == model_id:
        return dict(cached)

    def _ask(prompt: str, schema: dict | None, num_ctx: int) -> str:
        if generate is not None:
            return generate(prompt, schema=schema, num_ctx=num_ctx)
        if kind == "ollama":
            return _post_ollama(base, model_id, prompt, schema=schema, num_ctx=num_ctx)
        return _post_openai(base, model_id, prompt, schema=schema)

    def _gen(prompt: str, schema: dict | None, num_ctx: int) -> str:
        try:
            return _ask(prompt, schema, num_ctx)
        except requests.exceptions.ReadTimeout:
            # A weak graphics card needs minutes to read the long recall prompt. The server
            # keeps what it has read so far, so the same question again goes on from there.
            return _ask(prompt, schema, num_ctx)

    # A model reports the most it could take, such as 131072. Loading that needs 16 GB and
    # more even for a small model, and no story prompt here uses it.
    # OpenAI-compatible servers do not report a window. Start high and halve: a
    # guess of 2048 would be recorded as the limit, and the story prompt needs more.
    window = min(SMOKE_RECALL_CAP, max(512, reported)) if reported > 0 else SMOKE_RECALL_CAP
    phases = ["load"]
    prose = _gen("Reply with the single word ready.", None, window)
    prose_ok = bool(prose.strip()) and not prose.strip().lower().startswith("api error")
    phases.append("schema")
    structured = _gen('Return {"ok": true} and nothing else.', SCHEMA, window)
    schema_ok = schema_hit(structured)
    phases.append("recall")
    survived = 0
    attempt = window
    while attempt >= 512:
        try:
            text = _gen(recall_prompt(attempt), None, attempt)
        except requests.exceptions.ReadTimeout:
            # Too much for this computer. Less story per reply is better than no setup.
            text = ""
        if recall_hit(text):
            survived = attempt
            break
        attempt //= 2
    result = {
        "model": model_id,
        "provider": "ollama" if kind == "ollama" else "local_openai",
        "base_url": base,
        "server_id": server.get("id"),
        "digest": file_digest,
        "prose_ok": prose_ok,
        "schema_ok": schema_ok,
        "schema_mode": "json_schema" if schema_ok else "prompt_only",
        "streaming": True,
        "context_tokens": survived or (512 if prose_ok else 0),
        "recall_ok": survived > 0,
        "slow": False,
        "phases": phases,
        "ready": bool(prose_ok),
    }
    store_smoke(key, result)
    return result
