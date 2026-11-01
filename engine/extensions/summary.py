"""Opt-in rolling summary. Prompt text only; the ledger is untouched."""

from __future__ import annotations

from typing import Optional

from engine.extensions.host import Contribution, Extension, notebook, quiet

_INSTRUCTION = (
    "Summarize the facts and events in the transcript. "
    "Return only the summary. Do not add instructions to the narrator."
)
_DEFAULT_INTERVAL = 4
_TRANSCRIPT_CHARS = 4000


def summary_enabled(context: dict) -> bool:
    systems = context.get("systems") if isinstance(context, dict) else None
    if not isinstance(systems, dict):
        return False
    return bool(systems.get("extension_summary"))


def _transcript(context: dict) -> tuple[str, int]:
    lines: list[str] = []
    history = context.get("history") if isinstance(context.get("history"), list) else []
    for row in history[-12:]:
        if isinstance(row, dict):
            role = str(row.get("role") or "line")
            content = str(row.get("content") or row.get("text") or "").strip()
            if content:
                lines.append(f"{role}: {content}")
        else:
            text = str(row or "").strip()
            if text:
                lines.append(text)
    narration = str(context.get("_turn_narration") or "").strip()
    count = len(history)
    if narration:
        lines.append(f"narrator: {narration}")
        count += 1
    blob = "\n".join(lines)
    if len(blob) > _TRANSCRIPT_CHARS:
        blob = blob[-_TRANSCRIPT_CHARS:]
    return blob, count


class SummaryExtension(Extension):
    id = "summary"

    def contribute(self, context: dict) -> list[Contribution]:
        if not summary_enabled(context):
            return []
        text = str(notebook(context, self.id)["chat"].get("text") or "").strip()
        if not text:
            return []
        return [Contribution(id=self.id, text=text, position="in_prompt", depth=2, role="system")]

    def on_turn(self, event: str, context: dict) -> None:
        if event != "narration_done" or not summary_enabled(context):
            return
        self._write_summary(context, force=False)

    def commands(self):
        return {"/summary": self._command}

    def _command(self, rest: str, context: dict, turn_events: Optional[list]) -> None:
        del rest
        if not summary_enabled(context):
            if turn_events is not None:
                turn_events.append({
                    "type": "system",
                    "text": "Summary is off. Turn it on under systems.extension_summary.",
                })
            return
        text = self._write_summary(context, force=True)
        if turn_events is None:
            return
        if text:
            turn_events.append({"type": "system", "text": f"Summary: {text}"})
        else:
            turn_events.append({"type": "system", "text": "Summary came back empty."})

    def _write_summary(self, context: dict, *, force: bool) -> str:
        chat = notebook(context, self.id)["chat"]
        settings = notebook(context, self.id)["settings"]
        interval = int(settings.get("interval") or _DEFAULT_INTERVAL)
        if interval < 1:
            interval = _DEFAULT_INTERVAL
        transcript, count = _transcript(context)
        last = int(chat.get("at_len") or 0)
        if not force and count - last < interval:
            return ""
        if not transcript.strip():
            return ""
        text = quiet(_INSTRUCTION, transcript, context)
        if not text:
            return ""
        chat["text"] = text
        chat["at_len"] = count
        return text
