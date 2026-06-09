"""
Post-turn memory extraction (tiered LLM + fallbacks) and pinned-memory heuristics.

DEPRECATED FOR PLAY (2026-05). The narrator pipeline no longer calls
``run_post_turn_memory``; the canonical episodic write path is the analyst
stage in :mod:`engine.pipeline` plus background event embedding via
``_embed_and_store_event``. This module remains in the tree for:

- Unit tests that exercise the legacy tiered-write logic.

Adding a second writer to the play loop creates race conditions on the
event log; please route new memory needs through the analyst pipeline.
"""

from __future__ import annotations

import json
import re
from typing import Any, Callable, Dict, List, Optional, Tuple

from engine.memory_keywords import extract_keywords
from engine.memory_store import insert_episodic, insert_procedural, insert_semantic

from engine.memory_embedding import embedding_json, embed_text


def _extract_json_object(text: str) -> Optional[dict]:
    if not text:
        return None
    start = text.find("{")
    if start < 0:
        return None
    depth = 0
    in_str = False
    esc = False
    for i in range(start, len(text)):
        ch = text[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                try:
                    return json.loads(text[start : i + 1])
                except json.JSONDecodeError:
                    return None
    return None


def _tier_prompt(
    tier: str,
    user_input: str,
    narration: str,
    scene: str,
    character_names: str,
) -> Tuple[str, str]:
    sys_a = "You are a memory extraction system for a roleplay engine. Reply with JSON only."
    user_a = f"""Given this exchange:
USER: {user_input}
NARRATION: {narration}
CURRENT SCENE: {scene}
ACTIVE CHARACTERS: {character_names}

Extract memory records. Answer in JSON only, no other text:
{{
  "episodic": "one concise sentence describing what happened this turn, or null",
  "semantic": [
    {{"subject": "", "predicate": "", "object": ""}}
  ],
  "procedural": "any new rule, skill, or constraint revealed this turn, or null",
  "significant": true,
  "significance_note": "one sentence if significant, else null"
}}

For semantic: extract any new stable facts about characters, the user, relationships, or the world.
Only include facts that are durable — not temporary states.
Examples: ("Aria", "distrusts", "city guards"), ("User", "mentioned", "has a sister named Lena")
Use false for significant if nothing major happened."""

    sys_b = "Reply with JSON only."
    user_b = f"""Given this exchange:
USER: {user_input}
NARRATION: {narration}

Answer in JSON only:
{{
  "episodic": "one sentence describing what happened, or null",
  "semantic": [{{"subject": "", "predicate": "", "object": ""}}],
  "procedural": "any new rule or constraint revealed, or null",
  "significant": false,
  "significance_note": null
}}"""

    if (tier or "").upper() in {"A", "API"}:
        return sys_a, user_a
    return sys_b, user_b


def _fallback_episodic(narration: str) -> str:
    t = (narration or "").strip()
    if not t:
        return ""
    m = re.split(r"(?<=[.!?])\s+", t, maxsplit=1)
    return (m[0] if m else t)[:500]


_SIGNIFICANCE_PATTERNS = (
    r"\b(died|death|dead|killed|slain|fatal|murdered)\b",
    r"\b(secret|revealed|truth is|actually|all along)\b",
    r"\b(swore|oath|promise|vowed|pledge)\b",
    r"\b(betray|betrayal|defect|left the|joined)\b",
    r"\b(first time we met|never seen you|who are you really)\b",
    r"\b(war|invasion|explosion|destroyed the city|assassination)\b",
    r"\b(critically injured|on the verge of death|lost (an arm|a leg|their eye))\b",
)


def heuristic_significant(narration: str) -> bool:
    low = (narration or "").lower()
    return any(re.search(p, low) for p in _SIGNIFICANCE_PATTERNS)


def _cap_important(important: List[str], cap: int = 10) -> List[str]:
    while len(important) > cap:
        important.pop(0)
    return important


def maybe_pin_memory(context: Dict[str, Any], narration: str, significance_note: Optional[str]) -> None:
    imp = context.setdefault("important", [])
    note = (significance_note or "").strip()
    if not note and heuristic_significant(narration):
        note = _fallback_episodic(narration)[:240]
    if not note:
        return
    line = note[:400]
    if line and line not in imp:
        imp.append(line)
        _cap_important(imp, 10)


def run_post_turn_memory(
    context: Dict[str, Any],
    user_input: str,
    narration: str,
    ask_fn: Callable[..., Tuple[str, int, int, str]],
    *,
    session_id: str,
    world_id: str,
    turn_number: int,
    user_character: str,
) -> Dict[str, Any]:
    """
    Extract and persist memory. Returns debug dict. Never raises.
    """
    debug: Dict[str, Any] = {"ok": True, "tier": context.get("memory_router_tier", "B")}
    if not session_id or not narration.strip():
        debug["skipped"] = "no_session_or_empty_narration"
        return debug

    tier = str(context.get("memory_router_tier") or "B").upper()
    if tier == "C":
        raw_e = _fallback_episodic(narration)
        if raw_e:
            kw = extract_keywords(raw_e + " " + user_input)
            insert_episodic(session_id, raw_e, turn_number, keywords=kw)
        if heuristic_significant(narration):
            maybe_pin_memory(context, narration, None)
        debug["path"] = "tier_c_fallback"
        return debug

    names = ", ".join(c.get("name") or "?" for c in context.get("characters") or [])
    sys_p, user_p = _tier_prompt(tier, user_input, narration, context.get("scene") or "", names)

    inf = context.get("inference") or {}
    try:
        mt = 512 if tier in {"A", "API"} else 384
        raw, p_tok, c_tok, _st = ask_fn(
            user_p,
            sys_p,
            temperature=0.2,
            max_tokens=mt,
            top_p=float(inf["top_p"]) if inf.get("top_p") is not None else None,
            model=str(inf.get("model") or "").strip() or None,
            api_key=context.get("groq_api_key_override"),
        )
        debug["router_tokens"] = {"prompt": p_tok, "completion": c_tok}
    except Exception as ex:
        debug["router_error"] = str(ex)
        raw = ""

    data = _extract_json_object(raw or "") if raw else None
    if not isinstance(data, dict):
        raw_e = _fallback_episodic(narration)
        if raw_e:
            kw = extract_keywords(raw_e + " " + user_input)
            insert_episodic(session_id, raw_e, turn_number, keywords=kw)
        if heuristic_significant(narration):
            maybe_pin_memory(context, narration, None)
        debug["path"] = "invalid_json_fallback"
        return debug

    use_emb = bool(context.get("memory_embeddings_enabled"))
    rag = (context.get("state_manager").config.get("rag") or {}) if context.get("state_manager") else {}
    emb_model = str(rag.get("embedding_model") or "nomic-embed-text")
    emb_url = str(rag.get("ollama_url") or "http://127.0.0.1:11434")

    def maybe_emb(blob: str) -> Optional[str]:
        if not use_emb or not blob.strip():
            return None
        vec = embed_text(blob[:3000], emb_model, emb_url)
        return embedding_json(vec)

    episodic = data.get("episodic")
    if episodic and str(episodic).strip().lower() not in {"null", "none"}:
        e = str(episodic).strip()[:2000]
        kw = extract_keywords(e + " " + user_input)
        insert_episodic(
            session_id,
            e,
            turn_number,
            keywords=kw,
            character_id=(user_character or "")[:120],
            embedding_json=maybe_emb(e),
        )

    sem_list = data.get("semantic")
    if isinstance(sem_list, list):
        for item in sem_list:
            if not isinstance(item, dict):
                continue
            s, p, o = item.get("subject"), item.get("predicate"), item.get("object")
            if not (str(s).strip() and str(p).strip() and str(o).strip()):
                continue
            blob = f"{s} {p} {o}"
            kw = extract_keywords(blob)
            insert_semantic(
                session_id,
                str(s).strip(),
                str(p).strip(),
                str(o).strip(),
                turn_number,
                keywords=kw,
                embedding_json=maybe_emb(blob),
            )

    proc = data.get("procedural")
    if proc and str(proc).strip().lower() not in {"null", "none"}:
        p = str(proc).strip()[:2000]
        kw = extract_keywords(p)
        insert_procedural(
            world_id,
            p,
            keywords=kw,
            source="router",
            session_id=session_id,
            embedding_json=maybe_emb(p),
        )

    sig = bool(data.get("significant"))
    note = data.get("significance_note")
    if sig or heuristic_significant(narration):
        maybe_pin_memory(context, narration, str(note).strip() if note else None)

    debug["path"] = "llm_router"
    return debug


def resolve_memory_router_tier(mode: str, override: Optional[str] = None) -> str:
    if override and str(override).strip().upper() in {"A", "B", "C", "API"}:
        o = str(override).strip().upper()
        return "A" if o == "API" else o
    return "A" if (mode or "").lower() == "api" else "B"


def resolve_memory_embeddings_enabled(config: Optional[dict] = None) -> bool:
    cfg = config or {}
    rag = cfg.get("rag") or {}
    if not rag.get("enabled", True):
        return False
    try:
        from engine.memory_embedding import probe_ollama_embed

        return probe_ollama_embed(str(rag.get("ollama_url") or "http://127.0.0.1:11434"))
    except Exception:
        try:
            from memory_embedding import probe_ollama_embed  # type: ignore

            return probe_ollama_embed(str(rag.get("ollama_url") or "http://127.0.0.1:11434"))
        except Exception:
            return False
