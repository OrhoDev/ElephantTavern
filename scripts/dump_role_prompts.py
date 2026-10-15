#!/usr/bin/env python3
"""Print exact LLM prompts per play-path role (system + user) with section sizes.

Usage:
  python scripts/dump_role_prompts.py
  python scripts/dump_role_prompts.py --session-id scott_pilgrim_Hopefully_works_20260925_134928
  python scripts/dump_role_prompts.py --world scott_pilgrim --user-input "We're not friends?"
  python scripts/dump_role_prompts.py --write-dir ./prompt_dump
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

_TAG_RE = re.compile(
    r"<(?P<tag>[a-z_]+)>\s*(.*?)\s*</(?P=tag)>",
    re.DOTALL | re.IGNORECASE,
)


def _section_after(text: str, marker: str) -> str:
    idx = text.find(marker)
    if idx < 0:
        return ""
    rest = text[idx + len(marker) :]
    nxt = rest.find("\n[")
    if nxt > 0:
        return rest[:nxt].strip()
    return rest.strip()[:8000]


def _tag_sizes(text: str) -> Dict[str, int]:
    out: Dict[str, int] = {}
    for m in _TAG_RE.finditer(text or ""):
        out[m.group("tag").lower()] = len((m.group(2) or "").strip())
    for key, marker in (
        ("static_world_state", "[1] STATIC WORLD STATE"),
        ("dynamic_entity_state", "[2] DYNAMIC ENTITY STATE"),
        ("active_relations", "[3] ACTIVE RELATIONS"),
    ):
        block = _section_after(text, marker)
        if block:
            out[key] = len(block)
    return dict(sorted(out.items(), key=lambda kv: -kv[1]))


def _library_roles() -> List[Tuple[str, int]]:
    from engine.context.prompt_system import get_prompt_library_section

    names = (
        "kernel",
        "social",
        "combat",
        "dramatic",
        "style",
        "prose_craft_authoring",
        "decision",
        "analyst_extractor",
        "analyst_validator",
        "analyst_mood_base",
        "analyst_mood_combat_addon",
        "time_elapsed_classifier",
    )
    rows = []
    for name in names:
        body = get_prompt_library_section(name, default="")
        rows.append((name, len(body)))
    return rows


def _write_library_sections(out_dir: Path) -> None:
    from engine.context.prompt_system import get_prompt_library_section

    lib_dir = out_dir / "library"
    lib_dir.mkdir(parents=True, exist_ok=True)
    for name, _size in _library_roles():
        body = get_prompt_library_section(name, default="")
        (lib_dir / f"{name}.txt").write_text(body or "", encoding="utf-8")


def _write_claude_editable_extras(out_dir: Path) -> None:
    """World few-shots, character dialogue samples, assembly strings Claude can rewrite."""
    import json as _json

    from engine.narration_pacing import (
        CAST_TIERS,
        PROSE_TIERS,
        narration_length_hint,
        narration_cast_directives,
    )
    from engine.context.prompts.system import _output_contract_narration, compose_narrator_brief
    from engine.narration_panels.few_shot import _generic_spliced_few_shot
    from engine.paths import resource_root

    root = resource_root()
    worlds_dir = root / "worlds"
    chars_dir = root / "library" / "characters"

    # World narrator briefs + examples.json
    w_out = out_dir / "world_briefs"
    e_out = out_dir / "world_examples"
    w_out.mkdir(parents=True, exist_ok=True)
    e_out.mkdir(parents=True, exist_ok=True)
    if worlds_dir.is_dir():
        for world_path in sorted(worlds_dir.iterdir()):
            if not world_path.is_dir():
                continue
            cfg_path = world_path / "config.json"
            if cfg_path.is_file():
                try:
                    cfg = _json.loads(cfg_path.read_text(encoding="utf-8"))
                except Exception:
                    cfg = {}
                brief = compose_narrator_brief(cfg if isinstance(cfg, dict) else {})
                (w_out / f"{world_path.name}.txt").write_text(
                    brief or "(empty brief)",
                    encoding="utf-8",
                )
            ex_path = world_path / "examples.json"
            if ex_path.is_file():
                raw = ex_path.read_text(encoding="utf-8")
                (e_out / f"{world_path.name}.examples.json").write_text(
                    raw,
                    encoding="utf-8",
                )
                try:
                    data = _json.loads(raw)
                except Exception:
                    data = {}
                lines = [f"# {world_path.name} few-shot examples\n"]
                if isinstance(data, dict):
                    for tier, row in data.items():
                        if not isinstance(row, dict):
                            continue
                        lines.append(f"## {tier}")
                        lines.append(f"INPUT:\n{row.get('input') or ''}\n")
                        lines.append(f"OUTPUT:\n{row.get('output') or ''}\n")
                (e_out / f"{world_path.name}.examples.txt").write_text(
                    "\n".join(lines),
                    encoding="utf-8",
                )

    # Character card example_dialogue / mes_example
    c_out = out_dir / "character_dialogue"
    c_out.mkdir(parents=True, exist_ok=True)
    if chars_dir.is_dir():
        for path in sorted(chars_dir.glob("*.json")):
            try:
                data = _json.loads(path.read_text(encoding="utf-8"))
            except Exception:
                continue
            if not isinstance(data, dict):
                continue
            name = str(data.get("name") or path.stem)
            ex = str(data.get("example_dialogue") or data.get("mes_example") or "").strip()
            if not ex:
                continue
            (c_out / f"{path.stem}.txt").write_text(
                f"# {name}\n\n{ex}\n",
                encoding="utf-8",
            )

    # Assembly surfaces not in library.yaml
    a_out = out_dir / "assembly"
    a_out.mkdir(parents=True, exist_ok=True)
    (a_out / "output_contract_structured.txt").write_text(
        _output_contract_narration(None, structured=True, allow_scene_update=False),
        encoding="utf-8",
    )
    (a_out / "output_contract_legacy.txt").write_text(
        _output_contract_narration(None, structured=False, allow_scene_update=False),
        encoding="utf-8",
    )
    generic = _generic_spliced_few_shot()
    (a_out / "generic_few_shot.input.txt").write_text(
        str(generic.get("input") or ""), encoding="utf-8"
    )
    (a_out / "generic_few_shot.output.txt").write_text(
        str(generic.get("output") or ""), encoding="utf-8"
    )

    length_lines = ["# narration_pacing length hints\n"]
    for tier in sorted(PROSE_TIERS):
        length_lines.append(f"## {tier}")
        length_lines.append(
            narration_length_hint({"session_prefs": {"narration_verbosity": tier}})
        )
        length_lines.append("")
    (a_out / "narration_length_hints.txt").write_text(
        "\n".join(length_lines), encoding="utf-8"
    )

    cast_lines = ["# narration_pacing cast focus\n"]
    for tier in sorted(CAST_TIERS):
        focus, variety = narration_cast_directives(
            {"session_prefs": {"narration_cast": tier}}
        )
        cast_lines.append(f"## {tier}")
        cast_lines.append(focus)
        cast_lines.append(variety)
        cast_lines.append("")
    (a_out / "narration_cast_hints.txt").write_text(
        "\n".join(cast_lines), encoding="utf-8"
    )

    from engine.analyst.extract import build_extractor_prompt

    _sys, user, _fit = build_extractor_prompt(
        "msg",
        "{}",
        extraction_mode="social",
        extract_context={"_analyst_material": {"hit": False}},
    )
    (a_out / "analyst_extract_user_shape_social.txt").write_text(user, encoding="utf-8")
    (a_out / "INDEX.txt").write_text(
        "Claude-editable surfaces outside library.yaml\n"
        "=============================================\n"
        "- world_briefs/*.txt — per-world system_directive (+ narrator_style)\n"
        "- world_examples/*.examples.txt — worlds/*/examples.json few-shots\n"
        "- character_dialogue/*.txt — library character example_dialogue / mes_example\n"
        "- assembly/output_contract_*.txt — narrator JSON/legacy contract + few-shot\n"
        "- assembly/generic_few_shot.* — router few-shot when world vignette unused\n"
        "- assembly/narration_*_hints.txt — length and cast turn-frame strings\n"
        "- assembly/analyst_extract_user_shape_social.txt — extractor user scaffold\n",
        encoding="utf-8",
    )


def _load_context_from_session(session_id: str) -> dict:
    from api.state import deepcopy_context
    from engine.context import load_session

    data = load_session(session_id)
    if not data:
        raise SystemExit(f"Session not found: {session_id}")
    raw_ctx = data.get("context")
    if not isinstance(raw_ctx, dict):
        raise SystemExit("Session package missing context")
    ctx = deepcopy_context(raw_ctx)
    meta = data.get("metadata") if isinstance(data.get("metadata"), dict) else {}
    ctx.setdefault("memory_session_id", session_id)
    if meta.get("world"):
        ctx.setdefault("world_name", meta.get("world"))
    return ctx


def _fixture_context(world: str, user_input: str, history_beats: int) -> dict:
    from engine.context import create_context
    from engine.state_manager import StateManager
    from engine.turn_history import ingest_narrator_turn, ingest_player_turn

    sm = StateManager(world_name=world)
    chars = []
    for key in list(getattr(sm, "characters", {}) or {})[:3]:
        c = sm.get_character(key)
        if c:
            chars.append(c)
    if not chars:
        chars = [{"name": "Kim Pine", "character_id": "kim", "state": {}}]
    user = str(chars[0].get("name") or "Player")
    hist = []
    for i in range(history_beats):
        hist.append(ingest_player_turn(f"Player beat {i}: {user_input[:40]}"))
        hist.append(
            ingest_narrator_turn(
                f"Narrator beat {i}: snow, cab heater, neon — scene continues. " + ("y" * 200)
            )
        )
    ctx = create_context(
        state_manager=sm,
        characters=chars,
        user_character=user,
        scene="Sidewalk",
        mode="api",
    )
    ctx["history"] = hist
    ctx["turn_count"] = history_beats
    ctx["chrono"] = {
        "enabled": True,
        "day": 1,
        "minutes": 19 * 60 + 30,
        "start_weekday": 0,
        "minutes_per_turn": 0,
        "tick_opt_in": False,
    }
    ctx["systems"] = ctx.get("systems") or {"analyst": True}
    return ctx


def _narrator_prompts(ctx: dict, user_input: str, tier: str) -> Tuple[str, str, dict]:
    from engine.context import build_prompt, compile_system_prompt
    from engine.context.roster_labels import user_character_label_for_prompt
    from engine.pipeline.dpr import resolve_dpr
    from engine.pipeline.turn import TurnContextState

    tc = TurnContextState(user_input=user_input, context=ctx)
    dpr = resolve_dpr(tc)
    ctx["_dpr_mode"] = dpr.get("mode")
    ctx.setdefault("diagnostics", {})["dpr"] = dpr
    te = ctx.get("token_economy") or {}
    user_label = user_character_label_for_prompt(ctx)
    system = compile_system_prompt(tier, user_label, ctx, te)
    user = build_prompt(ctx, user_input, npc_decisions="")
    dbg = {
        "sections": _tag_sizes(user),
        "memory_debug": ctx.get("_last_memory_retrieval_debug"),
        "budget": ctx.get("_last_prompt_budget_debug"),
        "prompt_memory": ctx.get("_last_prompt_memory_debug"),
        "dpr_mode": (ctx.get("_dpr_mode") or ctx.get("diagnostics", {}).get("dpr", {})),
    }
    return system, user, dbg


def _intent_prompts(ctx: dict, user_input: str) -> Tuple[str, str, str]:
    from engine.context import build_decision_prompt, get_decision_system_prompt

    system = get_decision_system_prompt()
    user = build_decision_prompt(ctx, user_input)
    skip_reason = ""
    if not user.strip():
        skip_reason = "empty (social / single NPC / defeated — intent skipped on play path)"
    return system, user, skip_reason


def _analyst_prompts(
    ctx: dict,
    user_input: str,
    narration: str,
) -> Tuple[str, str]:
    from engine.analyst.context import assemble_analyst_turn_message
    from engine.analyst.extract import build_extractor_prompt
    from engine.context.roster_labels import user_character_label_for_prompt
    from engine.memory_store import world_id_from_context
    from engine.analyst import get_entity_id_by_name, resolve_entity_attributes_for_context
    import json as _json

    player_label = user_character_label_for_prompt(ctx)
    message = assemble_analyst_turn_message(
        player_label,
        user_input,
        narration,
        context=ctx,
        diagnostics=ctx.get("_last_memory_retrieval_debug"),
    )
    chars = [c["name"] for c in ctx.get("characters", []) if c.get("name")]
    db_state = {}
    try:
        wid = world_id_from_context(ctx)
    except ValueError:
        wid = "isolated"
    for name in chars:
        eid = get_entity_id_by_name(name, world_id=wid)
        if eid:
            db_state[name] = resolve_entity_attributes_for_context([eid], ctx).get(eid, {})
    mode = "social" if str(ctx.get("_dpr_mode") or "").lower() == "social" else "combat"
    system, prompt, _fit = build_extractor_prompt(
        message,
        _json.dumps(db_state, ensure_ascii=False),
        roster=chars,
        extraction_mode=mode,
        user_input=user_input,
        narration=narration,
        extract_context=ctx,
    )
    return system, prompt


def _write_role(out_dir: Path, role: str, system: str, user: str) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"{role}.system.txt").write_text(system or "", encoding="utf-8")
    (out_dir / f"{role}.user.txt").write_text(user or "", encoding="utf-8")


def _print_role(name: str, system: str, user: str, extra: Optional[dict] = None) -> None:
    print(f"\n{'=' * 72}")
    print(f"  ROLE: {name}")
    print(f"  system: {len(system or '')} chars  |  user: {len(user or '')} chars")
    if extra:
        for k, v in extra.items():
            if isinstance(v, dict):
                print(f"  {k}: {json.dumps(v, default=str)[:500]}")
            else:
                print(f"  {k}: {v}")
    if user:
        print("  user sections (chars, descending):")
        for tag, size in _tag_sizes(user).items():
            print(f"    {tag}: {size}")
    if system:
        preview = (system[:400] + "…") if len(system) > 400 else system
        print(f"  system preview:\n    {preview.replace(chr(10), chr(10) + '    ')}")


def main() -> None:
    ap = argparse.ArgumentParser(description="Dump LLM prompts per role")
    ap.add_argument("--session-id", help="Load context from saves/engine.db session")
    ap.add_argument("--world", default="scott_pilgrim", help="World for fixture mode")
    ap.add_argument("--user-input", default="We're not friends?", help="Player line to simulate")
    ap.add_argument(
        "--narration",
        default="Kim stares out the cab window. The heater rattles.",
        help="Latest narration (for analyst message)",
    )
    ap.add_argument("--history-beats", type=int, default=8, help="Fixture history turns")
    ap.add_argument("--tier", default="tier3", help="Narrator tier label")
    ap.add_argument("--write-dir", help="Write full system/user text files per role")
    args = ap.parse_args()

    if args.session_id:
        ctx = _load_context_from_session(args.session_id)
    else:
        ctx = _fixture_context(args.world, args.user_input, args.history_beats)

    print("Prompt library sections (system YAML bodies, chars):")
    for name, size in _library_roles():
        print(f"  {name}: {size}")

    print("\nPlay-path roles today: narrator (always), analyst extract (when enabled),")
    print("intent (combat + 2+ acting NPCs only). Referee/time classifier/validator/gate off path.")

    nar_sys, nar_user, nar_dbg = _narrator_prompts(ctx, args.user_input, args.tier)
    _print_role("narrator", nar_sys, nar_user, {
        "budget_final_chars": (nar_dbg.get("budget") or {}).get("final_chars"),
        "memory_hits": (nar_dbg.get("memory_debug") or {}).get("hit_count"),
    })

    intent_sys, intent_user, skip = _intent_prompts(ctx, args.user_input)
    _print_role(
        "intent (NPC decision)",
        intent_sys,
        intent_user,
        {"skip": skip} if skip else None,
    )

    try:
        ana_sys, ana_user = _analyst_prompts(ctx, args.user_input, args.narration)
        _print_role("analyst extract", ana_sys, ana_user)
    except Exception as ex:
        print(f"\n  analyst extract: skipped ({type(ex).__name__}: {ex})")

    inactive = [
        ("referee", "removed — hard rules in narrator system only"),
        ("time_elapsed_classifier", "not on play path — time_skip in analyst"),
        ("analyst_validator", "not on play path — Python validates"),
    ]
    print(f"\n{'=' * 72}")
    print("  INACTIVE ON PLAY PATH")
    for role, note in inactive:
        print(f"    {role}: {note}")

    if args.write_dir:
        out = Path(args.write_dir)
        _write_library_sections(out)
        _write_claude_editable_extras(out)
        _write_role(out, "narrator", nar_sys, nar_user)
        _write_role(out, "intent", intent_sys, intent_user)
        try:
            ana_sys, ana_user = _analyst_prompts(ctx, args.user_input, args.narration)
            _write_role(out, "analyst_extract", ana_sys, ana_user)
        except Exception as ex:
            print(f"  analyst write skipped ({type(ex).__name__}: {ex})")
        from engine.context.prompt_system import (
            get_analyst_validator_system_prompt,
            get_time_elapsed_classifier_system_prompt,
        )

        (out / "analyst_validator.system.txt").write_text(
            get_analyst_validator_system_prompt() or "", encoding="utf-8"
        )
        (out / "time_elapsed_classifier.system.txt").write_text(
            get_time_elapsed_classifier_system_prompt() or "", encoding="utf-8"
        )
        (out / "README.txt").write_text(
            "Copyable prompt dump\n"
            "====================\n"
            "- CONTEXT_FOR_PROMPT_REWRITE.txt — product briefing for prompt authors\n"
            "- library/*.txt — raw YAML sections from engine/prompts/library.yaml\n"
            "- narrator.system.txt / narrator.user.txt — fully assembled narrator turn\n"
            "- intent.system.txt / intent.user.txt — NPC decision prompts\n"
            "- analyst_extract.system.txt / analyst_extract.user.txt — extractor\n"
            "- analyst_validator.system.txt — inactive on play path\n"
            "- time_elapsed_classifier.system.txt — inactive (policy also used as Tier-B hint)\n"
            "- world_briefs/ — per-world narrator orders (system_directive)\n"
            "- world_examples/ — worlds/*/examples.json few-shots (txt + json)\n"
            "- character_dialogue/ — card example_dialogue / mes_example\n"
            "- assembly/ — output_contract, generic few-shot, length/cast hints (see assembly/INDEX.txt)\n"
            "\n"
            "Narrator system = compile_system_prompt (kernel + protocol + style + world brief).\n"
            "Narrator user = build_prompt (entities, history, turn frame, memory blocks).\n",
            encoding="utf-8",
        )
        print(f"\nWrote files under {out.resolve()}")


if __name__ == "__main__":
    main()
