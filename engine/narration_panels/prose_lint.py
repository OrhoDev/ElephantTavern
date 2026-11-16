"""Deterministic narrator prose lint before history commit.

Prompt-only bans on em dashes and "not X but Y" are weak; models imitate history.
This module rewrites mild tells and records hits for diagnostics.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Tuple

_EM_DASH_RE = re.compile(r"[\u2014\u2013]")  # em dash, en dash
_NOT_BUT_RE = re.compile(
    r"\bnot\s+([^,.;:\n]{1,48}?),\s*but\s+",
    re.IGNORECASE,
)
_IT_WASNT_RE = re.compile(
    r"\bit\s+wasn'?t\s+([^,.;:\n]{1,48}?),\s*it\s+was\s+",
    re.IGNORECASE,
)


def lint_narrator_prose(text: str) -> Tuple[str, Dict[str, Any]]:
    """Return (cleaned_text, diagnostics). Soft rewrite: dashes -> comma/period forms."""
    src = str(text or "")
    hits: List[str] = []
    out = src

    em_count = len(_EM_DASH_RE.findall(out))
    if em_count:
        hits.append(f"em_dash:{em_count}")
        # Interrupted / trailing speech: "it's a—" before a close tag or EOL → ellipsis,
        # not "it's a," which leaves a dangling comma in tagged prose.
        out = re.sub(r"[\u2014\u2013](\s*)(?=</)", r"…\1", out)
        out = re.sub(r"[\u2014\u2013](\s*)$", r"…\1", out, flags=re.MULTILINE)
        # Prefer comma for remaining mid-clause dashes; keep spacing tidy.
        out = _EM_DASH_RE.sub(",", out)
        out = re.sub(r"\s+,", ",", out)
        out = re.sub(r",\s*,", ",", out)
        out = re.sub(r",([^\s\n])", r", \1", out)

    not_but = list(_NOT_BUT_RE.finditer(out))
    if not_but:
        hits.append(f"not_x_but_y:{len(not_but)}")
        # Drop the "not X, but " prefix; leave the affirmative clause.
        out = _NOT_BUT_RE.sub("", out)

    wasnt = list(_IT_WASNT_RE.finditer(out))
    if wasnt:
        hits.append(f"it_wasnt_it_was:{len(wasnt)}")
        out = _IT_WASNT_RE.sub("", out)

    cleaned = out.strip() if out != src else src
    diag: Dict[str, Any] = {
        "hits": hits,
        "changed": cleaned != src,
    }
    return cleaned, diag
