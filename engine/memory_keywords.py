"""
Lightweight keyword extraction (no spaCy): capitalized tokens, quoted strings, alnum runs.
"""

from __future__ import annotations

import re
from typing import Iterable, Set


def extract_keywords(text: str, max_terms: int = 24) -> str:
    if not text:
        return ""
    seen: Set[str] = set()
    order: list[str] = []

    def add(w: str) -> None:
        w = w.strip().strip('.,!?;:\'"').lower()
        if len(w) < 2 or w in seen:
            return
        seen.add(w)
        order.append(w)

    # Quoted phrases
    for m in re.finditer(r'"([^"]{2,80})"', text):
        add(m.group(1))

    # Capitalized words / names (simple heuristic)
    for m in re.finditer(r"\b[A-Z][a-z]+(?:\s+[A-Z][a-z]+)*\b", text):
        add(m.group(0))

    # Longer alnum tokens (nouns-ish)
    for m in re.finditer(r"\b[a-zA-Z][a-zA-Z\-']{3,}\b", text):
        add(m.group(0))

    return ", ".join(order[:max_terms])


def keyword_tokens(keywords_csv: str) -> Set[str]:
    if not keywords_csv:
        return set()
    return {t.strip().lower() for t in keywords_csv.split(",") if len(t.strip()) > 1}


def score_keyword_overlap(query_tokens: Set[str], doc_keywords_csv: str, doc_text: str) -> float:
    """BM25-ish light: intersection of query with doc keywords + token overlap on text."""
    if not query_tokens:
        return 0.0
    dk = keyword_tokens(doc_keywords_csv)
    inter_kw = len(query_tokens & dk)
    dt = set()
    for m in re.finditer(r"[a-zA-Z]{3,}", (doc_text or "").lower()):
        dt.add(m.group(0))
    inter_txt = len(query_tokens & dt)
    return inter_kw * 2.0 + inter_txt * 0.35
