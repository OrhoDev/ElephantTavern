# Tagged prose narrator

Parser: [`engine/narration_panels/tagged_prose.py`](../../engine/narration_panels/tagged_prose.py). Format repair: [`engine/narration_panels/tagged_prose_repair.py`](../../engine/narration_panels/tagged_prose_repair.py). Eval harness: local lab script `scripts/narration_format_ab.py` (not in the public checkout). Metrics: [`NARRATION_FORMAT_SCORECARD.md`](NARRATION_FORMAT_SCORECARD.md).

**Live play:** the narrator is taught `<Roster Name>Yeah. The gate's shut.</Roster Name>`. The open tag is the roster display name, and the close repeats it. A bare `</>` still parses. Staging sits outside the tags. If a reply still arrives as screenplay, HTML-escaped closes, or leftover `[[Name]]` lines, repair/adopt rewrites it and the stored beat is `<Name>words</>`. Marker JSON (`[[Dn:]]` + `dialogue[]`) remains for **intent, analyst, import, and tests**.

## Pipeline

1. Play stamps `_narration_output_mode` as `tagged_prose` and does not send a narration JSON schema. Session prefs cannot switch it back.
2. Streaming uses `llm_ask_stream` + `chunk` events (not `stream_structured_narration`).
3. Adoption: optional bracket→tag rewrite → `repair_tagged_narrator_raw` → `tagged_prose_to_segments` → `enforce_player_speech` → splice → `tc.narration_segments`. Canonical history text is `format_segments_as_tagged_text` (`</>` closes).
4. Line breaks inside one speech are joined into that speaker's row. If the tags still cannot be shown as speaker rows, the words are kept as ordinary narration and the turn is not dropped. No per-NPC line caps or phrase blacklists.
5. Optional `<npc_reply_hint>` in `<turn_frame>` for social scenes (`dialogue_shape.py`) — suggestion only.

## History replay

[`engine/turn_history.py`](../../engine/turn_history.py) replays narrator turns without marker-JSON alignment (`align_structured=False`). Leftover `[[Name]]` rows become speech tags. Those tags are shown to the model with a named close (`</Name>`). Every other bracket is escaped, including brackets inside a speech tag. Quoted player rows are replayed as `<player_dialogue>` (and the other player-action tags), matching the current turn. The live contract is the system `<output_contract>`, including on compact and light compiles, and its sample uses a live roster display name when the cast is known.

## Downstream invariants (unchanged)

- Panels and `narration_segments` are projections; tags are not simulation truth.
- [`player_speech.py`](../narration_panels/player_speech.py) drops player-tagged dialogue after parse.
- Intent / analyst: keep JSON schemas.
