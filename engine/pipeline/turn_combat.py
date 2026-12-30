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


def canonical_technique_id(tech: str, catalog) -> str:
    """Catalog id for a technique key or display name."""
    from engine.technique_mechanics import lookup_technique_entry

    key = str(tech or "").strip()
    if not key:
        return ""
    entry = lookup_technique_entry(key, catalog)
    if isinstance(entry, dict):
        tid = str(entry.get("id") or "").strip()
        if tid:
            return tid.lower()
        if isinstance(catalog, dict):
            for cid, row in catalog.items():
                if row is entry:
                    found = str(cid or "").strip()
                    if found:
                        return found.lower()
    return key.lower()


def npc_technique_already_charged(tc, character, tech: str, catalog) -> bool:
    """True when this turn already committed this NPC's use of this technique."""
    if not isinstance(character, dict):
        return False
    tech_id = canonical_technique_id(tech, catalog)
    if not tech_id:
        return False
    diagnostics = getattr(tc, "diagnostics", None) or {}
    charges = diagnostics.get("npc_technique_charges")
    if not isinstance(charges, list):
        return False
    name = str(character.get("name") or "").strip().lower()
    cid = str(character.get("character_id") or character.get("char_key") or "").strip().lower()
    for row in charges:
        if not isinstance(row, dict):
            continue
        if canonical_technique_id(str(row.get("tech") or ""), catalog) != tech_id:
            continue
        row_name = str(row.get("npc") or "").strip().lower()
        row_id = str(row.get("character_id") or "").strip().lower()
        if name and row_name and name == row_name:
            return True
        if cid and row_id and cid == row_id:
            return True
    return False


class CombatStages:
    """Preflight commands, technique math, and occupancy encounter."""

    async def _stage_preflight_commands(self):
        tc = self.tc
        try:
            from engine.story_people import restore_kept_people

            restore_kept_people(tc.context)
        except Exception as exc:  # the turn matters more than one missing card
            tc.diagnostics["kept_people_error"] = type(exc).__name__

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
            tc.tech_by_command = True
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
            # Commit them here. Intent is often skipped, and nothing else read
            # the old deferred flag.
            directed = None
            if not use_tid:
                directed = resolve_directed_technique_order(
                    str(tc.raw_user_input or tc.user_input or ""),
                    tc.context,
                )
            if directed:
                self._commit_directed_npc_technique(directed[0], directed[1])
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

    def _commit_directed_npc_technique(self, npc_name: str, tech_id: str) -> None:
        """Charge a player-ordered NPC catalog technique without an intent LLM.

        A successful commit is a real combat move (`is_combat`) but not a player
        self-use (`tech_name` stays empty so vitals do not strike the named NPC
        as if the player had cast). A later intent pass must not charge it again.
        """
        tc = self.tc
        from engine.combat_state import is_defeated
        from engine.context import get_active_character, is_session_player
        from engine.technique_mechanics import (
            commit_technique_use,
            snapshot_technique_charge_state,
        )

        catalog = getattr(tc.state, "techniques_catalog", None)
        npc = get_active_character(tc.context, npc_name)
        display = str(npc_name or "").strip()
        if isinstance(npc, dict):
            display = str(npc.get("name") or display).strip() or display
        tech_key = canonical_technique_id(tech_id, catalog) or str(tech_id or "").strip()

        def _refuse(reason: str) -> None:
            tc.is_combat = False
            tc.tech_name = None
            tc.diagnostics["technique_directive"] = {
                "npc": display,
                "tech": tech_key,
                "committed": False,
                "reason": reason,
            }

        if (
            not isinstance(npc, dict)
            or is_session_player(npc, tc.context)
            or is_defeated(npc)
        ):
            _refuse("npc_unavailable")
            return

        tc.technique_charge_snapshots.append(
            (npc, snapshot_technique_charge_state(npc))
        )
        ok, blocker = commit_technique_use(
            npc,
            tech_key,
            getattr(tc.state, "config", None),
            catalog=catalog,
            turn_events=tc.turn_events,
        )
        if not ok:
            tc.diagnostics["npc_technique_rejections"] = [{
                "npc": display,
                "technique": tech_key,
                "reason": str(blocker or "blocked"),
            }]
            _refuse(str(blocker or "blocked"))
            return

        cid = str(npc.get("character_id") or npc.get("char_key") or "").strip()
        tc.is_combat = True
        tc.tech_name = None
        tc.diagnostics["technique_directive"] = {
            "npc": display,
            "tech": tech_key,
            "committed": True,
            "character_id": cid,
        }
        tc.diagnostics["npc_technique_charges"] = [{
            "npc": display,
            "character_id": cid,
            "tech": tech_key,
        }]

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

