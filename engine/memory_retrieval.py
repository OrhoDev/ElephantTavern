"""
Retrieve typed memory for narrator prompt injection.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Set, Tuple

from engine.memory_keywords import extract_keywords, keyword_tokens, score_keyword_overlap
from engine.memory_store import (
    fetch_active_semantic,
    fetch_all_episodic_for_keywords,
    fetch_procedural_for_retrieval,
    fetch_recent_episodic,
    load_embedding_blob,
)

try:
    from engine.memory_embedding import cosine_similarity, embed_text
except ImportError:
    from memory_embedding import cosine_similarity, embed_text  # type: ignore


def _chars_for_tokens(approx_tokens: int) -> int:
    return max(200, approx_tokens * 4)


def _recent_names_from_history(history: List[str], max_turns: int = 6) -> Set[str]:
    names: Set[str] = set()
    tail = history[-(max_turns * 2) :] if history else []
    blob = "\n".join(tail)
    for m in re.finditer(r"\b[A-Z][a-z]+(?:\s+[A-Z][a-z]+)?\b", blob):
        names.add(m.group(0))
    return names


def build_memory_query(
    user_input: str,
    scene: str,
    active_characters: List[Dict[str, Any]],
    history: List[str],
    npc_decisions: str = "",
    last_episodic_contents: Optional[List[str]] = None,
) -> str:
    npc_names = [c.get("name") or "" for c in (active_characters or []) if c.get("name")]
    parts = [
        user_input or "",
        scene or "",
        npc_decisions or "",
        " ".join(npc_names),
    ]
    hist_names = _recent_names_from_history(history or [])
    parts.append(" ".join(sorted(hist_names)))
    if last_episodic_contents:
        # Weight recent trajectory
        parts.extend(last_episodic_contents * 2)
    return " ".join(p for p in parts if p).strip()


def _dedupe_lines(lines: List[str]) -> List[str]:
    seen = set()
    out = []
    for ln in lines:
        # Strip '- Turn N: ' prefix so identical content collapses
        content = re.sub(r"^-\s*Turn\s*\d+:\s*", "", (ln or ""))
        key = re.sub(r"\s+", " ", content.lower())[:96]
        if not key or key in seen:
            continue
        seen.add(key)
        out.append(ln)
    return out


def retrieve_memory_context(
    *,
    session_id: Optional[str],
    world_id: str,
    user_input: str,
    scene: str,
    characters: List[Dict[str, Any]],
    history: List[str],
    npc_decisions: str = "",
    turn_number: int = 0,
    max_tokens_budget: int = 300,
    top_k_per_type: int = 5,
    use_embeddings: bool = False,
    embed_model: str = "nomic-embed-text",
    embed_url: str = "http://127.0.0.1:11434",
) -> Tuple[str, str, Dict[str, Any]]:
    debug: Dict[str, Any] = {"mode": "keywords", "session_id": session_id}
    if not session_id:
        return "", "", debug

    recent = fetch_recent_episodic(session_id, limit=3)
    last_epi = [r["content"] for r in reversed(recent)]

    q_raw = build_memory_query(
        user_input,
        scene,
        characters,
        history,
        npc_decisions=npc_decisions,
        last_episodic_contents=last_epi,
    )
    q_tokens = keyword_tokens(extract_keywords(q_raw, max_terms=40)) | set(
        t.lower() for t in re.findall(r"[a-zA-Z]{4,}", q_raw.lower())
    )

    budget = _chars_for_tokens(max_tokens_budget)

    q_emb: List[float] = []
    if use_embeddings:
        # Use the raw user input for vector search, not the scene-polluted query
        q_emb = embed_text(user_input[:4000], embed_model, embed_url)
        if q_emb:
            debug["mode"] = "hybrid_embed"

    # --- Episodic ---
    episodic_rows = fetch_all_episodic_for_keywords(session_id, max_rows=800)
    scored_epi: List[Tuple[float, Dict]] = []
    for row in episodic_rows:
        rdict = dict(row) if not isinstance(row, dict) else row
        text = rdict.get("content") or ""
        kw = rdict.get("keywords") or ""
        s = score_keyword_overlap(q_tokens, kw, text)
        emb = load_embedding_blob(rdict.get("embedding"))
        if q_emb and emb:
            s += cosine_similarity(q_emb, emb) * 3.0
        scored_epi.append((s, rdict))
    scored_epi.sort(key=lambda x: x[0], reverse=True)
    epi_lines = []
    seen_content = set()
    
    # Iterate through ALL scored candidates. Deduplicate first, then truncate to top_k.
    for s, rdict in scored_epi:
        if len(epi_lines) >= top_k_per_type:
            break
            
        tn = int(rdict.get("turn_number") or 0)
        tx = (rdict.get("content") or "").strip().replace("\n", " ")
        
        # Deduplication key strips the turn number so Turn 1 and Turn 2 with same content collapse
        # (The actual prefix handling is inside the content var here essentially)
        clean_tx = re.sub(r"\s+", " ", tx.lower())[:96]
        if not clean_tx or clean_tx in seen_content:
            continue
            
        seen_content.add(clean_tx)
        
        if len(tx) > 220:
            tx = tx[:217] + "…"
        epi_lines.append(f"- Turn {tn}: {tx}")
    if not epi_lines and episodic_rows:
        tail = list(episodic_rows)[-3:]
        for rdict in tail:
            rdict = dict(rdict) if not isinstance(rdict, dict) else rdict
            tn = int(rdict.get("turn_number") or 0)
            tx = (rdict.get("content") or "").strip().replace("\n", " ")
            if len(tx) > 220:
                tx = tx[:217] + "…"
            epi_lines.append(f"- Turn {tn}: {tx}")
        epi_lines = _dedupe_lines(epi_lines)[:top_k_per_type]

    # --- Semantic ---
    sem_rows = fetch_active_semantic(session_id, max_rows=1500)
    scored_sem: List[Tuple[float, Dict]] = []
    for row in sem_rows:
        rdict = dict(row)
        blob = f"{rdict.get('subject','')} {rdict.get('predicate','')} {rdict.get('object','')}"
        s = score_keyword_overlap(q_tokens, rdict.get("keywords") or "", blob)
        emb = load_embedding_blob(rdict.get("embedding"))
        if q_emb and emb:
            s += cosine_similarity(q_emb, emb) * 3.0
        scored_sem.append((s, rdict))
    scored_sem.sort(key=lambda x: x[0], reverse=True)
    sem_lines = []
    for s, rdict in scored_sem[: max(top_k_per_type * 2, 1)]:
        if s <= 0 and len(scored_sem) > top_k_per_type:
            continue
        line = f"{rdict.get('subject')} {rdict.get('predicate')} {rdict.get('object')}."
        sem_lines.append("- " + line.strip())
    sem_lines = _dedupe_lines(sem_lines)[:top_k_per_type]

    # --- Procedural (DB) ---
    proc_rows = fetch_procedural_for_retrieval(world_id, session_id, max_rows=400)
    scored_p: List[Tuple[float, Dict]] = []
    for row in proc_rows:
        rdict = dict(row)
        text = rdict.get("content") or ""
        s = score_keyword_overlap(q_tokens, rdict.get("keywords") or "", text)
        emb = load_embedding_blob(rdict.get("embedding"))
        if q_emb and emb:
            s += cosine_similarity(q_emb, emb) * 3.0
        scored_p.append((s, rdict))
    scored_p.sort(key=lambda x: x[0], reverse=True)
    proc_lines = []
    for s, rdict in scored_p[: max(top_k_per_type * 2, 1)]:
        if s <= 0 and len(scored_p) > top_k_per_type:
            continue
        tx = (rdict.get("content") or "").strip().replace("\n", " ")
        if len(tx) > 200:
            tx = tx[:197] + "…"
        proc_lines.append(f"- {tx}")
    proc_lines = _dedupe_lines(proc_lines)[:top_k_per_type]

    sections = []
    if epi_lines:
        sections.append("[EPISODIC]\n" + "\n".join(epi_lines))
    if sem_lines:
        sections.append("[SEMANTIC]\n" + "\n".join(sem_lines))
    if proc_lines:
        sections.append("[PROCEDURAL]\n" + "\n".join(proc_lines))

    body = "\n\n".join(sections)
    if len(body) > budget:
        body = body[: budget - 20].rstrip() + "\n[…]"

    if not body.strip():
        debug["empty"] = True
        return "", "", debug

    block = f"<memory_context>\n{body}\n</memory_context>\n"
    mech_proc = format_procedural_for_mechanics_block(proc_lines) if proc_lines else ""
    debug.update(
        {
            "episodic_hits": len(epi_lines),
            "semantic_hits": len(sem_lines),
            "procedural_hits": len(proc_lines),
            "query_chars": len(q_raw),
        }
    )
    return block, mech_proc, debug


def format_procedural_for_mechanics_block(proc_lines: List[str]) -> str:
    if not proc_lines:
        return ""
    return "Session-learned procedures / constraints:\n" + "\n".join(proc_lines)
