"""Before/after prompt size comparison using HEAD vs working tree."""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FILES = [
    ROOT / "engine" / "context" / "runtime.py",
    ROOT / "engine" / "analyst.py",
    ROOT / "engine" / "authoring.py",
    ROOT / "engine" / "prompts" / "library.yaml",
]


def _measure() -> dict:
    """Fresh interpreter so imports pick up checked-out sources."""
    code = r"""
import json
from engine.analyst import run_extractor
from engine.context import build_decision_prompt, build_prompt, create_context, compile_system_prompt
from engine.message_format import format_analyst_turn_message
from engine.state_manager import StateManager

sm = StateManager(world_name="standalone", enable_retriever=False)
player = {
    "name": "Jordan Reed", "character_id": "jordan_reed", "is_player": True,
    "appearance": "Travel cloak, mud-caked boots.",
    "psychology_and_rp": "Practical, dry humor under stress.",
    "goals": ["survive the crossing"], "speech_style": "Short, concrete sentences.",
    "example_dialogue": [{"speaker": "Jordan Reed", "text": "Toll first. Questions later."}],
    "base_techniques": ["caldera-sprint"],
    "state": {"stats": {"hp": 100, "max_hp": 100, "energy": 80, "max_energy": 100},
              "relationships": {}, "inventory": [{"id": "guild-toll-chit", "name": "Guild Toll Chit", "qty": 1}],
              "unlocked_techniques": []},
}
mira = {
    "name": "Mira Ashford", "character_id": "mira_ashford",
    "appearance": "Scout leathers, ash-filter mask at her belt.",
    "psychology_and_rp": "Careful scout; measures words; protective of ash-lung patients.",
    "goals": ["keep the Chapel quiet", "avoid Guild notice"], "enemies": [],
    "combat_behavior": "Opens distance; uses Caldera Sprint to break contact.",
    "speech_style": "Low voice, clipped; rarely jokes.",
    "example_dialogue": [
        {"speaker": "Mira Ashford", "text": "Don't say that name at the gate."},
        {"speaker": "Mira Ashford", "text": "Mask on. Fog thickens north."},
    ],
    "base_techniques": ["ember-lance", "ash-veil", "caldera-sprint"],
    "state": {"stats": {"hp": 100, "max_hp": 100, "energy": 90, "max_energy": 100},
              "relationships": {}, "inventory": [{"id": "ash-filter-mask", "name": "Ash-filter Mask", "qty": 1}],
              "unlocked_techniques": []},
}
ren = {
    "name": "Ren Carver", "character_id": "ren_carver",
    "appearance": "Market apron, brass scale.",
    "psychology_and_rp": "Restless merchant; hears every rumor twice.",
    "goals": ["keep the stall open"], "enemies": [],
    "combat_behavior": "Runs or bargains; does not fight.",
    "speech_style": "Fast talk; market cadence.",
    "example_dialogue": [{"speaker": "Ren Carver", "text": "Ash fog hides pickpockets after five meters."}],
    "base_techniques": [],
    "state": {"stats": {"hp": 80, "max_hp": 80, "energy": 50, "max_energy": 50},
              "relationships": {}, "inventory": [], "unlocked_techniques": []},
}
out = {}
for label, combat in (("social", False), ("combat", True)):
    chars = [player, mira] if not combat else [player, mira, ren]
    ctx = create_context(
        state_manager=sm, characters=chars, user_character="jordan_reed",
        scene="Crossing Gate", mode="api",
        starting_scenario="Ash drifts over the crossing. Toll argument at the gate.",
    )
    ctx["characters"] = chars
    ctx["_dpr_mode"] = "combat" if combat else "social"
    ctx["systems"] = {"lore": True, "techniques": True, "inventory": True,
                      "analyst": True, "memory": True, "npc_intent": True}
    ctx["history"] = [
        {"role": "user", "content": "I nod to Mira at the gate."},
        {"role": "assistant", "content": "Mira adjusts her mask and watches the queue."},
        {"role": "user", "content": "Any word from the Guild scribes?"},
        {"role": "assistant", "content": 'Ren leans on the booth. "They want names for every cough."'},
    ]
    user = ("I tell Mira to flank while I hold the runner." if combat
            else "I ask Mira about the toll argument.")
    intent = build_decision_prompt(ctx, user)
    # Live turns overwrite system via YAML compile before build_prompt.
    ctx["system"] = compile_system_prompt("tier3", "Jordan Reed", ctx)
    narrator = build_prompt(ctx, user)
    captured = {}
    def ask(prompt, system, temperature=0.2, max_tokens=512):
        captured["prompt"] = prompt
        return '{"changes": []}', 0, 0, None
    msg = format_analyst_turn_message(
        "Jordan Reed", "I hand Mira the key.", "Mira takes the iron key without smiling.")
    run_extractor(
        msg, '{"Mira Ashford": {"status.mood": "guarded"}}', ask,
        roster=["Jordan Reed", "Mira Ashford"],
        witnesses=["Jordan Reed", "Mira Ashford"],
        extraction_mode="social" if not combat else "combat",
    )
    dbg = ctx.get("_last_prompt_budget_debug") or {}
    out[label] = {
        "intent_user": len(intent),
        "narrator_user": len(narrator),
        "analyst_user": len(captured["prompt"]),
        "decision_system": len((__import__("engine.context.runtime", fromlist=["get_decision_system_prompt"]).get_decision_system_prompt() or "")),
        "narrator_system": len(ctx.get("system") or ""),
        "intent_has_message_format": "message_format" in intent.lower(),
        "intent_has_dialogue_key": '"dialogue":' in intent,
        "analyst_has_ren_fewshot": "Ren Carver" in captured["prompt"],
    }
print(json.dumps(out))
"""
    env = {**dict(**{k: v for k, v in __import__("os").environ.items()}), "PYTHONPATH": str(ROOT)}
    # Clear bytecode so swapped sources load cleanly.
    for pyc in (ROOT / "engine").rglob("*.pyc"):
        try:
            pyc.unlink()
        except OSError:
            pass
    proc = subprocess.run(
        [sys.executable, "-c", code],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        env=env,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"measure failed:\n{proc.stderr or proc.stdout}")
    line = [ln for ln in proc.stdout.strip().splitlines() if ln.startswith("{")][-1]
    return json.loads(line)


def _pct(before: int, after: int) -> str:
    if before <= 0:
        return "n/a"
    drop = 100.0 * (before - after) / before
    return f"{drop:+.1f}%"


def main() -> None:
    backup = Path(tempfile.mkdtemp(prefix="prompt_hygiene_"))
    try:
        for f in FILES:
            shutil.copy2(f, backup / f.name)

        print("Measuring AFTER (working tree)…")
        after = _measure()

        print("Checking out HEAD versions for BEFORE…")
        rels = [str(f.relative_to(ROOT)).replace("\\", "/") for f in FILES]
        subprocess.run(["git", "checkout", "HEAD", "--", *rels], cwd=str(ROOT), check=True)

        print("Measuring BEFORE (HEAD)…")
        before = _measure()

        print("Restoring working tree…")
        for f in FILES:
            shutil.copy2(backup / f.name, f)

        print()
        print("=== Prompt size comparison (same Ashfall-ish fixture) ===")
        print(f"{'metric':<28} {'before':>8} {'after':>8} {'delta':>10} {'change':>8}")
        rows = []
        for mode in ("social", "combat"):
            b, a = before[mode], after[mode]
            for key in ("intent_user", "narrator_user", "analyst_user", "decision_system", "narrator_system"):
                label = f"{mode}.{key}"
                bv, av = int(b[key]), int(a[key])
                rows.append((label, bv, av))
                print(f"{label:<28} {bv:8d} {av:8d} {av-bv:10d} {_pct(bv, av):>8}")
            for flag in ("intent_has_message_format", "intent_has_dialogue_key", "analyst_has_ren_fewshot"):
                print(f"{mode}.{flag}: before={b[flag]} after={a[flag]}")

        print()
        print("Targets from plan: >=15% cut intent/analyst user; >=10% narrator user.")
        for mode in ("social", "combat"):
            for key, need in (("intent_user", 15), ("analyst_user", 15), ("narrator_user", 10)):
                bv = before[mode][key]
                av = after[mode][key]
                drop = 100.0 * (bv - av) / bv if bv else 0
                ok = "PASS" if drop >= need else "MISS"
                print(f"  {mode}.{key}: {drop:.1f}% (need >={need}%) [{ok}]")

        out_path = ROOT / "logs" / "PROMPT_HYGIENE_COMPARE.json"
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(
            json.dumps({"before": before, "after": after}, indent=2),
            encoding="utf-8",
        )
        print(f"\nWrote {out_path}")
    finally:
        # Always restore if we interrupted mid-checkout.
        for f in FILES:
            src = backup / f.name
            if src.exists():
                shutil.copy2(src, f)
        shutil.rmtree(backup, ignore_errors=True)


if __name__ == "__main__":
    main()
