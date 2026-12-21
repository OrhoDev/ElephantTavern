"""Live LLM host routing helpers (keys / Ollama)."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from engine.context import create_context
from engine.director.promises import session_commitments_list
from engine.keys import get_key, load_keys
from engine.ledger_view import project_play_ledger
from engine.memory_store import get_db_connection
from engine.paths import data_root
from engine.state_manager import StateManager


def host_has_narrator() -> bool:
    load_keys()
    if any(
        get_key(k)
        for k in (
            "ANTHROPIC_API_KEY",
            "OPENAI_API_KEY",
            "GEMINI_API_KEY",
            "GROQ_API_KEY",
            "OPENROUTER_API_KEY",
            "MISTRAL_API_KEY",
            "CEREBRAS_API_KEY",
            "SAMBANOVA_API_KEY",
            "DEEPSEEK_API_KEY",
            "QWEN_API_KEY",
        )
    ):
        return True
    try:
        import urllib.request

        from engine.keys import get_ollama_base_url

        urllib.request.urlopen(get_ollama_base_url() + "/api/tags", timeout=0.7)
        return True
    except Exception:
        pass
    return False


def import_host_routing() -> str:
    """Copy model_config from the on-disk engine.db into this test's memory DB."""
    load_keys()
    disk = Path(data_root()) / "saves" / "engine.db"
    if not disk.is_file():
        return "default routing (no host engine.db)"
    src = sqlite3.connect(f"file:{disk.as_posix()}?mode=ro", uri=True)
    src.row_factory = sqlite3.Row
    try:
        rows = src.execute(
            "SELECT task, config_json, updated_at FROM model_config"
        ).fetchall()
    except sqlite3.Error:
        src.close()
        return "default routing (host has no model_config)"
    src.close()
    if not rows:
        return "default routing (empty host model_config)"
    from engine.model_config import _ensure_model_config_table

    _ensure_model_config_table()
    conn = get_db_connection()
    try:
        for row in rows:
            conn.execute(
                """
                INSERT OR REPLACE INTO model_config (task, config_json, updated_at)
                VALUES (?, ?, ?)
                """,
                (row["task"], row["config_json"], row["updated_at"] or 0),
            )
        conn.commit()
    finally:
        conn.close()
    return f"host routing ({len(rows)} tasks from {disk})"


def live_analyst_ask_fns():
    """Analyst + classifier ask fns on the same router path as Play."""
    from engine.llm_router import make_analyst_ask_fns, make_classifier_ask_fns
    from engine.model_config import get_routing_config

    import_host_routing()
    routing = get_routing_config()
    return make_analyst_ask_fns(routing), make_classifier_ask_fns(routing)


def talk_ctx():
    sm = StateManager(world_name="standalone")
    ctx = create_context(
        state_manager=sm,
        characters=[
            {
                "name": "Jordan Reed",
                "character_id": "jordan",
                "is_player": True,
                "type": "persona",
                "state": {"stats": {"hp": 100, "max_hp": 100}},
            },
            {
                "name": "Ren Carver",
                "character_id": "ren_carver",
                "location": "Apartment",
                "state": {"stats": {"hp": 50, "max_hp": 50}},
            },
        ],
        user_character="jordan",
        scene="Apartment",
        mode="api",
        rp_style="slice",
    )
    systems = dict(ctx.get("systems") or {})
    systems.update({
        "social_stage": True,
        "analyst": True,
        "analyst_strict": False,
        "encounters": False,
        "techniques": False,
        "inventory": False,
        "npc_intent": False,
        "rules_validation": False,
        "memory": False,
        "scene_plan": False,
        "story_choices": False,
    })
    ctx["systems"] = systems
    ctx["_dpr_mode"] = "social"
    ctx["memory_embeddings_enabled"] = False
    return ctx


def report(label: str, line: str, result: dict, ctx: dict) -> None:
    take = (result.get("diagnostics") or {}).get("social_take") or {}
    skip = (result.get("diagnostics") or {}).get("analyst_skip") or {}
    stage = ctx.get("_social_stage") or {}
    narration = str(result.get("narration_text") or result.get("narration") or "")
    print("\n" + "=" * 72)
    print(f"BEAT: {label}")
    print(f"YOU:  {line}")
    print("- legal:", ", ".join(stage.get("legal") or []))
    print("- facts:", " | ".join(stage.get("facts") or []) or "(none)")
    print("- take raw/kept/applied:", take.get("raw"), "/", take.get("kept"), "/", take.get("applied"))
    print("- analyst:", skip)
    print("- commitments:", session_commitments_list(ctx))
    print("- what's true:", project_play_ledger(ctx).get("commitments"))
    analyst = (result.get("diagnostics") or {}).get("analyst_pipeline") or {}
    vetoed = [
        e
        for e in (analyst.get("extractions") or [])
        if isinstance(e, dict) and e.get("flag") == "social_stage_veto"
    ]
    if vetoed:
        print("- analyst social vetoes:", vetoed)
    elif analyst:
        print("- analyst status:", analyst.get("status") or analyst.get("error") or analyst.get("reason"))
    print("- narration (stripped of social_take):")
    print(narration[:800] or "(empty)")
    print("=" * 72)


_host_has_narrator = host_has_narrator
_import_host_routing = import_host_routing
_talk_ctx = talk_ctx
_report = report
