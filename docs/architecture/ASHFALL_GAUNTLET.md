# Ashfall release gauntlet

Technical release probe for memory retrieval, NCE lore packing, and Character DM
sandbox isolation. This is maintainer documentation, not a product pitch.

## What it proves

Against a live API (default `http://127.0.0.1:8000`) with a working narrator
provider, the script:

1. Plants a unique watchword in a world session, buries it under distractor turns,
   then paraphrase-recalls it and checks retrieval diagnostics.
2. Probes NCE lore activation on a forced lore beat.
3. Opens a Character DM session with a different secret and asserts that secret
   does not appear in world retrieval (sandbox firewall).

Outputs are dated JSON + Markdown under `logs/ashfall_release_gauntlet_*.{json,md}`.
Those reports are the source of truth for a run. Treat check names such as
`memory:watchword_in_retrieval` as lab labels, not UI copy.

## How to run

The live gauntlet script and the scorecard renderer are local lab tools. They are not in the public checkout. When those files are present on the machine:

```bash
# API must already be up with keys / models configured
python scripts/ashfall_release_gauntlet.py
python scripts/ashfall_release_gauntlet.py --base http://127.0.0.1:8000
```

Optional SVG summary for attach-to-PR / lab notes (not README bait):

```bash
python scripts/render_gauntlet_scorecard.py
# default: newest logs/ashfall_release_gauntlet_*.json → docs/media/gauntlet-scorecard.svg
python scripts/render_gauntlet_scorecard.py --input docs/media/gauntlet-sample.json
```

`docs/media/gauntlet-sample.json` is a checked-in fixture for the renderer unit test.
Live CI does not run this gauntlet automatically.

### Offline ship gate (pytest)

The release gate is the ledger, not the live watchword script. A named inventory
id becomes one card, an alias resolves “the gift” and “it's a gift” to that card’s visible metal,
a later “necklace” or “gold necklace” updates the existing “silver necklace” card,
a player-named metal prop still binds when the ledger closes as none,
a public metal correction rewrites the label and keeps the old name as an alias,
and rewind restores the earlier metal together with the pocket and the session row.

```bash
python -m pytest tests/test_story_objects.py::test_apply_joins_gift_and_rewind_restores_silver -q
```

The live script below stays optional. It is not the gate.

### Offline durable-gift gauntlet (pytest)

Validates that analyst-shaped ESE (session `knowledge.*` attribute + milestone) commits
to SQLite.

```bash
python -m pytest tests/gauntlets/test_durable_gift_gauntlet.py -q
```

## Relation to product proof

Player-visible proof of state and memory lives in the play UI (Recalled strip above
the input; Changed detail in the Logs wing). This gauntlet is the release lab that
backs those claims for engineers. See [AGENT_ARCHITECTURE.md](AGENT_ARCHITECTURE.md)
for the projection vs SQLite truth rule.
