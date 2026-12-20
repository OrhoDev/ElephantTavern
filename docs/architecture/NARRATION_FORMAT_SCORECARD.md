# Narrator wire-format scorecard

Compare **tagged** vs **screenplay** (and optional marker JSON) on the same fixtures and live turns. UI and simulation truth stay **`narration_segments` / panels**; wire format is only how the model writes the beat.

## Arms

| Arm | Prompt contract | Adopter |
|-----|-----------------|--------|
| `tagged` | `<Roster Name>line</>` (bare close; named close still parses). Leftover `[[Name]]` lines rewrite to tags | `tagged_prose_repair` → `tagged_prose_to_segments`; stored beat is tagged prose with `</>` |
| `screenplay` | `Name: "line"` (same-line quotes) | `legacy_prose.narration_to_panels` |
| `structured_json` | marker JSON (harness / legacy only) | `try_parse_narration_json` |

Implementation: [`engine/narration_panels/format_metrics.py`](../../engine/narration_panels/format_metrics.py).

## Metrics (per turn / per fixture variant)

| Field | Meaning |
|-------|---------|
| `adopt_ok` | Parser produced panels with narration and/or dialogue |
| `format_ok` | `adopt_ok` and no leak, bleed, unparsed screenplay lines, or truncated open quote |
| `dialogue_count` | Dialogue panels |
| `leaked_roster_tags` | Tagged arm: roster open tags left in narration |
| `unparsed_screenplay_lines` | Screenplay arm: `Name: "` lines in raw not reflected as dialogue panels |
| `dialogue_bleed_panels` | Dialogue panel looks like staging (length, newlines, heuristics) |
| `truncated_screenplay` | Open `Name: "` without close on the line |
| `dialogue_speakers` | Speaker strings on dialogue panels |

**Primary comparison:** `format_ok` rate per arm, **stratified by provider/model** (from router diagnostics).

Secondary: extra narrator LLM retries (live), tokens, `dialogue_panels_agree` in shadow (tagged vs screenplay on same raw).

## Offline A/B

These commands use the local lab harness, which is not in the public checkout:

```bash
python scripts/narration_format_ab.py --variants tagged,screenplay
python scripts/narration_format_ab.py --fixture apartment_ramen --variants tagged
python scripts/narration_format_ab_offline.py   # no LLM; see offline_samples.json
```

Reports: `logs/narration_ab/report_*.md` and `.json`.  
**Recorded runs + industry comparison:** [`NARRATION_FORMAT_AB_RESULTS.md`](NARRATION_FORMAT_AB_RESULTS.md).

Fixtures: [`tests/fixtures/narration_ab/fixtures.json`](../../tests/fixtures/narration_ab/fixtures.json).

## Live shadow (dev)

After each narrator turn, `diagnostics.narration_format_shadow` runs both adopters on the **same raw** response without changing committed segments. Use regenerate-heavy sessions to build a provider matrix.

## Choosing a default contract

1. Run A/B across fixtures + your fallback chain (not only Gemini).
2. Prefer the arm with higher `format_ok` on **fallback** routes.
3. Keep the other arm in shadow until disagreement rate is negligible.

See also [`TAGGED_PROSE_FOLLOWUP.md`](TAGGED_PROSE_FOLLOWUP.md).
