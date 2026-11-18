# Tagged prose narrator

Parser: [`engine/narration_panels/tagged_prose.py`](../../engine/narration_panels/tagged_prose.py). Format repair: [`engine/narration_panels/tagged_prose_repair.py`](../../engine/narration_panels/tagged_prose_repair.py). Eval harness: [`scripts/narration_format_ab.py`](../../scripts/narration_format_ab.py). Metrics: [`NARRATION_FORMAT_SCORECARD.md`](NARRATION_FORMAT_SCORECARD.md).

**Live play:** the narrator writes speech as `<Kim Pine>Yeah. He's got an ex.</>`. The open tag is the roster display name. The close is bare `</>` (legacy `</Kim Pine>` still parses). Staging sits outside the tags. If a reply still arrives as screenplay, named closes, HTML-escaped closes, or leftover `[[Kim Pine]]` lines, repair/adopt rewrites it and the stored beat is `<Name>words</>`. Marker JSON (`[[Dn:]]` + `dialogue[]`) remains for **intent, analyst, import, and tests**.

## Pipeline

1. Play stamps `_narration_output_mode` as `tagged_prose` and does not send a narration JSON schema. Session prefs cannot switch it back.
2. Streaming uses `llm_ask_stream` + `chunk` events (not `stream_structured_narration`).
3. Adoption: optional bracket→tag rewrite → `repair_tagged_narrator_raw` → `tagged_prose_to_segments` → `enforce_player_speech` → splice → `tc.narration_segments`. Canonical history text is `format_segments_as_tagged_text` (`</>` closes).
4. Quality gate may retry once for `tagged_format_unparsed` (leaked tags or missing dialogue when the player clearly asked a question). No per-NPC line caps or phrase blacklists.
5. Optional `<npc_reply_hint>` in `<turn_frame>` for social scenes (`dialogue_shape.py`) — suggestion only.

## History replay

[`engine/turn_history.py`](../turn_history.py) replays narrator turns without marker-JSON alignment (`align_structured=False`). Leftover `[[Name]]` rows are rewritten to `<Name>words</>` before prompt injection; angle brackets are then neutralized for prompt safety. The live contract is taught via system `<output_contract>` and tagged few-shot.

## Downstream invariants (unchanged)

- Panels and `narration_segments` are projections; tags are not simulation truth.
- [`player_speech.py`](../narration_panels/player_speech.py) drops player-tagged dialogue after parse.
- Intent / analyst: keep JSON schemas.
