"""Optional XML-ish blocks for LLM prompts — omit entirely when body is empty."""

from __future__ import annotations


def _escape_xml_attr(value: str) -> str:
    return (
        str(value or "")
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def prompt_xml_block(
    tag: str,
    body: str,
    *,
    preamble: str = "",
    trailing_newlines: int = 1,
    attrs: dict | None = None,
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
    attr_s = ""
    if isinstance(attrs, dict) and attrs:
        bits = []
        for key, val in attrs.items():
            kn = str(key or "").strip()
            if not kn:
                continue
            bits.append(f'{kn}="{_escape_xml_attr(val)}"')
        if bits:
            attr_s = " " + " ".join(bits)
    return f"<{name}{attr_s}>\n{pre}{inner}\n</{name}>{suffix}"
