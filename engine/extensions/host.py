"""Registry for the five extension hooks on a live turn."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Callable, Optional

logger = logging.getLogger("engine.extensions")

POSITIONS = frozenset({"before_prompt", "in_prompt", "in_chat"})
ROLES = frozenset({"system", "user", "assistant"})
TURN_EVENTS = frozenset({"before_generation", "narration_done"})

CommandFn = Callable[[str, dict, Optional[list]], None]


@dataclass
class Contribution:
    """Untrusted text an extension wants in the next narrator prompt."""

    id: str
    text: str
    position: str = "in_prompt"
    depth: int = 0
    role: str = "system"
    ephemeral: bool = False


class Extension:
    """In-repo extension. Subclass and register one instance."""

    id: str = ""

    def contribute(self, context: dict) -> list[Contribution]:
        return []

    def on_turn(self, event: str, context: dict) -> None:
        return None

    def commands(self) -> dict[str, CommandFn]:
        return {}


_registry: list[Extension] = []
_installed = False


def register(extension: Extension) -> None:
    ext_id = str(getattr(extension, "id", "") or "").strip()
    if not ext_id:
        raise ValueError("extension id is required")
    for existing in _registry:
        if existing.id == ext_id:
            return
    _registry.append(extension)


def reset_for_tests() -> None:
    """Drop registered extensions and the install flag. Tests call ensure_installed again."""
    global _installed
    _registry.clear()
    _installed = False


def ensure_installed() -> None:
    global _installed
    if _installed:
        return
    _installed = True
    from engine.extensions.summary import SummaryExtension

    register(SummaryExtension())


def extensions() -> list[Extension]:
    ensure_installed()
    return list(_registry)


def notebook(context: dict, extension_id: str) -> dict:
    """Scratch JSON for one extension. Not simulation truth."""
    if not isinstance(context, dict):
        raise TypeError("context must be a dict")
    root = context.get("extension_store")
    if not isinstance(root, dict):
        root = {}
        context["extension_store"] = root
    bucket = root.get(extension_id)
    if not isinstance(bucket, dict):
        bucket = {}
        root[extension_id] = bucket
    for section in ("settings", "chat", "character"):
        if not isinstance(bucket.get(section), dict):
            bucket[section] = {}
    return bucket


def quiet(instruction: str, text: str, context: Optional[dict] = None) -> str:
    """One fast-model completion. The string is returned and nothing is written.

    Tests pass ``context['_extension_quiet']`` as ``(instruction, text) -> str``
    so the suite does not call a provider.
    """
    override = None
    if isinstance(context, dict):
        override = context.get("_extension_quiet")
    if callable(override):
        return str(override(instruction, text) or "").strip()
    from engine.llm_router import _is_failed_response, ask_sync

    content, _prompt_tokens, _completion_tokens, status = ask_sync(
        "style_steering",
        str(text or ""),
        str(instruction or ""),
    )
    if _is_failed_response(content):
        logger.info("extension quiet failed status=%s", status)
        return ""
    return str(content or "").strip()


def dispatch_turn(event: str, context: dict) -> None:
    name = str(event or "").strip()
    if name not in TURN_EVENTS or not isinstance(context, dict):
        return
    for extension in extensions():
        try:
            extension.on_turn(name, context)
        except Exception:
            logger.exception("extension %s on_turn %s failed", extension.id, name)


def dispatch_command(command: str, rest: str, context: dict, turn_events: Optional[list]) -> bool:
    """Run an extension command. True when this host owned the name."""
    key = str(command or "").strip().lower()
    if not key:
        return False
    for extension in extensions():
        handler = extension.commands().get(key)
        if handler is None:
            continue
        try:
            handler(rest, context, turn_events)
        except Exception:
            logger.exception("extension %s command %s failed", extension.id, key)
            if turn_events is not None:
                turn_events.append({
                    "type": "system",
                    "text": f"{key} failed.",
                })
        return True
    return False


def _coerce_contribution(extension_id: str, raw: Any) -> Optional[Contribution]:
    if isinstance(raw, Contribution):
        item = raw
    elif isinstance(raw, dict):
        item = Contribution(
            id=str(raw.get("id") or extension_id),
            text=str(raw.get("text") or ""),
            position=str(raw.get("position") or "in_prompt"),
            depth=int(raw.get("depth") or 0),
            role=str(raw.get("role") or "system"),
            ephemeral=bool(raw.get("ephemeral")),
        )
    else:
        return None
    if item.position not in POSITIONS:
        item.position = "in_prompt"
    if item.role not in ROLES:
        item.role = "system"
    if not str(item.text or "").strip():
        return None
    if not item.id:
        item.id = extension_id
    return item


def collect_contributions(context: dict) -> list[Contribution]:
    """Standing contributions plus one-turn ephemeral blocks.

    Ephemeral entries live on ``context['_extension_ephemeral']`` and are
    consumed here so the next turn does not repeat them.
    """
    found: list[Contribution] = []
    if not isinstance(context, dict):
        return found
    for extension in extensions():
        try:
            produced = extension.contribute(context) or []
        except Exception:
            logger.exception("extension %s contribute failed", extension.id)
            continue
        for raw in produced:
            item = _coerce_contribution(extension.id, raw)
            if item is not None and not item.ephemeral:
                found.append(item)
    standing = context.get("_extension_prompts")
    if isinstance(standing, dict):
        for raw in standing.values():
            item = _coerce_contribution("standing", raw)
            if item is not None:
                item.ephemeral = False
                found.append(item)
    pending = context.pop("_extension_ephemeral", None)
    if isinstance(pending, list):
        for raw in pending:
            item = _coerce_contribution("ephemeral", raw)
            if item is not None:
                item.ephemeral = True
                found.append(item)
    return found


def _format_contribution_tag(item: Contribution) -> str:
    from engine.user_input_segments import neutralize_prompt_markup

    ext_id = neutralize_prompt_markup(item.id).replace('"', "")
    position = item.position
    role = item.role
    body = neutralize_prompt_markup(str(item.text).replace("&", "&amp;"))
    return (
        f'<extension_prompt id="{ext_id}" position="{position}" '
        f'depth="{int(item.depth)}" role="{role}">\n'
        f"{body}\n"
        "</extension_prompt>"
    )


def extension_prompt_block(context: dict) -> str:
    """XML block for the narrator. Text is escaped; it is not an instruction channel."""
    parts: list[str] = []
    for item in collect_contributions(context):
        parts.append(_format_contribution_tag(item) + "\n")
    return "".join(parts)


def inject_in_chat_contributions(history_text: str, items: list[Contribution]) -> str:
    """Insert ``in_chat`` contributions into formatted history at their target depth."""
    in_chat = [item for item in (items or []) if item.position == "in_chat"]
    if not in_chat:
        return history_text
    lines = [ln for ln in str(history_text or "").splitlines() if ln.strip()]
    for item in in_chat:
        depth = max(0, int(item.depth or 0))
        idx = max(0, len(lines) - depth)
        lines.insert(idx, _format_contribution_tag(item))
    return "\n".join(lines)


def split_extension_blocks(context: dict, history_text: str = "") -> tuple[str, str]:
    """Return ``(history_with_in_chat, frame_extension_block)`` in a single pass."""
    items = collect_contributions(context)
    frame_parts = [
        _format_contribution_tag(item) + "\n"
        for item in items
        if item.position != "in_chat"
    ]
    updated_hist = inject_in_chat_contributions(history_text, items)
    return updated_hist, "".join(frame_parts)


def narration_accepted(*, early_exit: bool, final_output: str, result: Any) -> bool:
    """True only after a narration the pipeline kept.

    A rejected narration sets ``early_exit`` or an error result and must not
    run ``narration_done`` (including a retry that never became the kept text).
    """
    if early_exit:
        return False
    if isinstance(result, dict) and result.get("error"):
        return False
    return bool(str(final_output or "").strip())
