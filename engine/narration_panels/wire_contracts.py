"""Model-facing narrator wire-format contracts (tagged vs screenplay)."""

from __future__ import annotations

from typing import List, Sequence


def compose_screenplay_output_contract(
    active_roster: Sequence[dict],
    *,
    player_name: str = "",
) -> str:
    """Line-locked ``Name: "quote"`` contract (no roster XML)."""
    names = [
        str(r.get("name") or "").strip()
        for r in active_roster or []
        if isinstance(r, dict) and not r.get("is_player") and str(r.get("name") or "").strip()
    ]
    roster_hint = ", ".join(names[:6]) or "the roster names in <active_entities>"
    player = str(player_name or "").strip()
    player_rule = (
        f" Never write the player ({player}) as the speaker on a dialogue line."
        if player
        else " Dialogue lines are NPCs from <active_entities>, not the player."
    )
    return f"""<output_contract>
Write the scene in reading order as plain prose paragraphs.
Each NPC spoken line is exactly one line in this form (roster display name):
Name: "Spoken words here."
Rules:
- Opening and closing double-quote on the same line as the name.
- Staging and description stay in normal paragraphs, not inside quotes.
- Multiple lines per character per turn are allowed (one line per utterance).
- Do not use roster XML tags or JSON.{player_rule}
Roster speakers include: {roster_hint}.
</output_contract>"""
