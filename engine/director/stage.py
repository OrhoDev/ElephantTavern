"""Build the social stage: facts + legal tags. Not a screenplay."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from engine.director.promises import (
    open_commitments,
    player_line_hedges,
    player_line_offers_promise,
    restore_commitment_snapshot,
    snapshot_commitments,
)

LEGAL_ALL = ("none", "remind", "let_slide", "break", "offer_promise")
ILLEGAL_MARKS = ("dating", "friend", "enemy", "invent a new promise")


def social_stage_enabled(context: Optional[Dict[str, Any]]) -> bool:
    ctx = context if isinstance(context, dict) else {}
    systems = ctx.get("systems") if isinstance(ctx.get("systems"), dict) else {}
    if systems.get("social_stage") is False:
        return False
    if ctx.get("combat_active"):
        return False
    if str(ctx.get("_dpr_mode") or "").lower() == "combat":
        return False
    return True


def build_social_stage(
    context: Dict[str, Any],
    user_input: str = "",
    *,
    regen: bool = False,
) -> Dict[str, Any]:
    """Deterministic stage for this beat. Empty legal means omit the inject."""
    if regen:
        restore_commitment_snapshot(context)
    else:
        snapshot_commitments(context)

    if not social_stage_enabled(context):
        return _empty_stage()

    facts: List[str] = []
    legal: List[str] = ["none"]
    open_rows = open_commitments(context)
    if open_rows:
        # The first row is the one a social take acts on. The rest are listed too:
        # a promise the narrator cannot see is a forgotten one.
        for row in open_rows:
            who = row.get("who") or "They"
            other = str(row.get("with") or "").strip()
            if other:
                facts.append(f"{who} has an open promise to {other}: {row['what']}.")
            else:
                facts.append(f"{who} has an open promise: {row['what']}.")
        legal.extend(["remind", "let_slide"])
        if player_line_hedges(user_input):
            legal.append("break")
    elif player_line_offers_promise(user_input):
        legal.append("offer_promise")

    legal = list(dict.fromkeys(legal))
    quiet = legal == ["none"]
    return {
        "facts": facts,
        "not_true": ["dating", "enemy"],
        "legal": legal,
        "illegal": list(ILLEGAL_MARKS),
        "quiet": quiet,
        "enabled": True,
    }


def _empty_stage() -> Dict[str, Any]:
    return {
        "facts": [],
        "not_true": [],
        "legal": ["none"],
        "illegal": list(ILLEGAL_MARKS),
        "quiet": True,
        "enabled": False,
    }


def format_social_stage_block(stage: Optional[Dict[str, Any]]) -> str:
    if not isinstance(stage, dict) or not stage.get("enabled"):
        return ""
    if stage.get("quiet") and not stage.get("facts"):
        return ""
    facts = [str(x).strip() for x in (stage.get("facts") or []) if str(x).strip()]
    if not facts:
        return ""
    return "Already true in this scene:\n" + "\n".join(facts) + _closing_line(facts)


def _closing_line(facts: List[str]) -> str:
    """How a promise ends. Without it, a 250-turn story opened 24 promises and closed none."""
    if not any(" has an open promise" in fact for fact in facts):
        return ""
    return (
        "\nWhen a promise ends in this beat, the <ledger> says so in the same words as here, then kept, broken, "
        "or dropped (called off, or replaced by a new plan): promise Name Name \"the words after the colon\" dropped"
    )


def social_stage_rule(stage: Optional[Dict[str, Any]]) -> str:
    if not format_social_stage_block(stage):
        return ""
    return "The facts in <social_stage> are already true.\n"
