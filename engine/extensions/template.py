"""Starting point for an in-process Python extension. Not registered.

Copy this file, give the class a unique ``id``, fill the hooks, and register
one instance with ``engine.extensions.host.register``. The built-in rolling
summary lives in ``engine/extensions/summary.py`` and is installed from
``ensure_installed``.

Hooks on ``engine.extensions.host``:
- ``contribute`` returns ``Contribution`` prompt text. That text is untrusted.
- ``on_turn`` may run on ``before_generation`` or ``narration_done``.
- ``commands`` maps slash names to handlers.
- ``notebook`` stores scratch JSON. It is not simulation truth.
- ``quiet`` asks the fast model for a string and writes nothing.

Extensions do not apply HP, inventory, place, mood, or relations.
"""

from __future__ import annotations

from typing import Optional

from engine.extensions.host import Contribution, Extension, notebook, quiet


class ExampleExtension(Extension):
    id = "example"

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
