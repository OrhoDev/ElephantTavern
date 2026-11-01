"""Scorecard metrics for narrator wire-format A/B and live shadow compares."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

from engine.narration_panels.normalize_document import _LEGACY_LINE_DIALOGUE_RE
from engine.narration_panels.tagged_prose_repair import (
    dialogue_text_looks_like_bleed,
    narration_text_has_leaked_roster_tag,
    segments_have_leaked_roster_tags,
)

_SCREENPLAY_LINE_IN_RAW_RE = re.compile(
    r"^\s*([A-Za-z][A-Za-zÀ-ÿ][A-Za-zÀ-ÿ\s\'-]{0,39}):\s*[\"“«\']",
    re.MULTILINE,
)
_OPEN_DIALOGUE_QUOTE_RE = re.compile(
    r'^\s*([A-Za-z][A-Za-zÀ-ÿ][A-Za-zÀ-ÿ\s\'-]{0,39}):\s*["“«\']([^\n"]*)$',
    re.MULTILINE,
)

def _roster_npc_names(roster: Sequence[dict]) -> List[str]:
    out: List[str] = []
    for row in roster or []:
        if not isinstance(row, dict) or row.get("is_player"):
            continue
        nm = str(row.get("name") or "").strip()
        if nm:
            out.append(nm)
    return out


def panels_for_arm(arm: str, raw: str, roster: List[dict]) -> Tuple[List[dict], dict]:
    text = str(raw or "").strip()
    diag: dict = {"arm": arm}
    if not text:
        return [], {**diag, "error": "empty"}

    if arm == "tagged":
        from engine.narration_panels.tagged_prose import tagged_prose_to_segments
        from engine.narration_panels.tagged_prose_repair import repair_tagged_narrator_raw

        repaired, repair_diag = repair_tagged_narrator_raw(text, roster)
        diag["repair"] = repair_diag
        segments, parse_diag = tagged_prose_to_segments(repaired, active_roster=roster)
        diag["parse"] = parse_diag
        if not segments:
            return [], diag
        from engine.narration_panels import narration_to_panels

        panels = narration_to_panels("", segments=segments, characters=roster)
        return panels, diag

    if arm == "screenplay":
        from engine.narration_panels.legacy_prose import narration_to_panels as prose_panels

        panels = prose_panels(text, characters=roster)
        diag["parse"] = {"mode": "legacy_prose"}
        return panels, diag

    if arm == "structured_json":
        from engine.narration_panels import narration_to_panels, try_parse_narration_json

        doc = try_parse_narration_json(text, characters=roster)
        if doc is None:
            return [], {**diag, "error": "json_parse_failed"}
        panels = narration_to_panels("", narration_document=doc, characters=roster)
        diag["parse"] = {"dialogue_count": len(doc.get("dialogue") or [])}
        return panels, diag

    return [], {**diag, "error": f"unknown_arm:{arm}"}


def _dialogue_bleed(panel: dict) -> bool:
    if str(panel.get("type") or "") != "dialogue":
        return False
    return dialogue_text_looks_like_bleed(str(panel.get("text") or ""))


def _truncated_screenplay(raw: str) -> bool:
    for m in _OPEN_DIALOGUE_QUOTE_RE.finditer(str(raw or "")):
        line = m.group(0)
        if line.count('"') + line.count("\u201c") < 2:
            return True
    return False


def compute_format_scorecard(
    arm: str,
    raw: str,
    roster: List[dict],
    *,
    expect_dialogue: bool = False,
) -> Dict[str, Any]:
    """Adopt panels for ``arm`` and return comparable metrics (no LLM retry)."""
    panels, diag = panels_for_arm(arm, raw, roster)
    dialogue = [p for p in panels if str(p.get("type") or "") == "dialogue"]
    narration = [p for p in panels if str(p.get("type") or "") == "narration"]

    leaked_tags = False
    if arm == "tagged":
        from engine.narration_panels.tagged_prose import tagged_prose_to_segments
        from engine.narration_panels.tagged_prose_repair import repair_tagged_narrator_raw

        repaired, _ = repair_tagged_narrator_raw(str(raw or ""), roster)
        segs, _ = tagged_prose_to_segments(repaired, active_roster=roster)
        leaked_tags = segments_have_leaked_roster_tags(segs, roster)
        for seg in segs:
            if str(seg.get("type") or "") == "narration":
                if narration_text_has_leaked_roster_tag(str(seg.get("text") or ""), roster):
                    leaked_tags = True

    screenplay_lines_in_raw = len(_SCREENPLAY_LINE_IN_RAW_RE.findall(str(raw or "")))
    unparsed_screenplay = max(0, screenplay_lines_in_raw - len(dialogue)) if arm == "screenplay" else 0

    bleed_panels = sum(1 for p in dialogue if _dialogue_bleed(p))
    truncated = _truncated_screenplay(raw)
    adopt_ok = bool(panels) and bool(narration or dialogue)
    if expect_dialogue and _roster_npc_names(roster):
        adopt_ok = adopt_ok and bool(dialogue)
    format_ok = adopt_ok and not leaked_tags and bleed_panels == 0
    format_ok = format_ok and unparsed_screenplay == 0 and not truncated

    return {
        "arm": arm,
        "adopt_ok": adopt_ok,
        "format_ok": format_ok,
        "panel_count": len(panels),
        "dialogue_count": len(dialogue),
        "narration_panel_count": len(narration),
        "leaked_roster_tags": leaked_tags,
        "screenplay_lines_in_raw": screenplay_lines_in_raw,
        "unparsed_screenplay_lines": unparsed_screenplay,
        "dialogue_bleed_panels": bleed_panels,
        "truncated_screenplay": truncated,
        "dialogue_speakers": [str(p.get("speaker") or "") for p in dialogue],
        "dialogue_char_total": sum(len(str(p.get("text") or "")) for p in dialogue),
        "parse_detail": diag,
    }


def shadow_format_compare(
    raw: str,
    roster: List[dict],
    *,
    live_arm: str = "tagged",
    expect_dialogue: bool = False,
) -> Dict[str, Any]:
    """Run tagged + screenplay scorecards on the same raw model text (diagnostics only)."""
    tagged = compute_format_scorecard("tagged", raw, roster, expect_dialogue=expect_dialogue)
    screenplay = compute_format_scorecard("screenplay", raw, roster, expect_dialogue=expect_dialogue)
    agree = (
        tagged.get("dialogue_count") == screenplay.get("dialogue_count")
        and tagged.get("dialogue_speakers") == screenplay.get("dialogue_speakers")
    )
    return {
        "live_arm": live_arm,
        "tagged": tagged,
        "screenplay": screenplay,
        "dialogue_panels_agree": agree,
    }
