"""In-process extension host.

Extensions contribute untrusted prompt text, listen for turn events, register
commands, keep a notebook, and request a quiet model call. They do not apply
HP, inventory, place, mood, or relations.

Write to these hooks. Contributions are untrusted prompt text. They do not
become ledger truth.
"""

from engine.extensions.host import (
    Contribution,
    dispatch_command,
    dispatch_turn,
    ensure_installed,
    extension_prompt_block,
    narration_accepted,
    notebook,
    quiet,
    register,
    reset_for_tests,
)

__all__ = [
    "Contribution",
    "dispatch_command",
    "dispatch_turn",
    "ensure_installed",
    "extension_prompt_block",
    "narration_accepted",
    "notebook",
    "quiet",
    "register",
    "reset_for_tests",
]
