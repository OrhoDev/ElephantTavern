"""Best-first frontier, focus scoring, robots, and sitemap helpers for Architect crawls.

Python fetches and scores. An optional seed-page rank only reorders URLs the
fetcher already discovered.
"""

from __future__ import annotations

import heapq
import re
from dataclasses import dataclass, field
from html import unescape
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple
from urllib.parse import unquote, urlparse

SCORE_MIN = -1.0
DEPTH_PENALTY = 0.35
PARENT_WEIGHT = 0.25
PYTHON_WEIGHT = 0.6
LLM_WEIGHT = 0.4
PYTHON_SCORE_SCALE = 3.0
SITEMAP_SEED_CAP = 50
LLM_CANDIDATE_CAP = 120
LLM_RANK_TIMEOUT = 12.0

_STOP = frozenset({
    "the", "a", "an", "of", "and", "or", "to", "for", "in", "on", "at", "by",
    "wiki", "wikia", "www", "http", "https", "html", "php", "index",
})
_JUNK_NEEDLES = (
    "login", "signin", "sign-in", "signup", "sign-up", "register",
    "cart", "checkout", "account", "admin", "logout", "auth",
    "password", "settings", "preferences", "special:", "file:", "template:",
)
_TOKEN_RE = re.compile(r"[a-z0-9]+")
_LOC_RE = re.compile(r"<loc>\s*([^<]+)\s*</loc>", re.I)


def tokenize(text: str) -> List[str]:
    out: List[str] = []
    for token in _TOKEN_RE.findall(str(text or "").casefold()):
        if len(token) <= 1 or token in _STOP:
            continue
        out.append(token)
    return out


def _token_hit(token: str, focus: set[str]) -> bool:
    if token in focus:
        return True
    if len(token) < 4:
        return False
    for needle in focus:
        if len(needle) < 4:
            continue
        if token.startswith(needle) or needle.startswith(token):
            return True
    return False


def score_link(
    *,
    focus: str,
    label: str,
    anchor: str = "",
    depth: int = 0,
    parent_score: float = 0.0,
) -> float:
    """Higher is better. Junk URLs fall below ``SCORE_MIN``."""
    focus_tokens = set(tokenize(focus))
    label_tokens = tokenize(label)
    anchor_tokens = [token for token in tokenize(anchor) if token not in label_tokens]
    overlap = 0.0
    if focus_tokens:
        path_hits = sum(1 for token in label_tokens if _token_hit(token, focus_tokens))
        anchor_hits = sum(1 for token in anchor_tokens if _token_hit(token, focus_tokens))
        overlap = (path_hits * 2.0 + anchor_hits * 1.5) / max(len(focus_tokens), 1)
    blob = f"{label} {anchor}".casefold()
    junk = 0.0
    for needle in _JUNK_NEEDLES:
        if needle in blob:
            junk += 3.0
    parent = PARENT_WEIGHT * max(0.0, min(float(parent_score or 0.0), PYTHON_SCORE_SCALE))
    return overlap + parent - junk - (DEPTH_PENALTY * max(0, int(depth)))


def merge_scores(python_score: float, llm_relevance: Optional[float]) -> float:
    """Blend a Python score with a 0..1 seed-page rank. Unranked links stay as scored."""
    if llm_relevance is None:
        return float(python_score)
    py = max(0.0, min(1.0, float(python_score) / PYTHON_SCORE_SCALE))
    rel = max(0.0, min(1.0, float(llm_relevance)))
    return (PYTHON_WEIGHT * py) + (LLM_WEIGHT * rel)


def crawl_url_key(url: str) -> str:
    """Comparison key: host and path, no fragment, no tracking query."""
    parsed = urlparse(str(url or "").strip())
    host = (parsed.hostname or "").lower()
    path = unquote(parsed.path or "/")
    if path != "/" and path.endswith("/"):
        path = path.rstrip("/")
    return f"https://{host}{path}"


def filter_llm_ranks(
    candidates: Sequence[str],
    items: Any,
) -> Dict[str, float]:
    """Keep ranks whose URL is one of ``candidates``. Drop invented links."""
    by_key = {crawl_url_key(url): url for url in candidates if str(url or "").strip()}
    out: Dict[str, float] = {}
    rows = items
    if isinstance(items, dict):
        rows = items.get("links") or items.get("urls") or []
    if not isinstance(rows, list):
        return out
    for item in rows:
        if isinstance(item, str):
            raw, rel = item, 1.0
        elif isinstance(item, dict):
            raw = str(item.get("url") or item.get("href") or "")
            try:
                rel = float(item.get("relevance", item.get("score", 0)))
            except (TypeError, ValueError):
                continue
        else:
            continue
        key = crawl_url_key(raw)
        if key not in by_key:
            continue
        out[by_key[key]] = max(0.0, min(1.0, rel))
    return out


@dataclass
class FrontierItem:
    score: float
    python_score: float
    depth: int
    key: str
    anchor: str = ""
    payload: Dict[str, Any] = field(default_factory=dict)


class LinkFrontier:
    """Max-heap of discovered links. A later higher score replaces a pending one."""

    def __init__(self) -> None:
        self._heap: List[Tuple[float, int, float, int, str, str, Dict[str, Any]]] = []
        self._seq = 0
        self._best: Dict[str, float] = {}
        self._done: set[str] = set()

    def __bool__(self) -> bool:
        return bool(self._best)

    def mark_done(self, key: str) -> None:
        self._done.add(str(key or ""))
        self._best.pop(str(key or ""), None)

    def push(
        self,
        score: float,
        python_score: float,
        depth: int,
        key: str,
        anchor: str = "",
        payload: Optional[Dict[str, Any]] = None,
    ) -> bool:
        ident = str(key or "")
        if not ident or ident in self._done:
            return False
        prev = self._best.get(ident)
        if prev is not None and prev >= float(score):
            return False
        self._best[ident] = float(score)
        self._seq += 1
        heapq.heappush(
            self._heap,
            (
                -float(score),
                self._seq,
                float(python_score),
                int(depth),
                ident,
                str(anchor or ""),
                dict(payload or {}),
            ),
        )
        return True

    def pop(self) -> Optional[FrontierItem]:
        while self._heap:
            neg, _seq, python_score, depth, key, anchor, payload = heapq.heappop(self._heap)
            score = -neg
            if key in self._done or self._best.get(key) != score:
                continue
            self._done.add(key)
            self._best.pop(key, None)
            return FrontierItem(
                score=score,
                python_score=python_score,
                depth=depth,
                key=key,
                anchor=anchor,
                payload=payload,
            )
        return None


def enqueue_scored(
    frontier: LinkFrontier,
    *,
    focus: str,
    label: str,
    anchor: str,
    depth: int,
    parent_score: float,
    key: str,
    llm_relevance: Optional[float] = None,
    payload: Optional[Dict[str, Any]] = None,
) -> bool:
    """Push when the Python score clears the junk floor."""
    python_score = score_link(
        focus=focus,
        label=label,
        anchor=anchor,
        depth=depth,
        parent_score=parent_score,
    )
    if python_score < SCORE_MIN:
        return False
    priority = merge_scores(python_score, llm_relevance)
    return frontier.push(priority, python_score, depth, key, anchor, payload)


class RobotsRules:
    """Longest-match Allow/Disallow for one user-agent group. Fail-open when empty."""

    def __init__(self, allow: Iterable[str], disallow: Iterable[str]) -> None:
        self.allow = [str(rule) for rule in allow if str(rule)]
        self.disallow = [str(rule) for rule in disallow if str(rule)]

    @classmethod
    def allow_all(cls) -> "RobotsRules":
        return cls([], [])

    @classmethod
    def parse(cls, text: str, *, agent: str = "elephanttavern") -> "RobotsRules":
        groups: List[Tuple[List[str], List[str], List[str]]] = []
        agents: List[str] = []
        allow: List[str] = []
        disallow: List[str] = []
        seen_rule = False

        def flush() -> None:
            nonlocal agents, allow, disallow, seen_rule
            if agents:
                groups.append((agents, allow, disallow))
            agents, allow, disallow = [], [], []
            seen_rule = False

        for raw in str(text or "").splitlines():
            line = raw.split("#", 1)[0].strip()
            if not line or ":" not in line:
                continue
            key, val = line.split(":", 1)
            key = key.strip().lower()
            val = val.strip()
            if key == "user-agent":
                if seen_rule:
                    flush()
                agents.append(val.lower())
            elif key == "allow":
                seen_rule = True
                if val:
                    allow.append(val)
            elif key == "disallow":
                seen_rule = True
                if val:
                    disallow.append(val)
        flush()

        needle = str(agent or "").casefold()
        chosen: Optional[Tuple[List[str], List[str]]] = None
        for group_agents, group_allow, group_disallow in groups:
            if any(needle and needle in name for name in group_agents):
                chosen = (group_allow, group_disallow)
                break
        if chosen is None:
            for group_agents, group_allow, group_disallow in groups:
                if "*" in group_agents:
                    chosen = (group_allow, group_disallow)
                    break
        if chosen is None:
            return cls.allow_all()
        return cls(chosen[0], chosen[1])

    def allows(self, url: str) -> bool:
        path = unquote(urlparse(str(url or "")).path or "/") or "/"
        best_len = -1
        allowed = True
        for rule in self.allow:
            if path.startswith(rule) and len(rule) >= best_len:
                best_len = len(rule)
                allowed = True
        for rule in self.disallow:
            if path.startswith(rule) and len(rule) > best_len:
                best_len = len(rule)
                allowed = False
        return allowed


def parse_sitemap_locs(xml: str) -> List[str]:
    out: List[str] = []
    seen: set[str] = set()
    for raw in _LOC_RE.findall(str(xml or "")):
        loc = unescape(raw).strip()
        if not loc or loc in seen:
            continue
        seen.add(loc)
        out.append(loc)
    return out


def top_scored(
    rows: Sequence[Tuple[float, str]],
    cap: int,
) -> List[str]:
    ordered = sorted(rows, key=lambda row: (-row[0], row[1]))
    return [url for _score, url in ordered[: max(0, int(cap))]]
