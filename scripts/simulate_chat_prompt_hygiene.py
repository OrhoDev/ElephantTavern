"""Simulate a multi-turn chat through TurnPipeline with mocked LLMs.

Captures real assembled intent / narrator / analyst / referee prompt sizes as
history grows. Optionally compares HEAD vs working-tree hygiene cuts.

Usage:
  python scripts/simulate_chat_prompt_hygiene.py
  python scripts/simulate_chat_prompt_hygiene.py --compare
"""
from __future__ import annotations

import argparse
import asyncio
import json
import shutil
import subprocess
import sys
import tempfile
from copy import deepcopy
from pathlib import Path
from typing import Any, Dict, List, Optional
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
HYGIENE_FILES = [
    ROOT / "engine" / "context" / "runtime.py",
    ROOT / "engine" / "analyst.py",
    ROOT / "engine" / "authoring.py",
    ROOT / "engine" / "prompts" / "library.yaml",
]

# Scripted Ashfall Crossing chat — mixes social (intent skipped) and combat
# (intent runs when 2+ NPCs + kinetic).
CHAT_SCRIPT = [
    {
        "label": "T1_social_greet",
        "user": "I nod to Mira at the Crossing Gate and ask about the toll line.",
    },
    {
        "label": "T2_social_rumor",
        "user": "Any word from the Guild scribes about ash-lung names?",
    },
    {
        "label": "T3_combat_open",
        "user": (
            "A runner lunges from the fog — I shove him back hard and yell for "
            "Mira and Ren to flank while I hold the gate."
        ),
    },
    {
        "label": "T4_combat_press",
        "user": (
            "I drive a shoulder into the runner and shout for Mira to use Caldera Sprint "
            "while Ren covers the stall."
        ),
    },
    {
        "label": "T5_social_aftermath",
        "user": "I lower my hands and ask Mira if the Chapel still takes ash-lung patients after dark.",
    },
]


def _intent_json(npc_names: List[str]) -> str:
    plan: Dict[str, Any] = {"environment_event": "Ash fog thickens along the gate stones."}
    for name in npc_names:
        plan[name] = {
            "action": "holds position near the gate",
            "beat": "Guarded urgency — warn the player without wasting breath",
            "target": "Jordan Reed",
        }
    return json.dumps(plan)


def _narration_json(turn_label: str, speakers: List[str]) -> str:
    speaker = speakers[0] if speakers else "Mira Ashford"
    return json.dumps(
        {
            "narration": (
                f"[{turn_label}] Ash grit skates across the flagstones. "
                f"{speaker} shifts her mask and watches the queue."
            ),
            "dialogue": [
                {"id": "D1", "speaker": speaker, "text": "Keep your voice down at the gate."}
            ],
        }
    )


def _run_chat_once() -> Dict[str, Any]:
    """One full scripted chat; returns per-turn size rows + totals."""
    # Fresh imports after possible git checkout.
    for mod in list(sys.modules):
        if mod == "engine" or mod.startswith("engine."):
            del sys.modules[mod]

    from engine.context import create_context, commit_pending_turn_to_history
    from engine.pipeline import TurnPipeline
    from engine.state_manager import StateManager
    import engine.pipeline as pipeline_mod
    import engine.llm_router as llm_router_mod

    sm = StateManager(world_name="ashfall_crossing", enable_retriever=False)
    jordan = deepcopy(sm.get_character("jordan_reed") or sm.characters["jordan_reed"])
    mira = deepcopy(sm.get_character("mira_ashford") or sm.characters["mira_ashford"])
    ren = deepcopy(sm.get_character("ren_carver") or sm.characters["ren_carver"])
    for c in (jordan, mira, ren):
        if not isinstance(c, dict):
            raise RuntimeError(f"bad character payload: {c!r}")
        c.setdefault("state", {})
        c["state"].setdefault("stats", {"hp": 100, "max_hp": 100, "energy": 80, "max_energy": 100})
        c["state"].setdefault("relationships", {})
        c["state"].setdefault("inventory", [])
        c["state"].setdefault("unlocked_techniques", [])
    jordan["is_player"] = True
    jordan["character_id"] = "jordan_reed"
    mira["character_id"] = "mira_ashford"
    ren["character_id"] = "ren_carver"

    ctx = create_context(
        state_manager=sm,
        characters=[jordan, mira, ren],
        user_character="jordan_reed",
        scene="Crossing Gate",
        mode="api",
        starting_scenario="Ash drifts over the crossing. Toll argument at the gate.",
    )
    ctx["characters"] = [jordan, mira, ren]
    ctx["systems"] = {
        "lore": True,
        "techniques": True,
        "inventory": True,
        "analyst": True,
        "memory": True,
        "npc_intent": True,
        "rules_validation": True,
    }
    ctx["session_id"] = "prompt-hygiene-sim"
    ctx["memory_session_id"] = "prompt-hygiene-sim"
    ctx["memory_isolated"] = False

    captures: List[Dict[str, Any]] = []
    turn_index = {"i": 0}

    async def fake_llm_ask(task, prompt, system="", **kwargs):
        row = {
            "task": task,
            "prompt_chars": len(prompt or ""),
            "system_chars": len(system or ""),
            "turn": turn_index["i"],
        }
        captures.append(row)
        if task == "referee":
            return "VALID", 8, 2, None
        if task == "intent":
            npcs = [
                c["name"]
                for c in ctx["characters"]
                if not c.get("is_player") and c.get("name")
            ]
            return _intent_json(npcs), 40, 60, None
        if task == "narrator":
            label = CHAT_SCRIPT[min(turn_index["i"], len(CHAT_SCRIPT) - 1)]["label"]
            speakers = [c["name"] for c in ctx["characters"] if not c.get("is_player")]
            return _narration_json(label, speakers), 80, 120, None
        return "{}", 1, 1, None

    def fake_ask_sync(task, prompt, system="", **kwargs):
        # Analyst / classifier path.
        captures.append(
            {
                "task": task or "analyst",
                "prompt_chars": len(prompt or ""),
                "system_chars": len(system or ""),
                "turn": turn_index["i"],
            }
        )
        if "changes" in (system or "").lower() or "extract" in (prompt or "").lower()[:200]:
            return '{"changes": []}', 10, 10, None
        # Classifier / validator fallbacks
        if "state_relevant" in (prompt or "") or "classifier" in str(task):
            return '{"state_relevant": false, "confidence": 0.9, "categories": []}', 5, 5, None
        return '{"changes": []}', 10, 10, None

    # ask_sync signature used by analyst routing — capture by wrapping make_analyst
    def fake_analyst_ask(prompt, system="", temperature=0.2, max_tokens=512, **kwargs):
        captures.append(
            {
                "task": "analyst_extract",
                "prompt_chars": len(prompt or ""),
                "system_chars": len(system or ""),
                "turn": turn_index["i"],
            }
        )
        return '{"changes": []}', 10, 10, None

    def fake_classifier_ask(prompt, system="", temperature=0.1, max_tokens=256, **kwargs):
        captures.append(
            {
                "task": "analyst_classifier",
                "prompt_chars": len(prompt or ""),
                "system_chars": len(system or ""),
                "turn": turn_index["i"],
            }
        )
        return '{"state_relevant": true, "confidence": 0.8, "categories": ["mood"]}', 5, 5, None

    turns_out: List[Dict[str, Any]] = []

    async def _run_all():
        with (
            patch.object(pipeline_mod, "llm_ask", side_effect=fake_llm_ask),
            patch.object(pipeline_mod, "make_analyst_ask_fns", return_value=fake_analyst_ask),
            patch.object(pipeline_mod, "make_classifier_ask_fns", return_value=fake_classifier_ask),
            patch.object(llm_router_mod, "ask_sync", side_effect=fake_ask_sync),
        ):
            for i, step in enumerate(CHAT_SCRIPT):
                turn_index["i"] = i
                before_cap = len(captures)
                pipe = TurnPipeline(step["user"], ctx)
                result = await pipe.run()
                diag = (result or {}).get("diagnostics") or pipe.tc.diagnostics or {}
                dpr = diag.get("dpr") or {}
                intent_skip = diag.get("intent_skip") or {}
                decision_prompt = diag.get("decision_prompt") or ""
                narration_prompt = diag.get("narration_prompt") or pipe.tc.narration_prompt or ""
                system_chars = len(str(ctx.get("system") or ""))
                budget = ctx.get("_last_prompt_budget_debug") or {}

                turn_caps = captures[before_cap:]
                by_task: Dict[str, List[int]] = {}
                for c in turn_caps:
                    by_task.setdefault(c["task"], []).append(c["prompt_chars"])

                turns_out.append(
                    {
                        "label": step["label"],
                        "user": step["user"],
                        "ok": "error" not in (result or {}),
                        "dpr_mode": dpr.get("mode"),
                        "intent_skipped": bool(intent_skip.get("skipped")),
                        "intent_skip_reason": intent_skip.get("reason"),
                        "analyst_skip": (diag.get("analyst_skip") or {}),
                        "analyst_pipeline_status": (
                            (diag.get("analyst_pipeline") or {}).get("status")
                            or (diag.get("analyst_pipeline") or {}).get("skipped")
                            or (diag.get("analyst_pipeline") or {}).get("error")
                            or "ran"
                        ),
                        "history_len": len(ctx.get("history") or []),
                        "turn_count": ctx.get("turn_count"),
                        "decision_prompt_chars": len(decision_prompt),
                        "narration_prompt_chars": len(narration_prompt),
                        "narrator_system_chars": system_chars,
                        "prompt_budget_final_chars": budget.get("final_chars"),
                        "llm_prompt_chars_by_task": {k: max(v) for k, v in by_task.items()},
                        "narration_preview": str(
                            (result or {}).get("narration_text")
                            or pipe.tc.final_output
                            or ""
                        )[:160],
                    }
                )
                # Mirror live play: commit pending turn into <history> before next input.
                commit_pending_turn_to_history(ctx)
                # Keep combat DPR sticky after the opening fight beat.
                if step["label"] == "T3_combat_open":
                    ctx["combat_active"] = True
                if step["label"] == "T5_social_aftermath":
                    ctx["combat_active"] = False

    asyncio.run(_run_all())

    totals = {
        "decision_prompt_chars": sum(t["decision_prompt_chars"] for t in turns_out),
        "narration_prompt_chars": sum(t["narration_prompt_chars"] for t in turns_out),
        "analyst_extract_chars": sum(
            (t["llm_prompt_chars_by_task"].get("analyst_extract") or 0) for t in turns_out
        ),
        "referee_chars": sum(
            (t["llm_prompt_chars_by_task"].get("referee") or 0) for t in turns_out
        ),
    }
    return {"turns": turns_out, "totals": totals}


def _pct(before: int, after: int) -> str:
    if before <= 0:
        return "n/a"
    return f"{100.0 * (before - after) / before:+.1f}%"


def _compare() -> Dict[str, Any]:
    backup = Path(tempfile.mkdtemp(prefix="chat_hygiene_"))
    try:
        for f in HYGIENE_FILES:
            shutil.copy2(f, backup / f.name)

        print("Simulating chat AFTER (working tree)...")
        after = _run_chat_once()

        print("Checking out HEAD for BEFORE...")
        rels = [str(f.relative_to(ROOT)).replace("\\", "/") for f in HYGIENE_FILES]
        subprocess.run(["git", "checkout", "HEAD", "--", *rels], cwd=str(ROOT), check=True)

        print("Simulating chat BEFORE (HEAD)...")
        before = _run_chat_once()

        print("Restoring working tree...")
        for f in HYGIENE_FILES:
            shutil.copy2(backup / f.name, f)

        return {"before": before, "after": after}
    finally:
        for f in HYGIENE_FILES:
            src = backup / f.name
            if src.exists():
                shutil.copy2(src, f)
        shutil.rmtree(backup, ignore_errors=True)


def _print_report(payload: Dict[str, Any], *, compared: bool) -> None:
    if compared:
        before, after = payload["before"], payload["after"]
        print()
        print("=== Simulated chat prompt sizes (Ashfall Crossing, mocked LLM) ===")
        print(f"{'turn':<22} {'metric':<22} {'before':>8} {'after':>8} {'change':>8}")
        for i, (bt, at) in enumerate(zip(before["turns"], after["turns"])):
            label = at["label"]
            for key in (
                "decision_prompt_chars",
                "narration_prompt_chars",
            ):
                bv, av = int(bt[key]), int(at[key])
                print(f"{label:<22} {key:<22} {bv:8d} {av:8d} {_pct(bv, av):>8}")
            b_an = int(bt["llm_prompt_chars_by_task"].get("analyst_extract") or 0)
            a_an = int(at["llm_prompt_chars_by_task"].get("analyst_extract") or 0)
            print(f"{label:<22} {'analyst_extract':<22} {b_an:8d} {a_an:8d} {_pct(b_an, a_an):>8}")
            print(
                f"  dpr={at['dpr_mode']} intent_skip={at['intent_skipped']} "
                f"({at.get('intent_skip_reason')}) history={at['history_len']}"
            )
        print()
        print("Session totals:")
        for key in (
            "decision_prompt_chars",
            "narration_prompt_chars",
            "analyst_extract_chars",
            "referee_chars",
        ):
            bv, av = before["totals"][key], after["totals"][key]
            print(f"  {key}: {bv} -> {av} ({_pct(bv, av)})")
    else:
        data = payload
        print()
        print("=== Simulated chat (after only) ===")
        for t in data["turns"]:
            an = t["llm_prompt_chars_by_task"].get("analyst_extract") or 0
            print(
                f"{t['label']}: dpr={t['dpr_mode']} intent_skip={t['intent_skipped']} "
                f"decision={t['decision_prompt_chars']} narrator={t['narration_prompt_chars']} "
                f"analyst={an} hist={t['history_len']}"
            )
        print("totals:", data["totals"])


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--compare",
        action="store_true",
        help="Compare HEAD vs working tree on the same chat script",
    )
    args = parser.parse_args()

    if args.compare:
        payload = _compare()
    else:
        payload = _run_chat_once()

    _print_report(payload, compared=args.compare)

    out = ROOT / "logs" / "PROMPT_HYGIENE_CHAT_SIM.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"\nWrote {out}")


if __name__ == "__main__":
    main()
