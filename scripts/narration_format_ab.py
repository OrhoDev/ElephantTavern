#!/usr/bin/env python3
"""
A/B narrator wire formats: tagged vs screenplay (optional marker JSON).

Loads fixtures from tests/fixtures/narration_ab/fixtures.json, calls the narrator
route per arm, scores with format_metrics, writes logs/narration_ab/.

Usage:
  python scripts/narration_format_ab.py
  python scripts/narration_format_ab.py --variants tagged,screenplay
  python scripts/narration_format_ab.py --fixture apartment_ramen --variants tagged
  python scripts/narration_format_ab.py --dry-run
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parents[1]
FIXTURES_PATH = ROOT / "tests" / "fixtures" / "narration_ab" / "fixtures.json"
REPORT_DIR = ROOT / "logs" / "narration_ab"

VALID_ARMS = frozenset({"tagged", "screenplay", "structured_json"})


@dataclass
class VariantResult:
    variant: str
    ok: bool
    raw: str = ""
    error: str = ""
    elapsed_s: float = 0.0
    provider: str = ""
    model: str = ""
    adopt_ok: bool = False
    format_ok: bool = False
    dialogue_count: int = 0
    panel_count: int = 0
    leaked_roster_tags: bool = False
    unparsed_screenplay_lines: int = 0
    dialogue_bleed_panels: int = 0
    truncated_screenplay: bool = False
    dialogue_lines: List[str] = field(default_factory=list)
    scorecard: Dict[str, Any] = field(default_factory=dict)


@dataclass
class FixtureResult:
    fixture_id: str
    label: str
    variants: Dict[str, VariantResult]


def _load_fixtures(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _fixture_roster(meta: dict, row: dict) -> List[dict]:
    if row.get("roster_override"):
        return list(row["roster_override"])
    return list(meta.get("roster") or [])


def _build_user_prompt(row: dict, meta: dict) -> str:
    from engine.turn_history import format_role_tagged_history

    user_input = str(row.get("user_input") or "").strip()
    player = str(meta.get("user_character") or "Jack Doyle").strip()
    scene = str(row.get("scene") or meta.get("scene") or "").strip()
    turn_frame = str(row.get("turn_frame") or "").strip()
    history = row.get("history") or []

    blocks: List[str] = []
    if scene:
        blocks.append(f"<scene>{scene}</scene>")
    hist_text = format_role_tagged_history(history, player_label=player)
    blocks.append(f"<history>\n{hist_text}\n</history>")
    if turn_frame:
        blocks.append(f"<turn_frame>{turn_frame}</turn_frame>")
    blocks.append(f"<user_action>{user_input}</user_action>")
    blocks.append(
        "<directive>Respond as narrator for this beat only. "
        "Follow the output_contract in the system message.</directive>"
    )
    return "\n\n".join(blocks)


def _system_for_variant(variant: str, meta: dict, roster: List[dict]) -> str:
    from engine.context import compile_system_prompt
    from engine.narration_panels.tagged_prose import (
        compose_tagged_prose_output_contract,
        replace_output_contract,
    )
    from engine.narration_panels.wire_contracts import compose_screenplay_output_contract

    user_char = str(meta.get("user_character") or "")
    ctx: dict = {
        "characters": roster,
        "user_character": user_char,
        "_dpr_mode": "social",
        "turn_count": 3,
    }
    system = compile_system_prompt(str(meta.get("tier") or "tier3"), user_char, ctx, {})

    if variant == "tagged":
        contract = compose_tagged_prose_output_contract(
            roster,
            allow_scene_update=False,
            light=True,
            player_name=user_char,
        )
        return replace_output_contract(system, contract)
    if variant == "screenplay":
        contract = compose_screenplay_output_contract(roster, player_name=user_char)
        return replace_output_contract(system, contract)
    if variant == "structured_json":
        from engine.context.prompts.system import _output_contract_narration
        from engine.message_format import load_prose_markers

        markers = load_prose_markers()
        contract = _output_contract_narration(
            markers,
            structured=True,
            allow_scene_update=False,
            light=True,
        )
        return replace_output_contract(system, contract)
    raise ValueError(f"unknown variant: {variant}")


def _expect_dialogue(row: dict, roster: List[dict]) -> bool:
    if row.get("expect_dialogue") is False:
        return False
    return any(isinstance(r, dict) and not r.get("is_player") for r in roster)


async def _call_narrator(
    variant: str,
    user_prompt: str,
    system: str,
    roster: List[dict],
    row: dict,
    *,
    temperature: float,
    max_tokens: int,
) -> VariantResult:
    from engine.llm_router import ask as llm_ask, get_last_llm_route
    from engine.llm_router.structured_output import narrator_structured_kwargs
    from engine.narration_panels.format_metrics import compute_format_scorecard

    kw: dict = {"temperature": temperature, "max_tokens": max_tokens}
    if variant == "structured_json":
        kw.update(narrator_structured_kwargs(roster, context={"characters": roster}))

    t0 = time.monotonic()
    result = VariantResult(variant=variant, ok=False)
    try:
        raw, _p, _c, status = await llm_ask(
            "narrator",
            user_prompt,
            system=system,
            **kw,
        )
        result.raw = str(raw or "")
        result.ok = status == "ok" and not result.raw.startswith("[All providers failed")
        if not result.ok and not result.error:
            result.error = status or "provider_error"
    except Exception as exc:
        result.error = str(exc)
    result.elapsed_s = time.monotonic() - t0

    route = get_last_llm_route() or {}
    result.provider = str(route.get("provider") or "")
    result.model = str(route.get("model") or "")

    card = compute_format_scorecard(
        variant,
        result.raw,
        roster,
        expect_dialogue=_expect_dialogue(row, roster),
    )
    result.scorecard = card
    result.adopt_ok = bool(card.get("adopt_ok"))
    result.format_ok = bool(card.get("format_ok"))
    result.dialogue_count = int(card.get("dialogue_count") or 0)
    result.panel_count = int(card.get("panel_count") or 0)
    result.leaked_roster_tags = bool(card.get("leaked_roster_tags"))
    result.unparsed_screenplay_lines = int(card.get("unparsed_screenplay_lines") or 0)
    result.dialogue_bleed_panels = int(card.get("dialogue_bleed_panels") or 0)
    result.truncated_screenplay = bool(card.get("truncated_screenplay"))
    from engine.narration_panels.format_metrics import panels_for_arm

    panels, _diag = panels_for_arm(variant, result.raw, roster)
    result.dialogue_lines = [
        str(p.get("text") or "") for p in panels if str(p.get("type") or "") == "dialogue"
    ]
    return result


async def run_ab(
    *,
    fixture_ids: Optional[List[str]] = None,
    variants: List[str],
    temperature: float,
    max_tokens: int,
    dry_run: bool,
) -> List[FixtureResult]:
    meta = _load_fixtures(FIXTURES_PATH)
    rows = meta.get("fixtures") or []
    if fixture_ids:
        wanted = set(fixture_ids)
        rows = [r for r in rows if r.get("id") in wanted]
    if not rows:
        raise SystemExit("No fixtures matched.")

    for v in variants:
        if v not in VALID_ARMS:
            raise SystemExit(f"Unknown variant {v!r}; use: {', '.join(sorted(VALID_ARMS))}")

    out: List[FixtureResult] = []
    for row in rows:
        fid = str(row.get("id") or "")
        label = str(row.get("label") or fid)
        roster = _fixture_roster(meta, row)
        user_prompt = _build_user_prompt(row, meta)
        variant_results: Dict[str, VariantResult] = {}

        for variant in variants:
            if dry_run:
                variant_results[variant] = VariantResult(
                    variant=variant,
                    ok=True,
                    raw="(dry-run)",
                    adopt_ok=True,
                    format_ok=True,
                )
            else:
                system = _system_for_variant(variant, meta, roster)
                variant_results[variant] = await _call_narrator(
                    variant,
                    user_prompt,
                    system,
                    roster,
                    row,
                    temperature=temperature,
                    max_tokens=max_tokens,
                )

        out.append(FixtureResult(fixture_id=fid, label=label, variants=variant_results))
    return out


def _aggregate(results: List[FixtureResult], variants: List[str]) -> Dict[str, Dict[str, Any]]:
    agg: Dict[str, Dict[str, Any]] = {}
    for arm in variants:
        agg[arm] = {
            "runs": 0,
            "provider_ok": 0,
            "adopt_ok": 0,
            "format_ok": 0,
            "bleed_total": 0,
            "leak_total": 0,
            "truncated_total": 0,
        }
    for row in results:
        for arm in variants:
            vr = row.variants.get(arm)
            if not vr:
                continue
            a = agg[arm]
            a["runs"] += 1
            if vr.ok:
                a["provider_ok"] += 1
            if vr.adopt_ok:
                a["adopt_ok"] += 1
            if vr.format_ok:
                a["format_ok"] += 1
            a["bleed_total"] += vr.dialogue_bleed_panels
            if vr.leaked_roster_tags:
                a["leak_total"] += 1
            if vr.truncated_screenplay:
                a["truncated_total"] += 1
    return agg


def _markdown_report(results: List[FixtureResult], meta: dict, variants: List[str]) -> str:
    ts = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    agg = _aggregate(results, variants)
    lines = [
        f"# Narration wire-format A/B — {ts}",
        "",
        f"Fixtures: `{FIXTURES_PATH.relative_to(ROOT)}`",
        f"Arms: `{', '.join(variants)}`",
        "",
        "See `docs/architecture/NARRATION_FORMAT_SCORECARD.md` for metric definitions.",
        "",
        "## Aggregate",
        "",
        "| Arm | Runs | provider ok | adopt_ok | format_ok | leak | bleed panels | truncated |",
        "|-----|------|-------------|----------|-----------|------|--------------|-----------|",
    ]
    for arm in variants:
        a = agg[arm]
        runs = a["runs"] or 1
        lines.append(
            f"| {arm} | {runs} | {a['provider_ok']}/{runs} | {a['adopt_ok']}/{runs} | "
            f"{a['format_ok']}/{runs} | {a['leak_total']} | {a['bleed_total']} | {a['truncated_total']} |"
        )
    lines.append("")
    header = "| Fixture | " + " | ".join(f"{v} format_ok" for v in variants) + " |"
    sep = "|---------|" + "|".join("---" for _ in variants) + "|"
    lines.extend(["## Per fixture", "", header, sep])
    for row in results:
        cells = []
        for v in variants:
            vr = row.variants.get(v)
            cells.append("ok" if vr and vr.format_ok else "fail")
        lines.append(f"| {row.fixture_id} | " + " | ".join(cells) + " |")
    lines.append("")

    for row in results:
        lines.append(f"## {row.label} (`{row.fixture_id}`)")
        lines.append("")
        for arm in variants:
            vr = row.variants.get(arm)
            if not vr:
                continue
            lines.append(f"### {arm}")
            lines.append("")
            lines.append(
                f"- provider_ok={vr.ok} adopt_ok={vr.adopt_ok} format_ok={vr.format_ok} "
                f"elapsed={vr.elapsed_s:.1f}s route={vr.provider}/{vr.model}"
            )
            if vr.error:
                lines.append(f"- error: {vr.error}")
            lines.append(
                f"- dialogue={vr.dialogue_count} panels={vr.panel_count} "
                f"leak={vr.leaked_roster_tags} unparsed_screenplay={vr.unparsed_screenplay_lines} "
                f"bleed={vr.dialogue_bleed_panels} truncated={vr.truncated_screenplay}"
            )
            lines.append("")
            lines.append("**Dialogue panels**")
            if vr.dialogue_lines:
                for i, dl in enumerate(vr.dialogue_lines, 1):
                    lines.append(f"{i}. {dl[:400]}{'…' if len(dl) > 400 else ''}")
            else:
                lines.append("(none)")
            lines.append("")
            lines.append("<details><summary>Raw model output</summary>")
            lines.append("")
            lines.append("```")
            lines.append(vr.raw[:12000] if vr.raw else "")
            lines.append("```")
            lines.append("")
            lines.append("</details>")
            lines.append("")
    return "\n".join(lines)


def _bootstrap_runtime() -> None:
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    try:
        from engine.paths import ensure_data_layout
        from engine.keys import load_keys

        ensure_data_layout()
        load_keys()
    except Exception as exc:
        print(f"[narration_format_ab] key bootstrap warning: {exc}", file=sys.stderr)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="A/B tagged vs screenplay narrator wire format")
    parser.add_argument("--fixture", action="append", dest="fixtures", help="Fixture id (repeatable)")
    parser.add_argument(
        "--variants",
        default="tagged,screenplay",
        help="Comma-separated: tagged, screenplay, structured_json",
    )
    parser.add_argument("--temperature", type=float, default=0.75)
    parser.add_argument("--max-tokens", type=int, default=900)
    parser.add_argument("--dry-run", action="store_true", help="Build report skeleton without LLM calls")
    parser.add_argument("--out", type=Path, default=None, help="Report markdown path")
    args = parser.parse_args(argv)

    _bootstrap_runtime()

    variants = [v.strip() for v in args.variants.split(",") if v.strip()]
    results = asyncio.run(
        run_ab(
            fixture_ids=args.fixtures,
            variants=variants,
            temperature=args.temperature,
            max_tokens=args.max_tokens,
            dry_run=args.dry_run,
        )
    )
    meta = _load_fixtures(FIXTURES_PATH)
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_path = args.out or (REPORT_DIR / f"report_{stamp}.md")
    out_path.write_text(_markdown_report(results, meta, variants), encoding="utf-8")

    json_path = out_path.with_suffix(".json")
    json_path.write_text(
        json.dumps(
            {
                "generated_at": stamp,
                "variants": variants,
                "aggregate": _aggregate(results, variants),
                "results": [
                    {
                        "fixture_id": r.fixture_id,
                        "label": r.label,
                        "variants": {k: asdict(v) for k, v in r.variants.items()},
                    }
                    for r in results
                ],
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    print(f"Wrote {out_path}")
    print(f"Wrote {json_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
