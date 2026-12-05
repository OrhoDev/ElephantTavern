# Narration wire-format A/B — results & industry notes

**Last updated:** 2026-10-23  
**Harness:** [`scripts/narration_format_ab.py`](../../scripts/narration_format_ab.py) (live LLM), [`scripts/narration_format_ab_offline.py`](../../scripts/narration_format_ab_offline.py) (no LLM).  
**Metric definitions:** [`NARRATION_FORMAT_SCORECARD.md`](NARRATION_FORMAT_SCORECARD.md).

---

## Live run (2026-10-23, limited)

**Command:** `python scripts/narration_format_ab.py --fixture apartment_ramen --variants tagged,screenplay`

**Environment:** OpenRouter 429 (Gemma free tier), Gemini daily quota exhausted; narrator chain fell through with errors logged. **Do not treat provider_ok as meaningful for this run** — scorecards were still computed on whatever raw text returned.

| Arm | Raw quality (manual) | adopt_ok | format_ok | Notes |
|-----|----------------------|----------|-----------|--------|
| **tagged** | Two `<Ren Carver>…</Ren Carver>` blocks, staging outside tags | yes | yes | Matches contract; 2 dialogue panels. |
| **screenplay** | Pure narration, **no** `Name: "…"` lines | no | no | Model ignored screenplay contract for this call (also provider_error). |

**Artifacts:** [`logs/narration_ab/report_20261023T172122Z.md`](../../logs/narration_ab/report_20261023T172122Z.md), [`.json`](../../logs/narration_ab/report_20261023T172122Z.json).

**Next live run (when quotas reset):**

```bash
python scripts/narration_format_ab.py --variants tagged,screenplay
# Optional: repeat per provider by temporarily pinning narrator route in settings
```

Stratify results by `provider/model` in the JSON `variants.*.provider` fields. **Primary metric:** `format_ok` rate on **fallback** routes, not only primary.

---

## Offline scorecard (deterministic, no API)

**Command:** `python scripts/narration_format_ab_offline.py`  
**Fixtures:** [`tests/fixtures/narration_ab/offline_samples.json`](../../tests/fixtures/narration_ab/offline_samples.json)  
**Output:** [`logs/narration_ab/offline_scorecard.json`](../../logs/narration_ab/offline_scorecard.json)

| Sample | tagged `format_ok` | screenplay `format_ok` | What it shows |
|--------|-------------------|----------------------|----------------|
| `tagged_clean` | yes | **no** | Ideal tags; screenplay parser missed line (apostrophe in `You're` vs quote regex — see below). |
| `screenplay_clean` | yes | yes | Tagged arm **repair** converts screenplay line → tags; legacy line parser works. |
| `screenplay_bleed` | yes | yes | Staging inside one quoted line; **bleed heuristic too weak** today (67 chars) — tune or add content checks. |
| `tagged_leak` | yes | no | **Repair closes orphan tags** before score; raw leak is not scored pre-repair. |
| `screenplay_truncated` | no | no | `truncated_screenplay` + missing dialogue on screenplay arm. |

**Caveats for interpreting offline rows:**

- Tagged arm metrics include `tagged_prose_repair` (screenplay→tags, close orphans), so they measure **ship path**, not raw-model compliance.
- Screenplay arm uses `legacy_prose` line + token rules; contractions inside `"…"` can fail line match (`tagged_clean` / `screenplay_clean` asymmetry).

Offline proves the harness and gates run; **model preference** still needs a full live matrix when API quotas allow.

---

## Live shadow (play / regenerate)

Each committed narrator turn sets `diagnostics.narration_format_shadow` (tagged vs screenplay on the **same raw**). Use regenerate-heavy sessions to build a provider matrix without changing shipped segments.

---

## What other chat / RP products do

Most consumer RP apps **do not** use roster XML or marker JSON. They treat the model reply as **styled prose** and apply **client-side highlighting**.

### Common pattern: markdown-ish conventions

| Convention | Typical meaning | Who |
|------------|-----------------|-----|
| `"…"` / curly quotes | Spoken dialogue | General RP guides, [Jenova formatting guide](https://www.jenova.ai/en/resources/ai-roleplay-dialogue-formatting) |
| `*action*` | Action / narration (italic) | Character.AI docs, most chat RP |
| `((OOC))` or `//` | Out-of-character | QuillTap / SillyTavern-style templates |
| `Name: line` | Chat transcript | [NovelAI `[ Style: chat ]`](https://docs.novelai.net/en/text/chatformat/) with phrase bias on `\nBotName:` |

**Character.AI** encourages parentheses for actions, `*italics*` for action/emotion, or quoted speech in definitions; intro message sets the pattern bots mimic ([parenthetical comments](https://book.character.ai/character-guide/advanced-creation/beyond-plain-text/parenthetical-comments)).

**NovelAI** (chat mode) explicitly trains bias toward `BotName:` / `YourName:` lines and stop sequences — closer to **screenplay/colon** than to XML ([chat format docs](https://docs.novelai.net/en/text/chatformat/)).

**JanitorAI / SillyTavern ecosystem** — character cards + first message define voice; output is usually `*actions*` and dialogue in quotes or plain lines. Cards warn against heavy bracket formats (W++) as token-heavy and off-distribution for some models ([NovelAI on ST docs](https://docs.sillytavern.app/usage/api-connections/novelai/)).

### “Parsing” in advanced frontends

Tools like **QuillTap** (open-source) go slightly further: configurable **regex rendering patterns** for dialogue, narration, OOC, plus **paragraph-level dialogue detection** (paragraph starts/ends with quote chars) when inline markdown breaks regex ([roleplay-rendering.ts](https://github.com/foundry-9/quilltap-server/blob/main/lib/chat/roleplay-rendering.ts)). That is still **presentation**, not simulation authority — no separate dialogue[] array for game state.

### What almost nobody does (in RP UIs)

- Roster-specific **XML element tags** per NPC in the model stream (our tagged arm).
- **Structured narrator JSON** with parallel dialogue arrays (our old marker JSON / intent-only JSON).
- **Python-validated segments as world truth** — ElephantTavern is closer to a **game engine** than a chat bubble app.

### Implication for us

- **Screenplay / quotes / `Name:`** align with model priors and the broader RP ecosystem; **tags** are an engine-friendly wire format, not a user-facing convention.
- Most apps accept **messy prose** and color it; we reject or retry because **panels + downstream systems** need reliable dialogue boundaries.
- A plausible production direction: **prompt for screenplay (or line-locked colon format)**, **parse with legacy + strict gate**, keep **tags in shadow** until A/B shows a clear win on fallback routes — or vice versa if tags stay stronger on your pinned narrator.

---

## Implementation discussion (next)

Decisions to make after a full live A/B matrix:

1. Default **wire contract** in `compile_system_prompt` / `wire_contracts.py`.
2. Whether **live adopt** stays tagged-only or switches to screenplay parser as primary.
3. Whether **history** stores tagged canonical text or screenplay (should match chosen wire format).
4. Retire or demote **tagged_prose_repair** screenplay→tag rewrite if screenplay wins (repair becomes typo-only).

No product change in this document — metrics and research only.
