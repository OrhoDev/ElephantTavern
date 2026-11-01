# Tagged prose narrator

Parser: [`engine/narration_panels/tagged_prose.py`](../../engine/narration_panels/tagged_prose.py). Format repair: [`engine/narration_panels/tagged_prose_repair.py`](../../engine/narration_panels/tagged_prose_repair.py). Eval harness: [`scripts/narration_format_ab.py`](../../scripts/narration_format_ab.py). Metrics: [`NARRATION_FORMAT_SCORECARD.md`](NARRATION_FORMAT_SCORECARD.md).

**Live play (2026-10):** the narrator emits **tagged prose only**. Roster element tags wrap NPC spoken lines; Python repairs screenplay `Name: "…"` and unclosed tags before `tagged_prose_to_segments` → splice → panels. Marker JSON (`[[Dn:]]` + `dialogue[]`) remains for **intent, analyst, import, and tests** — not the live narrator LLM contract.

## Pipeline

1. `structured_narration_enabled` / `narration_uses_json_schema` are false for play.
2. Streaming uses `llm_ask_stream` + `chunk` events (not `stream_structured_narration`).
3. Adoption: `repair_tagged_narrator_raw` → `tagged_prose_to_segments` → `enforce_player_speech` → splice → `tc.narration_segments`.
4. Quality gate may retry once for `tagged_format_unparsed` (leaked tags or missing dialogue when the player clearly asked a question). No per-NPC line caps or phrase blacklists.
5. Optional `<npc_reply_hint>` in `<turn_frame>` for social scenes (`dialogue_shape.py`) — suggestion only.

## History replay

[`engine/turn_history.py`](../turn_history.py) replays narrator turns without marker-JSON alignment (`align_structured=False`). Prior screenplay stored in history is neutralized for prompt safety; the live contract is taught via system `<output_contract>` and tagged few-shot.

## Downstream invariants (unchanged)

- Panels and `narration_segments` are projections; tags are not simulation truth.
- [`player_speech.py`](../narration_panels/player_speech.py) drops player-tagged dialogue after parse.
- Intent / analyst: keep JSON schemas.
