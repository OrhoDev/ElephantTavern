# Why we stopped sliding narrator history

Short version for humans. The code lives in `engine/turn_history.py`
(`compact_live_history`) and `add_to_history`.

## The problem

DeepSeek (and other prefix-cache providers) cheapen a request when the
**start of the prompt is the same bytes as last time**. New text at the
end is fine. Deleting a line at the front is not.

We used to keep only the last ~10 turns. Every new beat deleted the
oldest line. After turn 10, the transcript started on a different
sentence every time. The cache died, and we paid full price for the
same chat over and over. The opening scene also left the model’s mouth,
which is how a couch-and-laptop night could forget it was a game on a
laptop.

## What we do now

History **appends**. When it finally goes over the cap, we drop a
**chunk** of the oldest turns at once (about half the cap), then append
again.

That is one expensive turn, then many cheap ones. Dropped beats are
not rewritten by an LLM. They already live in SQLite as episodic rows
and can come back through memory search if the next line needs them.

## What we did not do

- No extra summary hop.
- No rolling “session brief” in the narrator prompt.
- The ledger, analyst, and Play UI are unchanged.
- Anthropic and Gemini already cache only the world head, so this is
  mostly a DeepSeek / OpenAI-compat win. Continuity still gets better
  for everyone.

## What you should see

Cache hits on the narrator should keep climbing through a normal
scene. They should drop once in a while, then climb again — not sit
at a tiny system-sized chunk after turn 10.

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
`engine/narration_panels/regen_variety.py`) a short alternate beat is
appended inside `<turn_frame>`, after `</history>`. Later clicks rotate
the other beats. Combat and other long frames still print the nonce
line in that same tail. `REGEN_BEAT_EXPERIMENT = False`, or context
`_regen_beat_experiment: false`, turns the beat off.
