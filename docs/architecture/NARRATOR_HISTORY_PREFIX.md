# Narrator history prefix

The code lives in `engine/turn_history.py` (`compact_live_history`) and
`add_to_history`.

## Prefix cache

DeepSeek and other prefix-cache providers cheapen a request when the
**start of the prompt is the same bytes as last time**. New text at the
end is fine. Deleting a line at the front is not.

A sliding window that dropped the oldest history row every turn would
change the first transcript sentence after the cap. The cache would miss,
and the opening scene would leave the model prompt.

## Epoch compact

History **appends**. When it goes over the cap, `compact_live_history`
drops a **chunk** of the oldest turns at once (about half the cap), then
appending resumes. A reply is never kept without the player line it answers.

That is one expensive turn, then many cheap ones. Dropped beats are not
rewritten by an LLM. They already live in SQLite as episodic rows and can
come back through memory search if the next line needs them.

The character budget has to hold a full window of turns (`waterfall_tier1_history_chars`,
16,000 by default). When it does not, turns are cut at the front on every request, which
hides the running scene and also breaks the prefix cache.

When the assembled prompt is over its character cap, `<memory_context>` shrinks first.
If that is not enough, `hard_cap_prompt` drops
the oldest whole beats from `<history>` until it fits. It never drops the block, so
the last scene is always there.

- No extra summary hop.
- No rolling session brief in the narrator prompt.
- Play UI and streaming still hide the ledger. A closed ledger is kept on the
  stored narrator history row so the next turn can copy the format. When the
  first reply missed that close, a ledger-only repair may supply the block
  before it is stored. Restated on-file rows are stripped first, and a
  repaired character fact stays only when this beat used its value words, so history
  keeps the closed block that was actually committed, including a quiet `none`.
- Anthropic and Gemini cache only the world head, so the byte-prefix win
  is mainly DeepSeek / OpenAI-compat. Continuity still improves for every
  provider.

Cache hits on the narrator should keep climbing through a normal scene.
They should drop once in a while, then climb again.

Live HP, combat flags, and scene stance sit in `<live_roster>` **after**
`<history>`, not in prefix `<active_entities>`. Identity (name, appearance,
personality, speech, goals, static combat lists) stays in the cache head.
A fight can change vitals without invalidating the growing history prefix.

## Same-turn regen beat

Regenerating one turn does not rewrite the cacheable prefix. The first
three Regenerate clicks keep the same narrator instruction, including
the compact social frame. Temperature steps up inside the regen ceiling
(`raised_regen_narration_temperature` in
`engine/narration_panels/pacing.py`) and the seed changes with the regen
index. The nonce stays on context for sampling and occupancy; a social
turn does not print it. On the fourth click (`REGEN_BEAT_THRESHOLD` in
`engine/narration_panels/regen_variety.py`) and after it, one line that
asks for another turn of events is appended inside `<turn_frame>`, after
`</history>`. It does not say which, and it stays out when the player's
note, a decided roll, or a told secret already says how the beat goes. Combat and other long frames still print the nonce
line in that same tail. `REGEN_BEAT_EXPERIMENT = False`, or context
`_regen_beat_experiment: false`, turns the beat off.
