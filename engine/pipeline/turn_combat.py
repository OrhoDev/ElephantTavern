"""Combat, slash-command preflight, and occupancy encounter stages."""

from __future__ import annotations

import logging

from engine.chat import (
    apply_use_prefix,
    handle_command,
    is_combat_move,
    is_narration_slash_prefix,
    resolve_directed_technique_order,
)
from engine.context import get_active_character

logger = logging.getLogger("engine.pipeline.turn")


class CombatStages:
    """Preflight commands, technique math, and occupancy encounter."""

    async def _stage_preflight_commands(self):
        tc = self.tc

        raw = str(tc.raw_user_input or tc.user_input or "")
        # /ooc and /use start a play turn; they are not mechanical command exits.
        if raw.startswith("/") and not is_narration_slash_prefix(raw):
            cmd_events = []
            handle_command(raw, tc.context, cmd_events)
            panels = list(cmd_events) if cmd_events else [{"type": "system", "text": "Command executed (no output)."}]
            tc.diagnostics["command_mode"] = True
            tc.diagnostics["command_input"] = raw
            tc.diagnostics["llm_stages"] = {
                "referee": False,
                "intent": False,
                "narrator": False,
                "analyst": False,
            }
            tc.diagnostics["command_panels"] = panels
            tc.result = {
                "scene": tc.context["scene"],
                "panels": panels,
                "characters": tc.context["characters"],
                "world_state": tc.context["world_state"],
                "chrono": tc.context.get("chrono", {}),
                "session_prefs": tc.context.get("session_prefs", {}),
                "diagnostics": {
                    "command_mode": True,
                    "command_input": raw,
                    "turn_count_before": tc.context.get("turn_count", 0),
                    "llm_stages": tc.diagnostics["llm_stages"],
                    "command_panels": panels,
                },
            }
            tc.early_exit = True

    async def _stage_combat_math(self):
        tc = self.tc
        rewritten, use_tid = apply_use_prefix(tc.user_input, tc.context)
        if rewritten is not None:
            tc.user_input = rewritten
        is_combat, tech_name = is_combat_move(tc.user_input, tc.context)
        if use_tid:
            is_combat, tech_name = True, use_tid
        tc.is_combat = is_combat
        tc.tech_name = tech_name
        systems = tc.context.get("systems") or {}
        if is_combat and systems.get("techniques") is False:
            # Techniques stay in the catalog. A named move must not consume the turn.
            tc.diagnostics["player_technique_skipped"] = "techniques_disabled"
            tc.is_combat = False
            tc.tech_name = None
            return

        if is_combat:
            # NPC-directed orders ("tell Mira to use X") are not player self-use.
            # Defer charging to _apply_npc_technique_rules after intent.
            directed = None
            if not use_tid:
                directed = resolve_directed_technique_order(
                    str(tc.raw_user_input or tc.user_input or ""),
                    tc.context,
                )
            if directed:
                npc_name, directed_tech = directed
                tc.is_combat = False
                tc.tech_name = None
                tc.diagnostics["technique_directive"] = {
                    "npc": npc_name,
                    "tech": directed_tech,
                    "deferred": "npc_intent",
                }
                return

            active_char = get_active_character(tc.context, tc.context['user_character'])
            if active_char is None:
                tc.diagnostics["player_technique_rejection"] = {
                    "tech": tech_name,
                    "reason": f"Character '{tc.context['user_character']}' not found in scene.",
                }
                tc.is_combat = False
                tc.tech_name = None
                return

            from engine.technique_mechanics import commit_technique_use, snapshot_technique_charge_state

            tc.technique_charge_snapshots.append(
                (active_char, snapshot_technique_charge_state(active_char))
            )
            ok, blocker = commit_technique_use(
                active_char,
                tech_name,
                tc.state.config,
                catalog=getattr(tc.state, "techniques_catalog", None),
                turn_events=tc.turn_events,
            )
            if not ok:
                # Gate records the miss. Narration still runs, and nothing is charged.
                rej = {
                    "tech": tech_name,
                    "reason": str(blocker or "blocked"),
                }
                tc.diagnostics["player_technique_rejection"] = rej
                tc.context["_turn_technique_rejection"] = rej
                tc.is_combat = False
                tc.tech_name = None
                return
            return

        # Soft warn when the player names a Title-Case move that isn't in the catalog.
        from engine.technique_mechanics import claimed_named_technique, lookup_technique_entry

        catalog = getattr(tc.state, "techniques_catalog", None)
        claimed = claimed_named_technique(tc.user_input)
        if claimed and not lookup_technique_entry(claimed, catalog):
            tc.diagnostics["unknown_player_technique"] = claimed
        elif rewritten is not None and not use_tid:
            # `/use Made Up Name` with no catalog match.
            raw = str(tc.raw_user_input or "").strip()
            rest = raw.split(None, 1)[1].strip() if raw.lower().startswith("/use") and " " in raw else ""
            if rest:
                tip = rest.split(None, 1)[0].strip().strip('"').strip("'")
                # Prefer multi-word Title Case from the /use rest when present.
                claimed = claimed_named_technique(f"I use {rest}") or tip
                if claimed and not lookup_technique_entry(claimed, catalog):
                    tc.diagnostics["unknown_player_technique"] = claimed

    async def _stage_occupancy_encounter(self):
        """Drop old-site locals, stamp travel, then inject authored occupants."""
        tc = self.tc
        from engine.presence.preflight import (
            apply_travel_result_to_turn,
            run_travel_occupancy_cycle,
        )
        from engine.secrets import tick_secret_reveals

        tick_secret_reveals(tc.context)
        from engine.continuation import is_continuation_turn

        systems = tc.context.get("systems") if isinstance(tc.context, dict) else None
        analyst_likely = (
            isinstance(systems, dict)
            and systems.get("analyst") is not False
            and not is_continuation_turn(tc.context)
            and not bool(tc.diagnostics.get("command_mode"))
        )
        # Player-line travel cues SITE MOVE only — narrator <scene_update>
        # commits place; occupancy inject runs after that commit.
        result = run_travel_occupancy_cycle(
            tc.context,
            user_input=tc.user_input,
            early_drop_locals=not analyst_likely,
            run_tier_a=True,
            encounter_if_no_move=True,
            durable_tier_a=not analyst_likely,
        )
        apply_travel_result_to_turn(tc, result)

