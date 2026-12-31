# AI Interaction Architecture

Last verified against the working tree: 2026-12-23.

This document maps every major LLM role, prompt/retrieval path, structured-output
contract, and the boundary between model proposals and deterministic state.

## Design model

ElephantTavern uses a multi-stage turn rather than asking one model to act as planner,
rules engine, memory, and narrator. This is the correct architecture for a simulation:

- Rules check: Python gates for technique permission and proven hard-rule
  violations. There is no pre-narration referee LLM.
- NPC intent: coordinate non-player behavior when a fight needs it.
- Narrator: render the permitted outcome as structured prose/dialogue.
- Analyst: extract durable state changes after narration.
- Classifier/validator: cheaply validate or gate selected analyst work.
- Architect/summarizer/embedder: support authoring and memory operations.

Each task has an independent fallback chain in `engine/model_config.py`. Routing
overrides are stored in SQLite and exposed through settings. `engine/llm_router`
skips unconfigured or rate-limited providers, then records the winning
provider/model plus skipped/failed hops on `diagnostics.llm_routes` (also in
Diagnostics → Routes). A connection or timeout failure retries that same hop
once before the chain moves on. Rate-limit, billing, and auth failures hop
immediately. Embeddings use a separate runtime chain in
`engine/embedding.py` (`auto`: bundled Nomic ONNX when `models/nomic-embed-text-v1.5/` is present → Ollama if up → OpenAI → Gemini → Ollama last). The bundled model is 768-d `nomic-embed-text-v1.5-Q`. A missing file does not raise; the chain continues. Stored turns use the document prefix and lookups use the query prefix.

Play is **adaptive by default** (`play_profile=adaptive`; legacy `casual`/`simulation`
normalize to the same systems). Enabled systems still skip LLM work when the turn
does not need them: social DPR skips NPC intent, occupancy only runs on a
qualifying world site change and is blocked during combat DPR, and
Character DM keeps occupancy off (one-character roster) while sandbox Lane R
stays on. Optional starting scenarios split **first_message** (player-visible opening,
replacing `intro_message` when set) from **context** (sticky narrator oil in the
volatile prompt tail until the first live-history epoch compact). Legacy single
`scenario` blobs fill both. The opening on screen (Talk greeting, `intro_message`, or
first_message) is the first `<history>` row (`opening_history`), left out while the same
text is the scenario block; `intro_message` is never sent as a world rule. They are never auto-applied on Talk/Play.

## Architect seed ingest

Studio Architect (`engine/studio/studio_analyst.py`) extracts character and world fields from a
seed string. Short notes with no URL stay on the single-call path. The Architect may fill any
field the author could write by hand: world identity, opening line, narrator orders, lore,
schema, techniques, items, locations, and characters, or the character card. It keeps the
names and facts in the note. It may add only what follows from them, such as a voice for
a stated manner, or a cost in the world's own terms for a named power. It does not invent
a different setting or a proper name the note never gave. A short note can still fill a
draft when the model returns nothing. A long note is not copied into lore.

A seed that contains `https://` links is crawled by `crawl_url` in `engine/studio/seed_fetch.py`.
The seed URL is the start page, and only that host is followed. Non-URL text beside the link
(for example “Focus on Fallout 3 and New Vegas”) is author guidance: it scores which same-host
links are fetched first, and it scopes which era, cast, or region to prefer during extraction.
It is not a source of names and does not bypass the grounding gate. Existing https and SSRF
checks stay. The walk is best-first: Python scores each discovered URL from the guidance,
the path, the anchor text, a depth penalty, and junk penalties (login, cart, admin). A
MediaWiki category linked from a fetched page expands to its articles and those articles
are scored the same way. `robots.txt` is honored for the crawl; if it cannot be read, the
crawl continues. A same-host `sitemap.xml` may add up to 50 extra URLs, scored before they
are fetched. After the seed page is fetched, one Architect call may rank that page's
candidate links. Invented URLs are dropped. If the call fails or times out, the Python
scores stand. Thin hub pages still yield links but do not spend the character budget.
No login and no other domains. The walk stops at depth 2, 40 fetches, about 80,000
characters, or 90 seconds, so a slow site cannot wedge the API. World Architect runs in a
worker thread so ping and Studio navigation stay up.

The seed box does not receive the raw pages. The corpus is model input only. World
Architect reads it in batches, merges by name, then Python drops a technique, item,
location, character, or schema field unless its name occurs in the crawled text. The
Architect writes the descriptions. Python does not replace them with the page lead.
A cost or lore sentence is kept only when one crawled page supports it. A claim that
borrows a name from a different page is cleared, and so is wiki meta (prototype notes,
what the player does, an extractor describing its own job). Publication labels such as
Genre, Publisher, and Developer are not schema fields. Category labels such as Apparel,
Chem, or Skill Book are not items. A companion is filed as a character. A lore or draft
field is dropped when it names something the crawl never contained (Eldoria, Arcane Pulse,
Era Meteor Shower). A field the crawl does not support comes back as an empty list. No
fallback draft is built from a crawl. A failed crawl returns an empty package plus
`seed_error` and does not call the model.

`POST /api/studio/analyst/seed-fetch` still resolves up to three links for the Fetch
button and for character Architect, which reads one page rather than the crawl.
MediaWiki hosts use TextExtracts, then `action=parse`. Other pages use readability,
JSON-LD `articleBody`, or plain text. Open Graph descriptions are not article text.
A page must yield at least ~400 characters of real prose. Character Architect returns
`seed_error` and does not fill when that fetch fails.

World Architect converts a successful crawl into preset lore keys only (`setting`,
`factions`, `physics`, `physics_and_combat`, `combat`), plus `suggested_locations`,
structured `suggested_techniques` (description, root, mechanism, output, limitation,
cost), `suggested_items`, and `suggested_characters`. Crawled pages are untrusted import
data: https only, public hosts, size cap, no private or loopback targets.

`POST /api/studio/analyst/world` accepts an optional `world_id` so Studio can run the
world Architect before the world folder exists. Suggested display/internal names fill
empty identity fields only — never override a name the author already typed. World
Architect prompts treat the seed as authoritative source material and must not invent
an unrelated generic setting when wiki/series prose is present.

## Live turn sequence

### 1. Previous-turn finalization

Before accepting a new action, `/api/turn` commits the prior provisional narration to
role-tagged history and episodic memory. Regeneration replaces a draft rather than
creating multiple canonical memories.

Primary code:

- `api/routers/play.py`
- `engine/context/session_lifecycle.py` (`create_context`, pending-turn commit)

### 2. Preflight and deterministic mechanics

Slash commands can exit without an LLM. The pipeline normalizes player/OOC input and
applies technique permission, energy, cooldown, and status checks in Python. A standing
author's note on `session_prefs.author_note` is injected every turn as `<author_note>`.
A same-turn `(OOC: …)` remains `<player_directive>` and overrides the note where they conflict.
Extension contributions (`engine/extensions/`) are injected beside that note as
`<extension_prompt>`. A standing contribution with `ephemeral` false is kept
by id on `context["_extension_prompts"]` and injected again on later turns until
that extension replaces or clears it. Contributions with `position="in_chat"` are
inserted into `<history>` at their requested `depth` via `split_extension_blocks`.
One-turn notes stay on `_extension_ephemeral` and are consumed once. The text is
escaped and untrusted, the same as retrieved memory. It is not ledger truth.
The summary extension writes only that block, and only when
`systems.extension_summary` is on.
When `systems.scene_plan` is on, one quiet call writes `context["_scene_plan"]` before
narration and the assembler injects it as `<scene_plan>`. That note is untrusted prompt
text for the current beat. It is not appended to history and the analyst does not treat
it as a fact. A failed or empty plan does not stop narration.
When `systems.rolls` is on, `engine/skill_rolls.py` asks the analyst model before the reply
whether the message is a try that could fail, and how hard it is for this person. Python
rolls one d20 against a number from Tuning, and `<roll>` beside `<user_action>` tells the
narrator the decided result, without numbers. `/roll [level] text` rolls even when the
system is off. No answer means no roll, unless the player asked for one. Another take of
the same message keeps its roll. A turn that uses a technique never rolls.
`POST /api/turn/choices` runs only when `systems.story_choices` is on, after the
narration is already committed. It stores display lines on the turn entry. A click
sends one line as an ordinary player turn. The list is not inventory, vitals, or memory.
Look → Voice speaks the latest narration from this server (Windows speech, OpenAI, or
ElevenLabs). The key stays on this computer. Auto-read is off until it is turned on.

Primary code:

- `engine/pipeline/turn_combat.py` (`TurnPipeline._stage_combat_math`)
- `engine/technique_mechanics.py`
- `engine/status_mechanics.py`
- `engine/inventory.py`
- `engine/vitals_apply.py`

Player and NPC technique use share one commit path,
`engine/technique_mechanics.py::commit_technique_use`: unlock, prerequisite technique,
blocking status, cooldown, then energy. Nothing is charged when a use is refused.
The player path snapshots energy/cooldown *before* the charge
(`snapshot_technique_charge_state`); `_build_rule_blocked_turn` restores that
snapshot so a later hard-rule block does not keep the cost. A refused player use does not end the turn and does not charge energy or cooldown.
Narration still runs. The refusal is a system note (`player_technique_rejection`),
not an `ACCESS DENIED` error. A refused NPC use is stripped from the intent plan
(`_apply_npc_technique_rules` also drops `beat`) and reported in
`diagnostics.npc_technique_rejections`, so the narrator never dramatizes a move the
mechanics rejected and the NPC never pays for one. The player-facing system panel
names the refused move (for example
`⚠ Retsu tried "Crushing Fist", which isn't a known technique. Continue anyways?`);
the narrator plan must not include that name — only the abort DO line plus a gate
NOTE that demands an empty physical miss with no repertoire meta.

Named techniques match when the player writes the catalog name (word boundaries, not
substrings) or prefixes the turn with `/use TechniqueName`. Mundane kinetic acts
(punch, kick, slap, shove) are not techniques: they skip `commit_technique_use` and
still may deal damage through narrator `/damage` bands. Do not author a Slap/Punch
card for everyday hits.

Neither path fabricates an energy pool: a character with no `stats.energy` is not
given one in order to be charged.

### 2b. Occupancy encounters

A player line does not cue or commit a place. Python does not scan it for travel
verbs, exterior leaves, or party splits. Authoritative place writes are narrator
`<scene_update>`, slash `/location`, and god location. Python commits via
`commit_scene_move` when those fire; occupancy side effects run **after** that
commit (`apply_scene_side_effects`). `<now>` in the narrator prompt is the place
before this beat. If the beat is somewhere else, the narrator names that place
in `<scene_update>`. Prose does not move the scene. A missing tag leaves the
place as it was. The first `<scene_update>` is the place. A later tag that
names a different site, and the prose after it, are dropped from the stored beat.
A dialogue tag brings on somebody `<now>` said can be met here. Any other off-scene
roster character still requires `<present>`. Acceptable tag destinations are authored catalog / session
nodes, habitable rooms, and venue/dwelling hints (`diner`, `street`, `venue`,
`club`, `apartment`, `house`, …) — not atmosphere / metaphor NPs (`a long moment`,
`mess together`). `register_session_location` must succeed or `commit_scene_move`
is a no-op. Bathrooms, doors, booths, and hallways of the current place are **not**
transfers. A habitable room (kitchen, bedroom, office, living room) commits from
the narrator tag without a player-line cue and updates the HUD (displayed as
`Site, Room` when nested); occupancy still treats sibling rooms as `same_site`
under the parent. Signposts, **lane**, **path**, and "on the way" / "way back"
fragments are waypoints, not sites. Everyday *sites* the catalog never listed
(a named shop, a hospital) are registered on `context["session_locations"]` —
session-scoped nodes, not `worlds/*/locations.json`. Character DM is stricter:
narrator `<scene_update>` may stay, nest a habitable room, or move to a place
already on the sandbox catalog. It cannot mint a new site; `/location` still can. A curb, sidewalk, alley, or
street is not one of those sites: the label keeps the authored place it names,
or the current place when it names none. "The venue" is that current place, so
"alley behind the venue" does not open a site. On a macro site change occupancy
drops inject locals of the departed site and `/spawn` arrivals there, unless an
explicit `<present>` list names them and, on a narrator move, the player
brought that local on this line or on an earlier beat that did not change the
site (`with X`, `bring X`, `I and X`, or `X, come with`). A
narrator `<scene_update>` that changes the macro site keeps that list after
those unasked locals are removed as who traveled. Workplace locals at the new
site still inject on that same commit. When those tags are absent, the people
already with the player come along, destination locals still inject on a macro
move, and a name that appeared only in the player line is not attached as a
traveler. A speech tag after the place tag keeps a session companion who was
already on the roster, and keeps a local of the site being left only when the
player brought them on this line or on an earlier beat that did not change the
site. That hold lasts until the next committed site change, and a line that
leaves them behind clears it. It does not summon someone who was off the roster,
and an explicit `<present>` list ignores it.
`<now>` names people only when they have a bag or a status. A missing
location row is not a departure.
Interior `same_site` moves do not clear the cast by themselves.

Each turn clears the place receipt before play, so a quiet beat does not republish
the last move. Prose alone does not move the HUD. A missing `<scene_update>` does
not write the place from a leftover label.
A bare kind (`cafe`, `road`) reuses the session's existing site of that kind on
narrator `scene_update` (meal-site hints include cup/coffee so Cinder Cup counts as
a cafe). Outdoor and weather prose is not a location. `<present>Name</present>`
attaches world-roster characters only; unknown roles are dropped. Prompt
placeholder names such as `Roster Name` are ignored. No `<present>`
tags leaves the company unchanged. A present list that resolves to nobody
also leaves the company unchanged. Tags while the place stays are who remains:
listing keeps them, omitting one removes them. On a real site change, an
explicit `<present>` list is who came, and it is final: a companion it leaves off
stays behind, unless they speak after the place tag. A list with nobody on it who
can travel counts as no list. The player corrects it with `/spawn "X"` (someone who was travelling
along does so again) or `/remove "X"`. Somebody removed stays out until the player names them or moves to
another site. Somebody the player brought and left behind waits there: that place replaces the
home and work on their card until the story records another one, they are found
there without a chance roll, and a companion is one again. With no list, a line that leaves somebody
(`leave X`, `without X`, `X stays`, `X, hold the room`) still does. A local of the site being left is taken
off that list unless the player brought them on this line or on an earlier
beat that did not change the site (`with X`, `bring X`, `I and X`, or
`X, come with`). The list is who traveled; workplace locals at the new site
still inject on that same commit. Omitting the tags keeps the people already
with the player and still injects destination locals on a macro move. A
speech tag after the place tag keeps a session companion who was already on
the roster, and keeps a local of the site being left only when the player
brought them on this line or on an earlier beat that did not change the site.
That hold lasts until the next committed site change, and a line that leaves
them behind clears it. On a real site change `<present>none</present>` is the
narrator saying nobody came, so companions stay behind; on a stay it changes
nothing. An explicit list does not gain anyone from the hold.
It does not summon someone who was off the roster. Speech tags are checked again after that roster is final, so
a person who did not remain does not keep a line in the beat. An unclosed
speech tag for that person drops through the end of its paragraph. Narration
between two speech tags for that same person drops with them, except a
sentence that names someone still on the roster. An untagged
sentence that names someone off the roster, or a look that belongs only to them,
including that look with -ed, -es, or -ing on its last word, is dropped. Speech about them stays. The display length cap cuts at a sentence and closes an open speaker tag, so a trimmed beat does not leave a raw tag in the stored panels. When an analyst,
`/location`, or ensure commit moves the site, roster names already in the player
line are attached even if the narrator omitted `<present>`. A narrator
`<scene_update>` that changes the macro site does not. Waypoints, fixtures, and
unacceptable labels still refuse. A habitable room tag commits. Compound labels
that prefix a catalog site (e.g. `Ember Market - back stall`) canonicalize to
that site. `/location` and a locked scene stay command writers.
**Unified resolve** (`engine/location/resolve.py::resolve_turn_scene_move`) picks
one scene commit per turn when nothing committed yet: a narrator label, then an
analyst `location.current` only when this turn's scene commit already stored that
place. A player line is not a proposal. Narrator `scene_update` still applies
immediately at end of narration when present. Analyst `location.current` is
grounded only by that commit, not by travel verbs. Stamping
`_explicit_location_move_turn` alone is forbidden. Redundant same-label
`location.current` on the same turn is dropped (`scene_already_committed`).
Diagnostics record `location_resolve` with proposals and winner. Deferred analyst
evaluates location/time on the full turn in the background worker.
`engine/presence/occupancy.py::try_schedule_encounter` runs after a place **commit**
(and may also check same-site when preflight finds no cue). Occupancy fires on a
*site* change, not every room change: the site is the root of the `locations.json`
parent tree (a leaf with no parent is its own site; sibling rooms share the parent).
**Arrival eligibility** is off-scene available world cast (chance / priority / cap /
cooldown) — not “home/work matches this venue.” Authored `location` /
`work_location` / `home_location` are worldbuilding tools for **restore-on-drop**
and off-stage randomness (so characters are not frozen in a random bar after a
party); restore prefers `location` → `work_location` → `home_location` on drop.
Nobody is moved onto the active roster by this. The names stay on
`context["_encounter_state"]["ids"]` while the player is at that site, and `<now>`
says who of them is not in the scene. The narrator decides whether they are in: a
`<present>` tag or a line of dialogue brings them on. Prior-site locals are removed
first. Only `/encounter` puts people on stage directly; it sets
`context["pending_encounter"]`, which `build_prompt` renders as an `<encounter>`
block, cleared in `_stage_post_turn_sync`.

Code decides who is offered, the narrator who is there: `combat_active` blocks offers. The default
`systems.encounter_cooldown_turns` is 0, so a site change can offer people on the next
turn. A saved non-zero cooldown still skips. Cap via `systems.encounter_max_arrivals`,
optional per-character `encounter_chance` (deterministic per-draft roll; default
1 on-site / 0 barge-in), and
`systems.encounters` can turn the whole
mechanism off (default off for Character DM). Diagnostics may include `eligible`,
`rolled_in`, `rolled_out`, and reason `chance_miss`. Combat and cooldown still drop
occupancy-injected locals of the old site. Walking Kitchen → Living Room is
`same_site` and does not spawn. There is no room-adjacency graph.
`_encounter_last_location` is stamped when people are offered, when the skip
reason is `same_site`, or when the pool is empty (`empty_pool`). Combat and
cooldown blocks do not mark the site seen, so the same site can still arrive after
the fight ends. The stamp is part of the save and of each checkpoint, so load and
rewind keep the site already entered.

### 3. DPR and stage gating

The deterministic DPR heuristic classifies a turn as social or combat and records a
fast-path hint. It controls whether the NPC-intent call is eligible.
There is no pre-narration referee LLM.

Current behavior:

- Social DPR skips NPC intent (narrator owns dialogue and may invent concrete
  NPC actions when `<resolved_npc_actions>` is empty; LAW_2 only freezes DO/BEAT/AT
  rows when intent ran. Idle-actor LAW_7 still applies).
- Combat intent runs only when at least two active NPCs need coordination.
- Analyst runs unless the systems toggle disables it; the fast-path flag does not
  directly prevent extraction. Classifier/analyst still need a working utility
  model route — empty gpt-oss completions are treated as router failures.
  An analyst hop whose reply is not one JSON object or array is also a router
  failure, so the chain continues instead of handing prose to the extractor.
- Social stage (`systems.social_stage`, default on): when a promise is already
  open, Python injects that fact in `<social_stage>`. It does not list legal moves
  or ask the narrator to close with a tag. A quiet turn omits the block. A
  `<social_take>` the model still writes is stripped from chat; a missing tag is
  `none`. Illegal tags become `none`. With an open
  promise the block also says how the ledger closes one. An open promise has no deadline. It is a
  note between the two people. Python may keep `offer_promise` when the player
  line offers one, and `break` when the player hedges. Long-term relations
  (`dating` / `friend` / `enemy`) cannot come from Analyst extract.
  Speech-gear social turns (`social_take` is `none`, no material signal) do
  **not** skip Analyst by default. `social_take_speech` stays in the skip
  helper and fires only when `systems.analyst_fast_path` is on. Strict Mode
  still extracts and turns that opt-in off.

See `engine/pipeline/dpr.py` (`resolve_dpr`, `_should_skip_referee`, `_should_skip_intent`).

### 4. NPC intent (referee LLM removed)

Pre-narration **`task=referee` is not called.** Hard rules still compile triggers
and gate on player wording. After combat math, `evaluate_triggered_hard_rules`
(`engine/hard_rules.py`) blocks proven pattern violations (for example named fire
techniques forbidden at the current site) with the same `rule_violation` payload as
the legacy referee; intent may still run, narration does not. The full active set is
also injected for the narrator (`hard_rules_narrator_block`) for prose that was not
code-blocked. `code_referee` still runs earlier for cannot-act checks.

Eligible **NPC intent** runs through `_stage_parallel_referee_intent` when combat DPR
has sticky `combat_active` **or** a named technique **and** two or more acting NPCs
(`_should_skip_intent`). Kinetic-only combat mode (false strike match, no sticky fight)
skips intent. Social DPR skips intent.

Legacy referee prompt fields (world_rules NCE slice for referee-only context) are
not built on the turn path.

Hard-rule blocks use `INVALID_RULE` and `_build_rule_blocked_turn` (technique charge
rollback). Mechanical invalidity without a hard-rule payload is still narrator-owned.

The NPC-intent call receives:

- Scene and bounded history.
- Player action and OOC directive.
- Social map and NPC goals/psychology.
- Available NPC techniques.
- Voice cues.
- Combat state.

Intent is an ensemble coordinator for combat with 2+ acting NPCs. It does
**not** receive private witnessed memory. Secret bodies are included only when
a single NPC is in that prompt. Two or more NPCs share one document, so those
bodies stay out. A disclose token may still be set. `apply_intent_discloses` stamps the player before
narrator assembly when intent already produced a disclose.

Where the planner does not run, `engine/secret_telling.py` asks the analyst's model one
question before narration: does somebody here tell the player a secret in this reply? It
runs only when a person in the scene who can speak holds a secret the player does not know,
so most chats never pay for it. Its prompt is the only one that sees the locked text. The
answer is a number and a name, checked against who holds what. A yes unlocks one secret,
and `<known_secrets>` says who tells it now. Anything else, a failure, or ten seconds
without an answer leaves it locked. A model on the player's own machine is asked on every
third turn. Turning the NPC planner off turns this off too.

`tick_secret_reveals` remains the deterministic authored
flag/location/trust lane and does not require another LLM call. A trust condition
needs a tie that is not hostile, fearful or neutral, however strong it is.

The model-facing contract is a small fixed JSON object:

`{"environment":"","actions":[{"actor_id":"ren_carver","action":"...","beat":"...","target_id":null,"disclose":null}]}`

`actor_id` must be an acting (non-defeated) roster identifier, not a mutable
display name. Python retains the parsed action list through technique charging,
narrator injection, and NCE prefetch, so duplicate display names cannot merge
two actors. The former name-keyed JSON object is accepted temporarily as a
migration fallback; prose and arbitrary-map fallbacks are intentionally not.
`normalize_intent_plan` still strips dialogue/speech/line keys. Intent requests
pass a JSON Schema (`npc_intent_plan`) the same way narrator does; providers that
cannot enforce schema still get prompt-only JSON and deterministic validation.
Skip rules: social DPR and a single acting NPC omit the planner
(narrator owns those turns). A locked secret does not override that; it gets the smaller
question above.

Voice cues are short speech-style hints; card example lines stay on the narrator
path. The user prompt omits narrator `message_format` markup and is hard-capped
(~5600 chars) so large casts cannot explode psychology into the planner.

### 5. Retrieval plan and prompt assembly

`engine/context/prompts/assemble.py::build_prompt` (package
`engine/context/prompts/`; legacy shim `engine/context/prompt_assemble.py`;
also imported via `engine.context.runtime`)
applies token settings, builds deterministic
state, fans out retrieval lanes, and assembles tagged narrator input.

The prompt includes:

- Stable system kernel, protocols, style, and one narration reply shape.
  Live narrator format is **tagged prose only** (`<Roster Name>spoken line</Roster Name>`
  inline with staging). The prompt teaches that named close, the same close
  `<scene_update>`, `<present>`, and `<ledger>` use. A bare `</>` still parses.
  Stored beats keep the bare close; history replay expands it back to the named
  close before the model sees the turn, and escapes every other bracket so a
  prior reply cannot close `<history>` or forge a prompt tag. Player history
  that used quote or asterisk markers is replayed with the same
  `<player_dialogue>` / `<player_narration>` / `<player_prose>` tags as the
  current `<user_action>`. When the cast is known, an attributed quotation in
  a stored beat is lifted into that speaker's tag for the replay only.
  `tagged_prose_repair` normalizes screenplay, broken tags, HTML-escaped closes,
  and a double-quoted line whose apostrophes are contractions,
  leftover `[[Name]]` lines, a quoted line whose speaker is one person here,
  and a quoted line after a nearby action. A second quote after that speaker's tag stays with the same speaker when only staging sits between them. A glance that names someone else does not give that person the next quote; she, he, or they stays with the NPC who was already acting. Quoted speech about an absent person stays. A vocative inside a tag stays speech.
  A spoken sentence that names someone, or that reports what he walks or does,
  stays inside that tag. A stage verb inside ordinary words, such as rolls in
  a medical roll, does not end the tag. A tagged report stays speech when only
  its first sentence starts with he walks. Only a stage direction leaves the tag. Before
  segments/panels. Line breaks inside one speech stay in that speaker's row.
  A reply that still cannot be shown as speaker rows is stored as ordinary narration,
  and the turn is kept. Marker JSON is for intent/analyst/import, not the narrator reply.
  `<prose_markers>` describes how to read the player's `<user_action>`, not how to write
  the reply. Voice samples and dialogue-bank lines are rendered as `[Name] words`; history
  does not re-align to marker JSON. Models at about 24B and under
  (and any narrator whose context window already compacts the system prompt)
  get a shorter system prompt via `light_dialogue_contract` (no shipped style
  block). The speech sample stays on those compiles, and it uses one live
  roster display name when the cast is known. The standing place law in
  `<output_contract>` is a few lines, and when moves are allowed the contract
  shows worked openings beside the speech sample. Each opening is
  `<scene_update>` naming another authored site from this world's catalog,
  then the speech line, never the place in `<now>`. With no catalog, the
  sample stays `<scene_update>Exact site name</scene_update>`. The sentence
  count is the prose. On a move, that tag is the first line, before any
  `<present>` tags and before the prose, when the beat is at a different
  named establishment than `<now>`.
  The curb and the sidewalk of the place in `<now>` keep that name. Omit the
  tag while the beat stays there, and start with the prose. `<now>` is where
  this beat opened. Time of day is live at that open. Who is present is
  `<active_entities>`. `<now>` names a person only to attach a bag or a status.
  When the action has already reached a different authored establishment, the
  beat is that place. Open with the place tag, then write that place.
  Walking back to a place already left is that same site change. Its door,
  counter, or wicket still opens with the place tag.
  After a narrator reply that committed no place tag, the next `<now>` says
  the previous beat did not move the place and names the place that is still
  live. On any beat whose player line names a different authored place, `<now>`
  says the place is still the open one, those words did not move it, and the
  reply has to open with that place tag. It also names who works at that place
  and is not in the scene yet. This beat does not bring them in. The next
  occupancy check, before the following prompt, adds them, and that prompt
  already carries the arrival note.   A reply that did commit a tag does not add the
  previous-beat sentence. A tag that only repeats the place already open is not
  a commit, so the next `<now>` can say the previous beat did not move the
  place. The first beat has no previous reply, so it does not either.
  Prose does not move the scene. No `<present>` tags
  leaves the company unchanged. Tags while the place stays list everyone still
  with the player; omitting a name removes them. On a real site change,
  an explicit `<present>` list is who came. A local of the place in `<now>`
  stays off that list unless the player asked them to come, and omitting the
  tags keeps the people already with the player. A local of that place stays
  behind when the tags are absent, including when they speak after the place tag.
  No turn-frame line tells the model that this beat relocates.
  Marker settings still come from `GET/POST /api/settings/prose_markers`.
- World lore and rules.
- Character profiles and active deterministic state.
- Active relations and social map.
- One `<now>` block after `<history>`: place, the time-of-day band, weather, a bag or status line only for someone who has one, open agendas, and one line per attached bar. Who is present is `<active_entities>`. The band is Morning, Afternoon, and the rest of that list. The day number and the clock are not in the prompt. The time line says it stays that time unless the player's own line lets time pass, and how the reply then notes the new time in its ledger. A sentence that says hours already passed, or that the clock is running, is dropped unless this turn already applied a time skip or the reply notes the new time. A travel estimate stays. The line does not forbid a weekday or an hour when the scene itself named one. That bar line is the committed value, the band caption, and the band instruction. Python selects the time-of-day band from the stored minutes. Stowed bags stay out of a social beat unless the player line or recent history already names an item. Combat still lists them. Character cards do not repeat inventory. `<canon>` is the world text picked for this turn. `<offscene_relations>` is only edges with an off-scene endpoint.
- Permission-gated techniques (omitted from the narrator user prompt on social
  DPR when combat is inactive). The same gate drops combat vitals and technique
  lines on character cards, and drops fight-procedure world rules from `<canon>`:
  any `physics*` section (`physics`, `physics_and_combat`, `physics_and_anatomy`)
  and `rules_of_the_underground`. Setting, factions, and places stay. Combat
  turns still receive those sections.
- NCE lore.
- Episodic memory and session recall.
- Referenced/off-scene entity summaries.
- Feedback and pinned memory. `/good` style steering injects prefer-bullets only
  (`Player style preferences:`). Liked turns are not replayed as few-shot examples.
- Recent role-tagged history.
- Player action and OOC directive.
- Resolved NPC intent.
- Each NPC's `speech_style` on the character card. Card `mes_example` /
  `example_dialogue` inject via `<voice_reference>` (up to 480 chars per NPC,
  trimmed at line/sentence boundaries, placed immediately before the compact
  turn brief): **always** for Character DM (one-character chat); **gated** in
  world Play (addressed, intent plan, recent speakers parsed from live tagged
  prose as well as JSON/screenplay history, or unheard first appearance; idle
  NPCs already in narrator history drop out). Dialogue-bank ensemble examples
  are not injected. The block tells the narrator to write fresh lines. A spoken
  line that copies a card sample verbatim fails the narration quality gate and
  retries; the last attempt is kept if the model still copies. A planning dump
  or a reply that repeats prompt instructions or placeholder tags
  (`<present>Roster Name</present>`) also fails the gate and retries. After the
  company commit, an emptied beat is not saved.
- Compact turn brief: single-source cast, player-character boundary, pacing,
  and length hints without duplicating system laws or XML block preambles.
  Voice, presence, and format laws live on kernel / world orders /
  `<output_contract>` and are not restated here.

Live narrator and decision **system** texts are compiled from `engine/prompts/library.yaml`
(`compile_system_prompt` and `get_decision_system_prompt`). Host Settings → Tuning
stores tuning sets in SQLite `model_config` task `prompt_overrides`
(`engine/prompt_overrides.py`): edited prompts plus the numbers and switches listed in
`engine/tuning.py`. The main set applies everywhere; `worlds` maps a world, or `talk` for
all Talk chats, to another set. `api/state.py` says which world is being played. Prompts of
single jobs stay beside the job and are read with `resolve_section(id, shipped)`; code reads
a number with `knob(id)` when it needs it, never at import time. `get_prompt_library_section` overlays those rows on
the YAML: a missing key uses the shipped block, and a stored empty string omits it.
Narrator reply tags, the decision JSON template (`intent_json_template_v2`), analyst
attribute keys, and the time-skip JSON shape stay in Python and are appended around
the editable prose. The routes are localhost-only. `prompt_library_version` and the
narrator system-prompt cache key include the override fingerprint. The kernel role is
STORYTELLER: irony, sarcasm, metaphor, and comparison are in bounds; physics and
fidget inventories are not. App-wide prose wrappers are stored in SQLite `model_config` (task `prose_markers`),
not on the session document. Python parses them into `<user_action>` XML before the
narrator runs. The `<prose_markers>` legend is injected only when those wrappers are
not the default quote/asterisk set. The editor is Settings → Writing (phone Settings
includes the same fields). Chat → Look keeps only controls that change the open
session as they are edited. The compiled narrator system no longer includes a
`<prompt_tags>` index; kernel and `<output_contract>` already name the live tags.
World `config.system_directive` (plus legacy
`narrator_style`) is folded by `compose_narrator_brief` and injected each turn as
`<world_narrator_orders>` after kernel and protocol, immediately before
`<output_contract>`. World orders own voice and density.
Shipped `<style_constraints>` is omitted when those orders are present
(a Settings style override still injects). Compact and light compiles omit the
shipped style block as well. Kernel rule 7 says to build on `<history>` and write what these people do next.
Kernel laws are phrased in natural, positive storyteller prose. Precedence puts
kernel rules first, live `<now>` facts over older cards, `<resolved_npc_actions>`
as settled outcomes, and world orders as tone/style. The turn brief ends with a
player-character boundary line (`Player character (never assign spoken tags or
new actions): ...`) unless `ET_NARRATOR_OMIT_FORBIDDEN_SPEAK=1`.
Kernel law 6 names only the voice block this compile actually emits. Analyst
extractor and validator system text also load from that
library (`get_analyst_extractor_system_prompt`, `get_analyst_validator_system_prompt`).
`analyst_mood_base` is the short when-to-emit policy (no mood, relation delta,
inventory true/false, macro-site location, itinerary actions, performed time
skips). Types, attribute keys, band ids, and JSON shape stay on the extractor
JSON schema and are not repeated in prose. Prompt-budget
diagnostics report `system_chars` / `system_estimated_tokens` without capping the
system field.

Character psychology, speech style, and goals stay in the **user** prompt under
`<active_entities>` as one `<character name="…">` card each, pronouns first (and
`<voice_reference>` when present). The name attribute is what keeps traits from
smearing onto the next card. Prefix cards are **identity only**; per-turn HP,
combat flags, and scene stance live in `<live_roster>` after `<history>` so a
prefix cache can keep the growing transcript. World narrator orders are
session-stable, so they belong in system.

The narrator is omniscient over the **scene** (who is present, deterministic
state, relations, witnessed-public events). It does not receive authored secret
bodies unless the player or `"world"` is an audience. Secret text is never packed
into `retrieve_memory_context` or NCE.

`<user_action>` is treated as already committed: the narrator must not reprint,
rephrase, or re-stage the player's dialogue, thoughts, or voluntary actions, and
must not write in the player's first person. Kernel law 1 (`PLAYER AUTONOMY`),
the turn-brief player-character line, and tagged `<user_action>`
roles carry that policy. Gear and inventory passivity live in kernel
law 2 (`GEAR & STATE`) only — not repeated in the turn frame. Bags and statuses
live in `<now>`, not on the character cards, including social turns. GEAR treats
gear as stowed-by-default unless the beat or history draws it. Enforcement is
prompt-side only (no post-check).

The prompt order intentionally places relatively stable material before volatile
turn data to improve provider prefix-cache reuse.

### 6. Structured narration

The narrator receives a roster-aware JSON Schema built by
`engine/narration_panels/schemas.py`. The document contains:

- `narration`: prose containing `[[Dn:Speaker]]` dialogue markers.
- `dialogue`: rows containing marker ID, speaker, and text.

`engine/llm_router/structured_output.py`:

1. Determines a capability tier.
2. Uses synchronous forced structured output when incremental structure is not
   supported.
3. Otherwise streams provider output through an incremental marker/dialogue parser.
4. Parses and repairs the final raw response (code fences, prose preamble and
   trailing junk around the JSON object are ignored).
5. Validates the local document. Legacy ``Speaker: \"…\"`` lines wrongly pasted
   into ``narration`` are hoisted into ``dialogue`` rows with ``[[Dn:Speaker]]``
   markers before validation. Dialogue rows are validated one by one: a
   near-miss speaker is remapped onto a unique roster name ("Lane" ->
   "Lane Ash"); an off-roster or malformed row is dropped together with its
   marker and listed under `diagnostics.narration_structured.dropped_dialogue`.
   The session player (`is_player` roster row) is not a schema speaker.
6. Splices narration and dialogue into legacy display text (`narration_text` on each turn).
   The storybook **panel** layout and beat-panel stream events are **retired**; the play UI
   renders prose from `narration_text` (streaming uses `chunk` / `stream_clear` NDJSON only).
   Each piece goes to the browser as it arrives. `settleArrivingText` in
   `frontend/src/utils/streamNarration.js` holds back half a tag and notes for the engine,
   and closes open speech so it reads as speech. Thoughts a model writes into its answer
   are taken off in the router, for every task (`engine/llm_router/thoughts.py`).
   Optional `scene_update` (JSON field or `<scene_update>` tag) commits a named or
   reused site at narration time. `<present>` is the company: who remains when the
   place stays, who came when it changes. Analyst `location.current` does not
   open a place the narrator omitted.

Live play does not send a narration JSON schema. `compile_system_prompt` always
closes the system text with the tagged-prose `<output_contract>` (`<Name>speech</>`).
The turn stamps `_narration_output_mode` as `tagged_prose`. Marker JSON remains
for import, analyst, and tests.

When the document does not validate, `salvage_narration_document` recovers the
complete fields of broken/truncated JSON through the same validation; otherwise
`extract_narration_text_fallback` produces display text only. Neither path, nor
`_extract_narration_from_response`, ever passes JSON syntax or `[[Dn:...]]`
markers to the player or history. Legacy/analyst/history text renders dialogue
as `Speaker: "text"`.

Incremental parsing plus final repair/validation does not imply provider-enforced
schema during streaming. Anthropic `ask_stream` and Ollama `ask_stream` **do**
forward the caller's tools/`format` schema (`engine/engine_anthropic.py`,
`engine/engine_local.py`). Remaining P2 weakenings: Groq Llama-class hops stay
`json_object`; HTTP 400 retries still drop `json_schema`, but the hop now records
`schema_dropped` and `structured_output` (`json_schema` / `json_object` /
`prompt_only`) on `diagnostics.llm_routes`. On the synchronous path, a
schema-dropped answer is held while the router tries a later reachable hop that
still enforces the schema (`json_schema_strict` / forced tool call); if that hop
fails, the held answer is returned. When a stream breaks off after its first
piece, a usable narration is kept as the turn (`diagnostics.stream_partial_kept`).
Otherwise the router yields `StreamRestart`, the screen is cleared, and the next
provider starts over, so two answers are never spliced. With no provider left the
turn ends as `diagnostics.stream_interrupted`. OpenAI `ask_stream` streams Chat Completions deltas with the caller's
`json_schema` as `response_format` and reports usage via `set_last_stream_usage`
(`engine/engine_openai.py`). OpenAI-compatible providers resolve as
`json_object` (their adapters send the schema, but enforcement varies by model).
DeepSeek (`deepseek-flash` at `https://api.deepseek.com`) and Qwen (`qwen3.7-flash`,
base URL from `QWEN_BASE_URL`) are optional OpenAI-compat hops: thinking is disabled
on narrator by default. `enable_thinking=True` opts in, and a returned scratchpad
is stored on `diagnostics.narrator_reasoning`. The same turn stores
`narrator_system`, `narration_prompt`, and `raw_response` so the place rule can
be read beside the reply. Cache hit/miss tokens land on `diagnostics.cache_telemetry`.
Neither is a default narrator or analyst assignment. Qwen's key and endpoint must
belong to the same Model Studio region.
Before wire, `sanitize_openai_compatible_schema` (`engine/provider_json_schema.py`)
strips `pattern`, length/item/numeric caps, and fills empty property nodes with a
`type` so Cohere (and similar) accept narrator dialogue ids and analyst
`old_value`/`new_value`. Python still validates markers, quote-free speech, and
attribute values after the hop.

Legacy prose/XML/beats parsing remains as compatibility fallback.

### 7. Post-turn and analyst

Every narrator reply ends with one `<ledger>`. An unchanged beat writes
`none`. After valid narration, the pipeline peels a closed `<ledger>` tail
from the narrator reply and applies lines that already pass the Analyst
validators. The Play UI stays ledger-free. A closed grammar block is kept on
the stored history row so the next reply can copy it. A bad line is wiped: it
is not applied, stored, or quoted back. Mechanical line repair (case, repeated
spaces, wrapping quotes) still runs on peel. Place, techniques, and combat
stay on `<scene_update>`, slash commands, and technique commit. The clock moves
with a `time <band> [days]` line, which `<now>` asks for only when the player's
line lets time pass. It is not replayed in history: copied, it would move the
clock again.

When the close is missing or cut, the request path asks the narrator for the
ledger alone. The prose already shown is not rewritten. Python peels that
reply and keeps it only when it closed and did not drop a draft row. Rows
already on file that the first reply did not write are stripped. A repaired
character fact stays only when this beat used its value words. New rows
that remain are committed. When nothing new remains, a quiet beat closes as
`none`. A written `none` and a closed grammatical block are trusted,
including a partial block. Repair output is never shown. Cue sentences in
the player line do not reopen a trusted close. The stored history row keeps
the stripped closed block that was committed.

A closed block commits on the request path. Python applies a line only when
this beat named that change: a take needs the whole object name and a
hand-over, an object fact needs that subject named this turn, and opening a
promise needs every content word of its quote. A take and a drop of the same
thing in one block are one hand-over: when the giver really carries it, both
apply however the beat worded it (`toss`, `slide`, "the compass" for the silver
compass). When only the take is written, the previous holder's row is released
too. A drop needs the beat to say the thing, or the player to say `it`. Part of
a stack moves unless the beat says all of it. A catalogue item two people can
both own moves only when the beat shows the giver giving it. An alias line is
`fact "sister gift" alias "the gift"` and commits as `alias.gift` when the
card already exists and this beat named the subject or the alias phrase.
It does not mint a new card from a bare `this` or from an unbound alias.
A person or place alias is the same grammar on the existing entity:
`fact Ren Carver alias "the locksmith"` writes `alias.locksmith` on Ren,
not `knowledge.alias`. The beat still has to name the person or place, or
the alias phrase. Python refuses a bare `this` and another roster name.
A name binds to the exact roster name first, then to the one person who shares
whole words with it, so `Ren` is never Renata. A ledger fact about a person
stays on that person even when its value mentions a card.
If the ledger closes as `none` and one sentence uniquely names that person
or place and the title, Python still writes the alias. A unique job fact
does the same.
A colour fact that names a metal writes `material`. A gift handover writes
`alias.gift` on the card that changed hands, and a take reuses a card
already labeled with that prop. A shorter subject reuses the card when
exactly one label or alias contains that phrase. The metal is material, so
`gold necklace` reuses `silver necklace`. If the player names a metal prop,
the narration repeats that phrase, and the ledger closes as `none`, Python
still writes the card and the material. A later player correction that
names the card and the new metal updates that material. If the label
contains the old metal, Python rewrites it to the new metal and keeps the
old name as an alias. A metal the player denies ("gold, not silver") is not
the correction, and a material the ledger wrote this turn wins. Two promises
between the same people are one only when one wording contains the other.
A promise ends as `kept`,
`broken`, or `dropped` (called off, or replaced by a new plan). Only an open
promise between those two people can be closed, and closing lines do not count
towards the two new promises a beat may open.
A reply that starts over after its closing `</ledger>` is cut there. The contract
asks for a `job` line when the story first names somebody, which is how invented
people reach the People list. After an empty narrator reply, or one cut off
mid-sentence, the retry runs with thinking off; a reply that stays cut is shown up to
its last full sentence, and `/pass` tells the next `<now>` how much time went by.
The player's name may stand in for `I`, `me`, or `my`. Python does not mint
a promise from the player line. Cue sentences do not reopen the Analyst after a closed ledger,
unless this beat had a gift, handover, or material-correction cue and the
committed ledger wrote neither `alias.*` nor `material` for that prop.
Combat, spawns, a place change, and a refused take, promise, or fact still can.
A clean closed block that already saved the bind, and a closed block with
nothing refused on an ordinary beat, still skip the Analyst.
A missing tag, an unclosed tail, or a closed block whose every line failed
the grammar is a miss. After a failed repair, no partial line is applied, and
the deferred Analyst runs as before (unless the ledger is frozen or the turn
was a command).
The callback is told the ledger missed this beat, and it is asked for this
beat's durable facts, including a spoken job or home on the roster person
and a spoken promise the ledger missed. It is not shown
the wiped line. On that callback only, Python may record a proposed promise
through `record_ledger_promise` when the oath wording is grounded in this
beat the same way a ledger promise is. An ordinary analyst turn drops
promise proposals. A trust, fear, or debt aimed at someone who is not in the
scene is stored as `knowledge.<predicate>` on the subject. When the player
names that party and the extraction does not, Python still writes the note.
A bond aimed at the other person in the room is refused when the player
named someone else.
A spoken trust, fear, or debt is a material cue, so a missing ledger still
calls the Analyst when the narration is long enough to ground the beat.
A planted secret, cipher, or password is also material, and a debt line does
not cover that extra cue. A gift, “turns out”, or material correction is
also a material cue, so a missing ledger still extracts.
`item`, `secret`, and `agenda` bind the entity to a roster display name, which
may be several words. The id after that name is one token already in the prompt.
A phrase is not an id. When the callback instead emits an attribute whose key
is one predicate word and whose value is the other roster name, Python stores
that row as a relation. An invented inventory slug stays dropped.
Import memory scan has no tail, so the Analyst stays the witness there.
A regenerate is a new completion. The existing purge drops the discarded
take's rows before the replacement runs; the new tail is whatever that take
emits, and a closed `none` leaves the ledger clear of the old take.

Default HTTP play still queues a deferred payload when the callback runs:
the API appends/autosaves the provisional turn and launches a daemon worker.
`systems.analyst_strict` (Deploy: Strict state commit) instead runs the
analyst inline before the turn returns. Extraction still happens after
narration, not as a pre-apply schema loop. Turn diagnostics record
`ledger_tail` (`applied`, `dropped`, `none`, `absent`) and
`analyst_pipeline.reason` of `ledger_tail` versus `queued_background`.
`rejected_form` is a count only.

The extractor uses a mode-split JSON Schema with dynamic enums when roster and
Known Schema exist. Python fills attribute baselines and commits rows
(allowlists, inventory snap, witness and DM firewalls,
restated-attribute drops). Per-turn caps stay (four attributes, two relations,
one milestone, and the other typed slices). Rows that already passed parsing
and then lost a slot are stored in `analyst_archive_items`, not as events.
They are proposals: replay, episodic search, and the narrator prompt do not
read them. Keep re-validates one narrative row (attribute, relation, milestone,
secret discovery, lore invalidation) and applies it through the ledger at the
current turn. Keep and Undo answer 409 while an extract is running (the worker's
snapshot would overwrite the click), and both write the active take, the save and a
checkpoint. Undo restores the value the undone row replaced. Combat, vitals, time skips, spawns, and itinerary stay in the
archive with no Keep. Dismiss records a decision only. The bulk-validator LLM runs only when
`systems.analyst_strict` is on. There is no pre-extract durable gate.

Providers in plain JSON mode (DeepSeek, Qwen, most Groq models) are not sent the
JSON Schema, so `describe_schema_in_messages` writes the field names into the system
message, and `spread_change_item` reads the common other spellings of a fact
(`path`, `"knowledge.home"`, a nested `knowledge` object).

Before extract, `_should_skip_analyst` skips a slash command that never
narrated (`command_mode`), an explicit Analyst-off freeze (`ledger_frozen`,
which the play sheet names), speech-only social beats when opt-in
`systems.analyst_fast_path` is on (`social_take_speech`), or a classified
stable beat (`material_change=False`, reason `stable_turn`). Combat,
material cues, place shifts, turn events, and resolved NPC actions still
extract. Deferred hops use the same gate — a stable social turn does not pay
for an empty extract. `systems.analyst_strict` still extracts. Continuation is
not a gate by itself. A same-turn regenerate
clears `_analyst_last_turn` and extracts again. The stamp is written when the
extract is launched, so a second send does not start another extract for the
same in-flight turn. `_turn_has_material_state_signal` feeds both diagnostics
(`analyst_material` `hit` / `reason`) and the `stable_turn` skip.
Everyday
nouns that are the current venue or a room inside it (booth, diner, bathroom,
door mentioned while already at the burger joint), eating collocations, and
invitations are still marked non-material in diagnostics.
Tone is not extracted. Banter should return `{"changes":[]}`. Elapsed story time is an
analyst `time_skip` row with a canonical **band id** (`morning`, `evening`, … from
`engine/chrono/bands.py`), optional `day_delta`, and optional `weekday` — never
raw minutes on the extract path. Python resolves `land_band` / `land_weekday` plans
and commits chrono. An empty extract or a successful extract that omits `time_skip`
leaves the clock. After an extractor error, a worker timeout, or a stage that never
ran, closed-form fallback may synthesize the same band shape from a player-line
numeric clock (`until 3:15`, `15:04`) or counted span (`three hours later`,
`two days later`) only. Phrase-only skips without analyst or closed fallback do not
move the clock. `/time`, `/pass`, and `/clock` stay command writers. The separate
**elapsed-time classifier** LLM is not used on the play path. `/time`
and `/clock` set an absolute clock through `commit_clock_set` (no skip marker). Both
writers mirror the result into SQLite `world_clock`.
A committed `time_skip` advances live `chrono` before the HTTP response returns
when the analyst ran inline. When that skip also names a weekday and/or clock ("until Thursday", "until past 1 AM",
"seven o'clock", "seven-oh-two", "Thursday evening"), Python lands on that
weekday and/or clock and sets `chrono.minutes`. "Until past 1 AM" from Evening
is a clock landing (forward to 01:00, Late Night) and does **not** wait on the
deferred analyst. Chat projects a fuzzy time-of-day band from `engine/chrono_bands.py`
(Late Night, Dawn, Morning, Midday, Afternoon, Dusk, Evening, Night), not a running
`HH:MM` watch. **Advance phase** in the Look wing (`POST /api/session/play_prefs`
`advance_chrono_phase`) is a manual host control—same class as `/time`; it does not
run through the analyst. The clock does **not** creep by a few minutes each turn;
`minutes_per_turn` defaults to `0`, and the old factory `5` is frozen on load
unless the player opts into a rate (`chrono.tick_opt_in`). A starting scenario
that names a time of day opens the clock on that band. `<now>` states the band
and that it stays that time unless the player waits, sleeps, travels, or names a
later time. A sentence that claims the current light is a different band is
dropped, unless the reply's `time` line moves the clock. A plan, deadline, or noun that only
mentions another band stays. Players move time
with skip language, `/time`, `/pass`, Advance phase, or that
opt-in per-turn rate, or with the narrator's `time` line. The same
marker prevents the deferred analyst from applying the skip twice. `maybe_inject_explicit_time_skip`
scopes regex to the **current turn** only (not `<recent_history>`); it may inject a
`time_skip` op for deferred ESE when inline sync did not commit but the gate would
(no-op if already applied). Optional session pins (`session_prefs.lock_time`,
`session_prefs.lock_location`) block automatic skips, travel language, and analyst
`time_skip` / `location.current` (`time_locked` / `location_locked` flags). They do
**not** block `/time`, `/pass`, `/location`, Look panel edits, or God scene writes.

The deferred snapshot is a proposal. `execute_analyst_pipeline` runs with
`persist_changes=False` (RAM on the snapshot only; no `create_entity` minting).
`launch_deferred_analyst` commits the validated ledger when the session still matches
and that turn row is still in the log on the same draft. A forward send does not bump
`analyst_generation` and does not drop the in-flight beat: if the player is already on
a later turn, the worker applies committed place and stance onto the live cast
and persists that turn's ledger. It does not copy the old snapshot over live state.
If a newer turn already moved the scene, that scene stays. While the player is still
on the same turn, live commit also requires `analyst_generation` and `_regen_nonce`
to match, so regenerate, rewind, load, init, and an edit of that prose still discard
the old take. Jobs that arrive while a worker is busy wait in a short FIFO. A
generation bump drops queued jobs for the take the player is on; earlier beats stay
queued. A finishing worker hands its gate to the next queued job (`holding_job`), so
the player's next line never starts between the two. If the player has flipped to another take of the same turn, the worker still
writes diagnostics and the post-analyst snapshot onto **that draft's slot**
(`drafts[i]` + `_runtime.draft_contexts[i]`) and does not merge live SQLite. Slot
writes abort on session swap or a missing draft index, not because the player sent
the next line, and not because live `_regen_nonce` moved when the player selected a
different take.
Draft select never waits on or launches an LLM: it restores the
stored slot and replays that take's ledger. While the selected slot is still pending,
an in-flight extract of that same draft is left to commit its rows; an in-flight
extract of a different draft is invalidated with `analyst_generation` before the
empty turn-N purge, so that job cannot commit the previous take onto the selected
draft. Rewind uses that same slot. When the anchor turn has
``draft_contexts`` or a draft overlay, Python installs that context and purges
later rows. A pruned turn starts from its nearest checkpoint. Replay remains
only for a legacy anchor with neither snapshot nor overlay, and a replay failure
aborts the rewind. Durable saves keep ``turn_log[..]._runtime`` for recent turns (same window
as live RAM retention) so each draft slot restores from disk; older turns fall back to
``drafts[i]`` plus ``coerce_latest_runtime`` rebuild. Regen/rewind/load/init bump `analyst_generation`. Draft select bumps only
to invalidate a different take's in-flight extract before an empty ledger replace. God Mode, character patch, and simulation play prefs bump after a Python write
and do not wait for idle. A successful canon slash (`/rel`, `/place`,
`/combat`) bumps the same way when command-mode persist commits the God helper write. Editing the latest turn's stored prose also bumps so an
in-flight extract of the old text cannot merge. Regenerate purges durable writes for that
exact turn (`purge_session_memory_at_turn`) **before** the replacement draft runs, so drafts
replace prior same-turn state instead of stacking milestones and Known Schema
does not still show the discarded draft's `location.current`. The worker itself does not
purge: rows already on the turn are this take's narrator ledger and story cards. Player
`location.current` that is a restatement of live scene, or a new place the turn
prose never established (travel language or an everyday place noun), is not
committed — otherwise a regen that mentioned a door keeps the HUD there on the
next take that never left the burger joint. Rewind, load, init,
branch, and regenerate bump `analyst_generation`. `persist_changes=False` is not a dry run of
live state: it still mutates the snapshot. A take whose extract never finished (the app
closed, or the player left) is relaunched on load by `resume_pending_extract`
(`api/deferred_analyst.py`); only the latest turn is resumed. Treating it as “no writes” without the
identity gate would not close rewind/regen races.

The analyst receives (ingest message, not the narrator prompt):

| Signal | Narrator prompt | Analyst ingest |
|--------|-----------------|----------------|
| Turn history | `<history>` (large) | Tail `<recent_history>` (~3 turns) |
| Location/time frame | `<now>` (place, clock, weather, bags, statuses). The clock is the stored day and hour, with no naming ban. | `<canonical_frame>` (scene, chrono, roster `location.current`; omitted when session pins block auto writers) |
| Memory RRF | Full `<memory_context>` episodic block | Same rank-fused lane as narrator (`retrieve_memory_context`: BM25 + semantic RRF), assembled as `<analyst_episodic>` with canonical turn quotes — not narrator diagnostics echo. Omitted on non-material social turns (`analyst_material.hit` is false) so banter extract stays a short volatile tail. |
| This turn | Full user frame | Player + Intent + Narrator lines |
| Budget | ~24k user chars | Task ceiling 8000 (`fit_task_user_prompt`; frame + turn lines preserved) |

Legacy call sites without `context` still send the three-line message only.

Also wired into extract (via roster/schema blocks, not duplicated narrator prompt):

- Scene/world roster and witnesses.
- Existing scoped database attributes.

It proposes typed changes such as vitals (residual injury only), attributes,
relations, milestones, `secret_discover` (authored or session-secret audiences),
`secret_invent` (a session secret proposal; Python stores it; the body stays off
the narrator, play payloads, and logs). A `secret_discover` whose id is not
already in the catalog is stored as `secret_invent` when the body was spoken
this turn. A `secret_invent` whose body is not that spoken cipher takes
the phrase the player quoted this turn in a line with a code or a plea for secrecy
("tell no one", which is not stored with it; a code quoted inside the phrase is part
of it), or the one cipher-like phrase spoken
when the player quoted none. A turn that spoke no cipher and no quoted secret
stores none. A spoken sentence that is not that cipher is dropped
(`not_spoken_cipher`). A proposed body that was not spoken this turn
and is not that cipher is dropped. If the player quoted one cipher to one
named NPC and the extract missed it, Python stores that cipher as a session
secret for that NPC and the player who said it. Quoted speech with no cipher shape
and no secrecy word in the line is dialogue, not a secret. A later restatement that differs only by punctuation
stays the same session secret. A multi-sentence spoken paragraph, or a body
longer than 32 words, is not a session secret. `about` may be a world character id even when
that person is off stage. Contractions and two-part description hyphens do
not count as a second secret. A loose proposal that names that spoken cipher
in `fact`, `cipher`, or a similar field is stored as `secret_invent`. The
per-turn invent cap keeps a usable body ahead of a short one. A material turn
whose proposals all fail normalization is extracted once more. `lore_invalidate`
(NCE mute by catalog id), agenda completion when agendas exist, a one-bit
`combat_state` (emit only when the beat clearly starts or ends a fight), and
itinerary/time skips. It reports who arrived or left as a `cast` row (below), not as
`spawn_entity` or `despawn_entity`.
Freeform `knowledge.*` attributes are not secret discovery. A
`knowledge.<person>` note whose value names the current scene does not commit
while that person is absent from the present cast (`absent_whereabouts`). A
note that names some other place still stands. A relation commits only when
one sentence of the turn names both people and the bond. A row the beat did
not earn stays uncommitted (`relation_unearned`).
Python resolves entities, applies confidence/allowlist rules, validates changes,
and dispatches committed operations through ESE. Occupancy, `/spawn`, explicit
clock skips, sticky `combat_active` (DPR + `sync_combat_active_after_analyst` /
`_derive_combat_active` using turn evidence, not frozen `_dpr_mode`), and
same-site cast mutations are Python-owned and are not in the extractor JSON
schema. `/combat on` sets `_combat_manual`. While that lock is set, a peaceful
turn does not clear `combat_active`. `/combat off` and an explicit analyst
`combat_state` of false clear the lock. Technique-started combat with no manual
lock still ends on a peaceful turn. After extract, the pipeline injects arrival
`spawn_entity` only when the analyst set that NPC's `location.current` to the
live scene and the turn names them (`engine/presence/arrival.py`). Arrival verbs
do not spawn anyone. A `cast` row (`entity`, `move: arrived|left`, `quote`) becomes
`spawn_entity` / `despawn_entity` only when `keep_shown_cast_changes` finds the quote
in the narration outside other people's speech and the turn names the person. The
player's line is never evidence. Someone added this way becomes a witness of that turn.
`cast_in_doubt` opens the analyst on a beat its ledger would otherwise close: somebody
off stage was named, or the prose has somebody leaving.
A milestone alone cannot join or clear cast. Post-narration combat sync
runs on every turn (including deferred analyst) and holds sticky
`combat_active` while the op list is empty. End-of-turn session hygiene
(`engine/context/session_hygiene.py`) uses that same hold when the committed
extract list is empty (analyst skipped or deferred). A peaceful extract with
real ops may still clear the flag, and that write updates the turn
`diagnostics["dpr"]` snapshot the client receives. Session load still clears
a stuck flag from the last turn's text. A manual combat lock is left alone. Successful `/spawn` sets the same canon flag as `/combat`
so an in-flight analyst cannot merge a pre-spawn roster over the new cast member.
`run_extractor` and `run_bulk_validator_detailed` now send JSON Schema
(`engine/analyst_schema.py`, `json_schema_strict=False`) on the same provider path
as narrator/intent. Schema-shaped JSON is still a **proposal**:
`parse_analyst_extraction` + `validate_extraction` + `apply_ese_ops` remain
semantic authority. JSON Schema validity is not domain validity. God Mode writes
are a separate typed API (`POST /api/god/edit`). A mood edit is refused.

The analyst is the callback when the narrator tail is missing or cut off. It uses the same model class
as the narrator. Narrator calls send a completion cap from the Look prose tier
(minimal 1536, brief 2048, normal 2560, rich 3072, vivid 4096, plus 256 tokens
of ledger headroom). Combat and dramatic beats use at least the rich total.
An explicit `token_economy.narration_max_tokens` still wins, including 0 for
unlimited, and a positive routing assignment cap wins over the tier. An
uncapped Analyst hop is sent `ANALYST_COMPLETION_WHEN_UNCAPPED` (8192). If
that extract is truncated or the reply is not parseable JSON, the extractor
retries once with a JSON-only instruction and without the schema request. It
does not double the budget. Valid JSON whose changes were all rejected is not
retried as a parse failure. A JSON object wrapped in surrounding prose is still
parsed.
The grammar lives in the session-cached system `<output_contract>`
and is not repeated in the turn frame. The peeled block is never written into
history. Groq `json_schema` hops that return HTTP 400 for a schema or
generated-JSON mismatch retry once in `json_object` mode on the same provider.
Its remit is durable state (place, clock, relations, possession,
knowledge, rare climactic milestones) plus residual vitals. Character mood
is not stored. Turns stay verbatim in `events` (`type=turn`) and can be
quoted later; tone stays in that text. Same-site
walk-away prose does not clear the roster by itself. "I head out" without a committed
site change does not clear the cast. Site travel drops occupancy locals and spawns who were not brought along.
People already with the player stay. `/remove` and God Mode call `remove_entity_from_active_scene`. Arrivals,
party logistics, and mild social tension are
**not** milestones — scene roster / occupancy / episodic memory own those; Python drops
trivial milestone prose (`milestone_scene_chatter`). Concretely:

- `inventory.<item_id>` is applied by `add_item` / `remove_item` and, in the
  same step, `sync_pocket_card` (pocket plus story card). A gain leaves that
  character as the only current holder. A loss supersedes that holder's edge
  instead of leaving a strength-0 row. An Analyst or ledger `holds` relation
  is refused (`holds_is_pocket`). `known_item_id` gives the one id for whatever
  the line called the item: holder's pocket, catalogs, a card's current or
  former name, then other pockets. A catalog id applies
  with no regex. An unknown concrete id is registered as a `session-*` row when
  emergent inventory is on, then the card is created. `pay`, `take`, `key`,
  `ring`, and `this` alone do not mint (`item_not_material`). When the
  extractor returns no surviving changes, a sentence that names who picks up a
  multi-word object ("picks up the ancient iron key") becomes one inventory
  gain and follows this same apply path. A bare word still does not. A **loss** uses the same
  `inventory.<item_id>` with `new_value` false/0 when the id resolves; no mint
  on remove. A loss of a token that is not a catalog id still applies when
  that exact `inventory.<token>` key is already an attribute on the entity.
  That path writes the attribute and does not mint a card. `label`, `material`, and `alias.<word>` update that card.
  `alias.<word>` on a character or location in this session writes the
  spoken title on that person or place. `knowledge.alias` is routed onto
  the same `alias.<word>` key. `knowledge.*` that names a card is routed
  onto the card. Manual `/take` applies the same stack rules.
- `resources.<id>` sets an attached bar. The value is clamped into that bar's
  minimum and maximum. An unknown id is dropped (`resource_not_attached`); a
  non-numeric value is dropped (`resource_not_numeric`). `vitals.*` stays rejected.
  A severity is a range (`system_math.damage_tiers`, `engine/vitals_apply.py`). Python rolls inside it once and
  stores the result on the ledger row as `hp_rolled`; replay uses that number again.
  A `vitals_delta` with no severity still applies when the line states a damage
  or healing number for that character.
  Attaching a bar on a world mid-session fills missing current/max on the live
  roster and refreshes the HUD config on the next live sync; a new Deploy is not
  required.
- `technique.<catalog_id>.unlock` with true appends to `state.unlocked_techniques`
  when the id exists in `techniques_catalog` and `systems.techniques` is on.
  With false, Python removes the id from **unlocked_techniques** only (never
  `base_techniques` on the card; `technique_base_loadout` / `technique_not_unlocked`
  when revoke does not apply). Unknown ids are dropped (`technique_not_in_catalog`);
  technique **definitions** are never minted at runtime. `technique.<id>.level`
  remains SQLite progression overlay only.
- `condition_applied` / `condition_removed` are applied by `apply_status_to_character`
  and `remove_status_from_character`, so effects carry authored mechanics. An
  unauthored effect is dropped and reported in `unapplied_kinds`. Soft
  `status.condition` / `status.conditions` use the same `status_is_known` gate.
  `status.mood` and `status.emotional_state` are not stored (`mood_not_stored`).
  A spoken damage or healing number updates HP. Severity supplies the amount
  only when the line gives no number. Energy changes only when the character
  tracks energy. If the sheet has no HP stat and `vitals.hp` already exists,
  that attribute is the pool. Tone stays in the turn text. Inventory, location, vitals, and mechanical
  `status.condition` still apply. Extractor prompts in `engine/prompts/library.yaml`
  tell the model not to emit mood.
- `location.current` may be an authored catalog name **or** a short everyday *site*
  the catalog never listed (diner, sidewalk). Bathrooms, doors, booths, and hallways
  of the current site are dropped (`location_interior`), as are signposts and
  "on the way" landmarks. Habitable rooms (kitchen, bedroom, office, living room)
  apply and update the HUD; occupancy still treats sibling rooms as `same_site`
  under the parent. Python registers sites on
  `context["session_locations"]` and moves the live scene; it does not write
  `locations.json`. Occupancy still only injects catalogued occupants.
- `spawn_entity` is not an extractor type; a `cast` row is. Python injects it after a committed
  `location.current` when the turn names that person (`engine/presence/arrival.py`),
  and occupancy or `/spawn` may schedule `context["_turn_allowed_spawns"]`.
  A narrator `<present>` tag is the same spawn path for roster names the beat
  puts on site (`engine/presence/narrator_cast.py`). When a place commits,
  roster names already in the player line are attached the same way. Prose
  arrival alone without a place commit is not enough. Unresolved names are
  dropped (`entity_not_in_scene`); the play path does not mint entities.
  `despawn_entity` comes from a command, site travel, or a checked `cast` row.
  `combat_state` from the extractor is a boolean proposal; Python still owns
  sticky apply.

Narrator text is not a state channel for roster, inventory, location, or HP.
`[SYS_COMMAND]` and rogue `/damage` / `/heal` lines in narration are stripped
from display and never applied; combat HP uses Python `resolve_and_apply_combat_vitals`
before analyst, and player `/damage` `/heal` only in command mode. `<scene_update>` commits a catalog name or an acceptable session site. A bare
kind reuses the existing same-kind venue on player travel and narrator updates.
`<present>` and player-named roster attach spawn only resolved roster names.
Locked scenes, interiors, and waypoints are still refused.

The extractor prompt uses a compact type list plus a minimal anonymous shape
example; Python allowlists remain authoritative. Output shape stays
`{"changes":[...]}`. Inventory and spawn still need a catalog match; everyday
places do not.

The frontend polls `/api/session/live` when the analyst was deferred, because
those changes may arrive after narration is visible. `pending_analyst` is true only
when a deferred worker is busy **for the currently selected draft**
(`analyst_pending_for_live`), not a leftover queued stub and not an extract still
running for a take the player already left. A reloaded save does not spin the HUD. The play UI marks location as busy (spinner, previous label hidden) while a turn
is still generating *or* until the analyst gate clears. Inventory, status, and
relationships stay on last committed values and only dim while the worker runs.
The UI does not apply live roster/scene from the poll while the worker is still running (that was
how draft location leaked into the HUD). Polls start near model TTFT (~280ms)
instead of waiting 1.5s. Strict Mode skips that poll: the turn response already
includes committed extractions. Draft select applies the stored slot HUD immediately
and only polls if that take's own extract is still in flight.

## Off-pipeline: player reply suggestion

`POST /api/turn/suggest` (`engine/player_suggest.py`) asks the **narrator** routing
chain to fill the Chat composer as the player. It is not a turn stage:

- Snapshot under the session mutation lock (scene, present names, recent
  role-tagged history, pending narration, player voice strings), then **release**.
  Narrator hops stay omniscient over the scene; this hop does **not** share
  retrieval, secrets, or NPC internals. Python strips thought wrappers and
  “she thought” / internal-monologue glue from narrator prose first, so the
  suggester only sees what the player character could perceive (speech, visible
  action, environment).
- A second wand press on an unedited fill overwrites it with a new line. Each
  hop gets a fresh `seed` (Groq/OpenAI/Ollama honor it; Anthropic/Gemini ignore
  it). The first fill has no angle. Rerolls raise temperature, add a presence
  penalty where supported, rotate an angle (speech / action / thought / tactic),
  and pass every prior fill for this beat in `avoid`. Edited composer text is a
  rewrite draft. The hop does not auto-send. The open-play sitting
  (`scripts/open_play_sim.py`) calls this same prompt. Both that sitting and
  `POST /api/turn/suggest` put the bootstrap opening in the snapshot when that
  panel is on screen.
- LLM call happens unlocked so a suggestion cannot hold the live session.
  Provider exhaustion is returned as HTTP 429/503 with a short reason instead of
  a generic 502. The hop copies narrator routing and appends Groq when that
  provider is missing from the narrator chain, so a Gemini free-tier quota miss
  can still fill the composer.
- Returned text is untrusted composer draft only. Python never applies mechanics,
  history, or analyst from it. The player still sends `/api/turn`.
- Output is stripped of markdown fences, narrator-shaped JSON, name prefixes, and
  mechanical slash commands. Empty/failed hops return HTTP 502.
- Continue-scene remains a separate RegularTurn control; suggest does not auto-send.

Primary code: `api/routers/play.py` (`/turn/suggest`), `engine/player_suggest.py`.

## Model routing

`engine/llm_router/` supports:

- Task-specific chains.
- Provider/model fallback.
- Sync and streaming requests.
- Per-provider cooldowns. A local server is never skipped for being unreachable, so a
  retry works as soon as the player restarts it.
- An error, not a blank prompt, when a model's window cannot hold any of the story.
- Provider streams read off the event loop (`engine/providers/stream_lines.py`). The two
  local providers use `post_local` there, which hangs up as soon as the turn is stopped.
- Capability tiers.
- Structured narration helpers.
- Diagnostics and route reporting.

Provider adapters:

- `engine/engine_anthropic.py`
- `engine/engine_openai.py`
- `engine/engine_gemini.py`
- `engine/engine_groq.py`
- `engine/engine_local.py` for Ollama
- `engine/providers/local_openai.py` for a loopback OpenAI-compatible server (LM Studio, KoboldCpp `/v1`, or a saved loopback URL)
- `engine/engine_openai_compat.py`

The router uses direct HTTP/provider adapters rather than official OpenAI or Anthropic
SDK dependencies. This reduces SDK coupling but makes capability parity, schema
translation, usage accounting, and API evolution the project's responsibility.

`routing_mode` (`cloud` | `local`) is a live overlay in `model_config`, not a rewrite
of saved task chains. Local mode routes every pipeline task through Ollama
(`llama3.1:8b` narrator/analyst, `llama3.2:3b` utility, `nomic-embed-text` embeddings)
and ignores cloud keys until switched off. Settings still edit the stored cloud chain.
Toggle: Settings → Models → Local mode (`POST /api/settings/models/routing-mode`).
Ollama `num_ctx` is computed per request from the packed prompt (`engine/model_context.py`):
8k, or 16k and more for longer prompts, and less only for a model that takes less. When a machine smoke
test has recorded a loaded context for that model, the prompt budget and
`num_ctx` are capped to the length the recall check survived. LM Studio and
Kobold fix context in their own UI, so the cap comes from that record rather
than a per-request `num_ctx`.

### Required routing contract

A fallback is valid only if it satisfies the same stage contract:

- Strict schema/tool capability.
- Context limit.
- Streaming behavior.
- Required quality/eval threshold.
- Privacy/locality policy.
- Token and finish-reason accounting.

Provider name or “OpenAI-compatible” is not enough. A local hop is admitted from a
per-model record written by the loopback probe and the machine smoke test:
schema mode, streaming, and the context length the recall check survived.
Catalog certification (`certified_structured` on a tier) is a separate offline
flag. It does not replace that record. Ollama, LM Studio, and KoboldCpp `/v1`
share this rule. A native Kobold generate adapter is not built while `/v1/models`
answers. The desktop build does not contain Ollama, KoboldCpp, or a GGUF. Both runtimes are fetched into the data directory when the person asks, and chat weights stay a second download. Maintain the record by model revision and verify it with conformance tests.

## Retrieval lanes

### NCE lore

`engine/nce/` compiles lore into FTS, detects activation, expands related entries,
applies decay/gravity/session overrides, and packs the result to a budget. NCE is
world lore retrieval, not episodic play memory.

A **pin** (`context["important"]`, `<pinned_memory>`) is a player snapshot of one
chat line, capped at eight. It is not a hard rule and not an NCE constant: hard
rules block or force a beat, constants are authored lore that skips the keyword
lottery. Episodic retrieval runs two windows on the same witness filter: the
current line fills the budget first, and the last narration only fills leftover
slots, one row per turn. A character lorebook (`source=lorebook:{character_key}`)
is eligible when that person is on the live roster or the player line hits one of
its keys. Another person's presence does not open the book. World entries stay
world-scoped. The roster name list is not part of the NCE scan buffer.

The keywords decide which lore is in: every entry whose key was named is a direct hit,
in any alphabet, and one named in the player's own line comes first. BM25 only ranks
them, newest text first. It must not filter, because it reads the first 64 words of the
question and cannot split Japanese or see a two-letter name. Keys of up to three letters
match whole words only ("Bo" is in "about").

### Techniques

`engine/technique_retrieval.py` uses deterministic FTS/BM25 over the technique **catalog**
(id, display name, tags, description, cost, requirements, mechanics keywords) plus
permission filters. Retrieved prompt lines are formatted from those fields. Legacy
`ROOT.` / `MECHANISM:` markup is stripped and is not a runtime contract. Python
`mechanics` remain the authority for energy, cooldown, and status application.

The same FTS also indexes world items and library statuses for Lane R mention search.
Character technique grants are seeded onto the memory graph (`techniques.base`) at
world bootstrap the same way inventory is. Authored catalogs stay filesystem truth;
the graph does not duplicate the full technique/item libraries.

### Episodic memory

Live `/api/turn` calls `commit_pending_turn_to_history` before the next
`TurnPipeline.run`. That is when the previous beat enters the narrator's raw
`<history>` window. The episodic search row is written earlier, when the
narration is accepted (`commit_episodic_for_pending_turn` after
`set_pending_turn`). A regenerate replaces that row by turn number. The vector
embed is queued at the same moment. A narrator reply that arrived through a
fallback provider is still the kept beat: it enters `<history>` and gets an
episodic row. Only an unusable narrator reply (provider error text) stays out
of episodic search. Episodic search is what was said. The
now-read is what is true: place, the time-of-day band, bags, and relationships win over a
retrieved sentence that states a dating, friend, or enemy bond the ledger
does not hold, or arrives at another place. Quote scrub can still drop a
retrieved weekday that fights the chrono state. The `<now>` line is the band
only. It does not tell the model to avoid naming a time. That scrub
is prompt-only. The stored quote is left as written.

`engine/memory/retrieval.py` (public barrel over fuse/BM25/semantic/witness/graph/prompt
siblings) always runs event BM25 (FTS5) and semantic search
(`sqlite-vec` in the same SQLite file; no external vector database), then ranks the
union with reciprocal rank fusion (RRF). The full memory map — history, ledger, quotes, the CPU embedder, and the
three-turn gift case — is in
[`EPISODIC_RETRIEVAL.md`](EPISODIC_RETRIEVAL.md). Graph relation chains may append leftover
slots when `include_graph=True`; the live narrator path keeps graph off because
authoritative relations are injected separately. Session, witness, recency, and
memory-isolation constraints still apply on the relevant paths.

ESE is not episodic retrieval. It applies analyst-extracted state and writes the
ledger; the narrator does not query ESE for memory.

**Session itinerary** (`context["session_itinerary"]`, persisted in the save document)
is authoritative queued travel, **written only by the Analyst** (`itinerary`:
`set_stops`, `complete_stop`, `clear`). The narrator does **not** receive
`<session_itinerary>` or hard-coded “answer with the next stop” rules; it follows
`<history>`, `<now>`, and live prose. Analyst ingest still includes an
`Itinerary:` line in `<canonical_frame>` so plans can be updated when dialogue
cancels or retcons them. Scene moves via `commit_scene_move` do **not** auto-complete
itinerary stops — use Analyst `complete_stop` when a stop is actually finished.

Set `memory_retrieval_mode: legacy_fill` (world config or token economy) to restore
BM25-first fill. Retrieved episodic text remains untrusted prompt data. Each hit is
pasted **raw** up to `episodic_snippet_max_chars` from the Models token budget (default
1600), not a paraphrase or rolling summary.

`<memory_context>` may open with `[FACTS]` before `[EPISODIC]`. A spoken
off-scene name adds a short packet from that person's Studio card:
appearance, personality, background, and their own public relationship
rows (at most six). People in the room also contribute their public note
about that person. Other cards that merely mention them stay out. A live
ledger line for the same pair replaces the card line. Secrets stay out.
At most two named people are packed per turn. Fact lines are not fused
into the turn RRF and do not become simulation truth. World lore still
arrives only when its own key matches.

**Off-screen beats.** A check runs every `offscreen_every_turns` player turns
(default 12, set in Look → Atmosphere, kept between 1 and 100). The gap is
there because a beat on every meeting feels like too much is happening.
`session_prefs.offscreen_enabled` (default on) skips the place roll and the
model call. The prose call is the `world_event` task, not the narrator: a
cheap chain, default temperature 1.1, and the player picks the model and
temperature under Settings → Models → Off-screen beats. The call does not
override that temperature.
On that turn, each person who is not in the room steps along the place
tree: they may stay, enter a room of their site, or go to the parent site.
They do not jump to another root site. A pair who land on the same site,
including a parent room and a child room of that site, and not the
player's site, may store one beat when a relation kind is
present, when one of them is hurt or worn out, or when one of them has a
live status (`status_effects` or `conditions`). Relation kinds are separate:
hate, enemy, rival, fear, ex, spouse, lover, family, mentor, friend, ally,
trust, fond, crush, and debt, plus a generic hostile or close valence when
no kind word matched. The lead kind is always included.
Each further fulfilled condition must clear a higher roll (0.25, then 0.50,
then 0.75, then 0.90), so four conditions usually leave two or three facts.
A failed step stores nothing and does not call the model. The model is then
given those facts as guidelines and writes one or two sentences about what
the two people did. It must name them and the place, and it may not invent
a relationship, a wound, or another person. A reply that only repeats the
facts, adds someone else, or leaves them unnamed is dropped, and the
fallback script is stored instead. Hate's fallback is an argument. Enemies
still fight in that script, and rivals still compete. A card relationship
with a strength of at least 0.35 can open a beat when the save has no row
for that pair. The predicate words choose the kind. A short label, a clipped note, and the
strength go to the model as color. Strength of at least 0.6 on a hostile kind
is hostile heat and can be a clash. A lower strength cools that label, and the
fallback then does not store a fight. A positive valence warms it. A negative
valence on a kind that is not hostile can sour it. The note cannot authorize a
beat, and the beat does not write the row. A later analyst proposal can replace
the label. Python stores that word and retires the other session predicates
for the same directed pair. A hostile label may become neutral only when its
strength is below the player's line, `session_prefs.relation_neutral_below`
(default 0.35, Look → Atmosphere). Any other existing tie may take the word the analyst
proposes, such as crush becoming lover. The card file is not edited. Once a
session row exists for the pair, that row is the relationship the narrator
and the beat read, and the card triple for that pair stays hidden. A promise
or a held item does not replace the pair. Other card lore cannot authorize a beat.
The row is `events.type = world_event`, `is_milestone` false, witnesses the
people who were there. The sentence is not appended to `history` or the event
log. Someone told later is added to `witnesses_json`. The narrator sees at
most two of those sentences under `[WITNESSED]` inside `<memory_context>`,
and only when a witness is on stage. Each line names which person on stage
may tell it. The same pair cannot fire again for eight turns, and the next
check still waits out the player's gap. `_offscreen_checked_turn` is
checkpointed with the turn. Character DM, combat, and slash commands do not
run it. Hit points and relation rows are not changed by the beat. The rolled
place is written to `location.current` for the people who stepped.

**Storylines.** `move_storylines` runs next to the goal moves: behind a finished turn, and
before a reply when story time has passed. A reply waits for a pass that is already running.
Python decides which storylines are due (`storylines.days`), rolls worse, hold or ease, and
adds the pull: goal moves of the people in `who` and `against`, and what scenes did to it
(`lean`). At most one `world_event` model call per pass writes one sentence of what happened
(`did`) and one of what can be noticed (`signs`). The call also gets the memory notes of what
the people involved did in front of the player since the last move, with the player as
"somebody". Texts that lose a named character are
dropped, and the author's own stage text or a plain sentence is used. A new storyline is
seeded from broken promises, rival factions or secrets, at most `storylines.most` at once.
The narrator gets `[STORYLINES]` in `<memory_context>`: signs near the scene, signs from
elsewhere as something heard while they are fresh, and `about` only for people on stage who
are part of it. The analyst can report `storyline` changes (worse, better, settled) with a
quote. Models shorten and join quotes, so Python asks for the words, not the exact sentence:
most of them must be in the narration, and more of them there than in the player's own line.

**Short-term continuity (no session brief):** The narrator’s recent beats are the raw
`<history>` block (player + narrator rows). `max_his_size = history_turns × 2` is a
**compact trigger**, not a per-turn clip. Rows append until the list goes over that
cap; then `compact_live_history` drops about half the oldest rows in one epoch and
appends again. That keeps a byte-prefix cache (DeepSeek and other concat providers)
from breaking every turn. Dropped beats are not LLM-summarized; episodic RRF still
adds older turns as capped raw excerpts. Caps come from Models settings;
`engine/model_context.py` only **clamps down** on small context windows (≤8192).
There is no rolling session brief, summarizer lane in the narrator prompt, or Analyst
turn-picker that scans the full campaign log—offline FTS/vector pointer lookup stays
the discovery path for older beats. Plain-language note:
[`NARRATOR_HISTORY_PREFIX.md`](NARRATOR_HISTORY_PREFIX.md).

Do not replace FTS with vectors. Exact names, IDs, item terms, and chronology still
benefit from lexical retrieval. A later comparison can add a bounded reranker on top
of RRF if labeled fixtures plateau.

### Session recall

When injectable episodic retrieval is empty and the visible history tail is short
(fewer than three beats), `search_session_turns`
(`engine/session_store.py`) runs a cheap FTS5 OR over distinctive tokens of the
**current player/NPC line only** — not scene, roster, or live history, which are
already in the narrator prompt. Hits whose `turn_no` falls inside the visible
history window, or whose snippet is the current player line, are dropped so Recalled
does not echo what the model already has. If FTS returns nothing, a LIKE fallback
runs only on a token of length ≥ 5; short pronouns (`You`, `The`) must not match
every prior turn. This is not ESE and not an LLM search. Empty recall is preferred
to stuffing already-in-context details.

**Single-source narrator context (assembly):**

- **Voice:** World `<world_narrator_orders>` owns tone and density. Each NPC keeps
  one `speech_style` line on the profile. Card `mes_example` / `example_dialogue`
  inject via `<voice_reference>` (not inside per-NPC profile blocks): always on
  for Character DM; gated in world Play for addressed, planned, recent, or
  unheard NPCs.
- **Few-shot:** The narrator does not take a world `examples.json` pair. The tagged
  output contract teaches the wire shape. Character voice comes from `speech_style`
  and `<voice_reference>`.
- **Entity state:** On social DPR (non-combat), block `[2]` drops `status.*` and per-entity
  Voice verbosity lines already covered by profiles / voice reference; combat and dramatic
  turns keep the full block.
- **Memory vs history:** Episodic injectable turns must not repeat turn numbers already
  in `<history>`; if nothing remains, `<memory_context>` is omitted.
- **Relations:** Off-scene relation memos are capped; in-scene edges stay in
  `<scene_social_map>` with a character budget. Empty maps and empty off-scene
  blocks are omitted rather than filled with “infer hostility” text.
  `relations.visibility` gates both blocks: `public` is world knowledge,
  `acknowledged` is the two endpoints, and `secret` is the subject only. A
  non-public edge is left out of the shared narrator and planner prompts unless
  the session player is in that audience.
- **Turn frame:** Social turns use a compact directive tail; combat / intent / regen /
  continuation keep the full rule set. `<now>` Open agendas list only the scene roster.
- **Dynamic inject:** Default `<prose_markers>` are omitted. Shipped style is
  omitted when world orders exist. Planner `<social_map>` and its honor line
  inject only when edges exist. Empty `<canon>` (no authored world rules) is
  omitted. Card `example_dialogue` dict rows render as cadence lines
  (`[Name] words`), never a Python repr. Turn-frame no longer prints
  `rp_style=` or `[DIRECTIVE: RESOLVE STATE]`.
- **NCE:** When NCE `world_block` replaces baseline world prose, redundant
  `<immediate_lore>` prefixes are skipped.

### Referenced entities

`engine/referenced_entities.py` detects relevant off-scene names and injects bounded
blurbs. Prompt constraints forbid these entities from acting or speaking.

## Prompt budget and caching

The waterfall allocator measures scene, current action, NPC decisions, and bounded
history, then allocates selected retrieval lane budgets. Because profiles,
deterministic state, relations, history, voice references, and directives are appended
after allocation, `build_prompt` applies a second and authoritative guard to the complete
assembled narrator **user** message.

Packing is fitted to each **task's primary route** (`engine/model_context.py`), not
the tightest model on a fallback chain. Small windows keep every lane (intent,
analyst, memory, NCE, Lane R) and take a smaller *share* of the same blocks: compact
YAML system prompt, fewer history turns, lower `memory_top_k` / dialogue / waterfall
totals, and a user-message ceiling that leaves room for system + completion. Intent
psychology and analyst examples shrink the same way. Caps never
go to zero to “save context.” There are no off/moderate/aggressive prompt presets;
legacy `system_runtime.token_economy` preset strings are ignored. Large API windows
honor the saved Models token budget (`history_turns`, `prompt_total_max_chars`,
`waterfall_tier1_history_chars`, `episodic_snippet_max_chars`); packing only shrinks
those caps when the primary model window is ≤8192. Stored budgets that still hold all four
0.9 defaults for total, history, lore and memory take the current defaults
(`load_budget_config`); a budget with any other number stays as saved.

Ollama `num_ctx` is requested per call from packed prompt size: at least 8k,
because a new size makes Ollama load the model again, then in larger steps, and never more
than the model’s usable window.

`engine.prompt_budget.hard_cap_prompt` enforces that fitted `prompt_total_max_chars` as a
ceiling
on the assembled narrator **user** message. The system prompt is a separate request
field and is not counted. When truncation is required, the cap cuts on block
boundaries so tags stay balanced. `<turn_frame>` is kept intact;
`<now>`, `<offscene_relations>`, `<active_entities>`, and `<logic_constraints>`
outrank `<history>`. Before that cut, `join_and_cap_prompt` renders `<memory_context>`
again in a smaller size, so that old scenes give way to the running one: up to 60% of the
room left goes to `<history>`, the rest to memory. The ceiling used here
(`narrator_prompt_room`) reserves the same reply size as the final per-model check
(`fit_prompt_for_hop`). Diagnostics under `prompt_budget` report original/final lengths,
omitted characters, estimated final tokens, truncation strategy, and reason.

After `hard_cap_prompt`, `build_prompt` splits the narrator **user** message at
`<history>` (or at `<turn_frame>` when that block is absent). The **stable prefix**
is the head: relations, secrets, cast, logic constraints, and pins.
The **volatile tail** is `<history>`, `<canon>` (picked anew each turn; ahead of
the history it broke the byte prefix on four turns out of five), `<live_roster>` (HP, combat flags, scene
stance), `<now>`, per-turn retrieval (referenced
entities, memory, recall, immediate lore, story objects, the starting-scenario
oil while still active, style steering), and `<turn_frame>` (regen nonce,
avoid-draft lines, current user action). Live `<history>` is append-only until an epoch compact
(`compact_live_history`); a byte-prefix cache can reuse the earlier transcript
between those drops. Anthropic and Gemini still cache only the world head
because those caches are whole blocks and the newest turn always changes the
tail. See [`NARRATOR_HISTORY_PREFIX.md`](NARRATOR_HISTORY_PREFIX.md).
Live roster after history keeps a fight from invalidating that growing prefix.
The assembled string returned to callers is unchanged
(`stable + volatile`). Parts are stored on `context["_narrator_prompt_parts"]` for
the router.

On `task=narrator` and `task=analyst`, `engine/llm_router` re-splits after
`fit_prompt_for_hop`, then
passes `prompt_stable` / `prompt_volatile` to providers when
`token_economy.enable_prefix_cache` is true (default). Narrator splits at
`<history>` / `<turn_frame>`. Analyst splits at `Message:` so types, keys,
catalogs, and Known Schema stay a reusable prefix; frame, history, episodic,
current turn, and per-turn hints stay volatile. Non-material social turns omit
`<analyst_episodic>` to keep that tail smaller. **Regenerate** freezes
simulation via `pre_context`, so stable prefix matches across regens; **seed**,
temperature, and penalties still change completions. Prefix cache is not semantic
response reuse.

| Provider | Behavior |
|----------|----------|
| **Gemini** | `CachedContent` for system + stable user text; generate with volatile only. Skips when stable est. tokens &lt; ~2048 or when few_shot is set. |
| **Anthropic** | Ephemeral `cache_control` on system and stable user block; volatile user block uncached. |
| **OpenAI / compat** | Stable+volatile order in one user message (prefix-cache friendly); `cache_read_tokens` in status when exposed. |
| **DeepSeek** | Same concat order. No `cache_control` — disk prefix units are automatic. Empty system messages are omitted so the prefix stays aligned. Thinking stays off for narrator and analyst. |
| **Groq / Ollama** | Concat only; extra kwargs ignored. |

Telemetry: provider `status` JSON (`cache_creation_tokens`, `cache_read_tokens`,
`cached_content_tokens`, `prefix_cache_skipped`, …) merges into turn
`diagnostics.cache_telemetry`.

Remaining improvements:

- Track time-to-first-token alongside cache tokens.
- Version system prompts, schemas, and examples (fingerprint already includes prompt library mtime).

Prompt caching across OpenAI, Anthropic, Gemini, and local vLLM-style runtimes depends
on stable prefixes. Keep stable instructions, schemas, tools, and examples first;
place state, retrieval, timestamps, request IDs, and user action last.

### Stateless LLM calls vs simulation memory

Play routing (`engine/llm_router`, provider modules such as `engine/engine_gemini.py`)
sends **one fresh completion per stage** with a compiled **system** string plus a single
**user** blob (`build_prompt` in `engine/context/prompt_assemble.py`). That blob embeds
`<history>` as tagged text; it is not a provider-native multi-turn `messages[]` thread
that grows automatically with each API call.

Implications:

- A large provider context window is **headroom for one request**, not automatic recall.
  The engine still caps the assembled narrator user message (~24k chars on large routes)
  and keeps rolling history, episodic RRF, and dynamic state in competition for that
  budget (`engine/model_context.py`, `engine/prompt_budget.py`).
- **Prefix / context caching** (Gemini cached content, Anthropic prompt cache, OpenAI
  prefix cache) reduces cost and latency for **identical stable prefixes**; it does not
  inject facts the pipeline did not assemble.
- **OpenAI Responses / Conversations** (`previous_response_id`, server-stored items) can
  shift transcript management to OpenAI only; this project’s multi-vendor fallback chains
  stay **client-assembled** so simulation truth remains in Python/SQLite, not vendor
  conversation storage.

Durable play facts (scene, inventory, relations, **session itinerary**) belong in
deterministic state and Analyst apply (`engine/ese_apply.py`). Episodic retrieval remains
untrusted hint text, not authority over itinerary or location.

## Structured output assessment

The project is directionally current: major providers now support schema-constrained
output, and ElephantTavern already has a central narrator schema, local validation,
repair, and provider capability tiers.

The structured-output guarantee for a streaming call is the *weakest* tier among the
providers that call can actually reach, not the primary's. `stream_structured_narration`
resolves it through `_reachable_tier`, which walks the routing chain, drops providers the
router would skip, and reduces the rest with `capabilities.weakest_tier`. Without this,
a Groq-primary chain with an Anthropic fallback would point an incremental JSON parser at
a provider that emits prose. Any provider on the incremental path must also forward the
caller's schema in its `ask_stream`, the way the synchronous path does.

Gaps to audit:

- Local validation is weaker than the provider schema in places.
- Marker IDs are not proven unique or one-to-one with dialogue rows.
- Unknown fields and semantic state constraints need strict local validation.

JSON-schema validity proves syntax, not domain correctness. Entity existence,
permissions, stale state revision, allowed transitions, and causal consistency remain
Python responsibilities.

## Referee assessment

**No pre-narration referee LLM.** Play uses Python gates only before narration:

**Deterministic, in Python.** Technique permission, requirements, cooldown, and energy
(`_stage_combat_math`). `code_referee.py` blocks characters who cannot act; honours
`systems.rules_validation`; renders via `_build_rule_blocked_turn`.

**Hard rules, code gate + narrator.** Trigger vocabulary (`rule_compiler.py`) narrows
which rules are salient. When triggers match and `evaluate_triggered_hard_rules` can
prove a violation (today: site-scoped named-technique forbids), the turn blocks before
narration with `INVALID_RULE` and charge rollback. Unproven triggered rules still
inject into the narrator prompt; analyst remains the durable backstop.

Rule compile at authoring defaults to **lexical triggers**; pass `use_model=True` to
`compile_rule_text` when synonym expansion is desired.

The three rule layers in play today:

- Authored `world.json` prose: narrator baseline, not a retrieval hit.
- Deterministic Python: technique gates, `code_referee` (cannot-act), and coded hard-rule
  patterns after combat math.
- Optional hard rules from `hard_rules.json` and Rules API rows: compiled triggers;
  pre-narration block when the code matcher applies; otherwise narrator + analyst.

Do not make every social turn expensive merely to compensate for an imprecise gate.
Instead, run cheap deterministic relevance checks on hard-rule triggers.

**Chrono commits.** Band advance and explicit skip commits go through
`commit_chrono_advance` (`engine/chrono/commit.py`), including pressure reset and
SQLite clock sync. Analyst skips enter via `commit_time_skip_from_analyst`;
estimated skips enter via `commit_time_skip_via_plan`. Per-turn `advance_chrono`
ticks remain separate.

## Analyst and state quality

Strengths:

- Separate post-narration extraction role.
- Scene-scoped entity resolution.
- Witness and DM isolation.
- Attribute allowlists and confidence thresholds.
- Validation and ESE audit records.
- Ghost-command reconciliation avoids selected duplicate vitals application.

The analyst fast gate is functional but opt-in. `systems.analyst_fast_path` defaults to
false in every play profile and existing save, so social and non-combat turns extract
every narrated beat. When explicitly enabled, speech-only social turns
(`social_take` is `none`, no material signal) skip (`social_take_speech`).
The older `_is_fast_path_eligible` word-count heuristic is not a gate.
The master `systems.analyst` toggle remains authoritative.
`systems.analyst_strict` keeps the analyst on, turns the opt-in skip off, and
runs the extractor inline before the turn unlocks.

Risks:

- Deferred persistence happens before stale-snapshot rejection.
- The extraction, state writes, ledger, and live merge are not one atomic transition.
- Narration is a lossy source for authoritative mechanics; deterministic preflight
  outcomes should not need to be re-extracted by an LLM.

Long-term, the narrator should describe a committed deterministic outcome. The
analyst should remain for genuinely semantic discoveries, relationships, and lore,
not reconstruct mechanics already known to Python.

That shrink is already partly done: item grants, status effects, technique costs,
scene occupancy (including arrivals), clock skips, and sticky combat mode are Python
decisions. The extractor focuses on interpretation — relations, knowledge,
agenda, lore — plus residual vitals. Leaving a site drops non-travelers in occupancy;
same-site exit prose does not despawn unless the analyst can quote it.

## Observability

Current diagnostics capture:

- System toggles and chat mode.
- Stage timings.
- Routes and provider fallbacks.
- Raw prompts/responses.
- Retrieval plans and selected context.
- Token counts.
- Parsed documents and analyst output.
- Occupancy outcome (`diagnostics.encounter`) and refused NPC technique uses
  (`diagnostics.npc_technique_rejections`).

This is strong debugging infrastructure but raw content is written to disk and printed
by default. Private roleplay, OOC instructions, and world content need explicit
retention and redaction policy.

Target one trace per immutable turn ID with child spans for:

- Context assembly.
- Each retrieval lane.
- Every model attempt.
- Structured parsing/repair.
- Domain validation.
- State commit.
- Narration stream.
- Deferred work.

Use an internal telemetry adapter; OpenTelemetry GenAI conventions are useful but
still evolving.

## AI evaluation requirements

Do not evaluate only prose preference. Maintain versioned, representative fixtures
for:

- Referee hard-rule relevance and verdict accuracy.
- NPC intent legality and epistemic isolation.
- Narrator schema and semantic consistency.
- Analyst precision/recall per operation type.
- Retrieval Recall@K, MRR/nDCG, metadata isolation, and grounding.
- Prompt-injection resistance in lore, memories, cards, and imported worlds.
- Provider capability conformance and fallback parity.
- Full turn durability and idempotency.

Offline CI fixtures (no live LLM, no live embeddings) live in
`tests/gauntlets/`: nDCG@5 and competing-secrets (real FTS + stubbed semantic
ranks), witness / session / Character DM isolation, prompt-injection
neutralization inside `<memory_context>`, dual-charge referee restore,
occupancy retry, spawn allowlist, HP authority vs ghost `/damage`, multi-actor
techniques, authored-secret retrieval firewall, rewind vs deferred analyst,
and turn idempotency. Adversarial ranking fixtures (BM25 saturation, semantic
distractors, milestone collapse, `current_turn` cap, poisoned witness pool,
branch lineage through `retrieve_memory_context`) live in
`tests/gauntlets/test_retrieval_adversarial.py`. `tests/test_memory_hard_eval.py`
remains the optional live-embedder gauntlet.

Track at least:

- Schema-valid and domain-valid rates.
- Repair, refusal, truncation, and fallback rates.
- Unsupported-claim and contradiction rates.
- Retrieval recall and witness/scope violations.
- p50/p95 latency and time-to-first-token.
- Input/output/cache tokens and cost per completed turn.
- State divergence after reload, rewind, and branch.

Model, prompt, schema, retrieval, and tool changes must rerun their stage-specific eval
gates before becoming defaults.

## Security boundary

Treat player input, imported cards/worlds, retrieved lore, episodic memories, tool
results, and model output as untrusted data. RAG does not prevent indirect prompt
injection.

- Keep retrieved data in clearly delimited data sections.
- Never grant models direct SQL/filesystem mutation.
- Validate every proposed operation independently.
- Record provenance, scope, revision, and trust for durable memory.
- Do not promote model-generated summaries into facts without policy.
- Authored secret bodies go only to NPC intent for matching audiences (and to the
  narrator only when the player or `"world"` is an audience). Do not put them in
  NCE, episodic retrieval, Analyst extractor catalogs, or Character Detail unless
  the player is an audience. Do not persist or send assembled intent/narrator
  prompts to the play client.
- Keep local services loopback-bound by default.
