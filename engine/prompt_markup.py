"""Optional XML-ish blocks for LLM prompts — omit entirely when body is empty."""

from __future__ import annotations


def prompt_xml_block(
    tag: str,
    body: str,
    *,
    preamble: str = "",
    trailing_newlines: int = 1,
) -> str:
    """Return empty string if body is blank after strip; else <tag>…body…</tag>."""
    name = str(tag or "").strip()
    if not name:
        return ""
    inner = str(body or "").strip()
    if not inner:
        return ""
    pre = str(preamble or "")
    if pre and not pre.endswith("\n"):
        pre = pre + "\n"
    suffix = "\n" * max(0, int(trailing_newlines or 0))
    return f"<{name}>\n{pre}{inner}\n</{name}>{suffix}"
