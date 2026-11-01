"""Starting point for a port. Not registered. Copy and fill the hooks.

The gap report lists what the SillyTavern file imported. Map hook items onto
the methods below. Skip page items or rebuild the control here. Do not write
ledger items; those already live in SQLite.
"""

from __future__ import annotations

from typing import Optional

from engine.extensions.host import Contribution, Extension, notebook, quiet


class PortedExtension(Extension):
    id = "ported"

    def contribute(self, context: dict) -> list[Contribution]:
        text = str(notebook(context, self.id)["chat"].get("text") or "").strip()
        if not text:
            return []
        return [Contribution(id=self.id, text=text, position="in_prompt")]

    def on_turn(self, event: str, context: dict) -> None:
        if event != "narration_done":
            return
        # quiet(instruction, transcript, context) -> str, then store on the notebook.

    def commands(self):
        return {f"/{self.id}": self._command}

    def _command(self, rest: str, context: dict, turn_events: Optional[list]) -> None:
        del rest
        text = quiet("Rewrite the instruction as a short prompt note.", "", context)
        if text:
            notebook(context, self.id)["chat"]["text"] = text
        if turn_events is not None:
            turn_events.append({"type": "system", "text": text or "Nothing to add."})
