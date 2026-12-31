# Memory system

How ElephantTavern remembers a campaign: what is truth, what is only a quote,
how the two search eyes work, and where a fact like “this gift is that
necklace, and it is gold now” actually has to live.

This is the thinking map. Store and lane contract:
[`NARRATIVE_MEMORY_DESIGN.md`](NARRATIVE_MEMORY_DESIGN.md). Storage topology:
[`DATABASE_AND_STATE.md`](DATABASE_AND_STATE.md). Prompt wiring:
[`AI_INTERACTIONS.md`](AI_INTERACTIONS.md) (episodic section).

Live code: `engine/memory/` (barrel `engine/memory_store.py`),
`engine/memory/retrieval.py` (barrel over `retrieval_bm25`,
`retrieval_semantic`, `retrieval_fuse`, `retrieval_witness`,
`retrieval_graph`, `retrieval_prompt`, `mentions`, `entity_aliases`), `engine/embedding.py`,
`engine/embedding_bundled.py`, `engine/ese/`, `engine/analyst/`,
`engine/inventory.py`, `engine/context/prompts/assemble.py`.

Keyword search uses the FTS5 index. It holds a whole Japanese, Chinese or Thai sentence as
one word, so a question in such a script goes through `retrieval_unspaced` instead: it reads
the scenes in scope and ranks them by the pairs of characters they share with the question.

## What “remember” means here

The story model does not hold the campaign. Each turn it sees a **prompt**.
Memory is whatever we managed to put in that prompt before the first token.

Four different things get called memory. They are not the same:

| Layer | What it holds | Who writes it | How the narrator sees it |
|-------|---------------|---------------|--------------------------|
| **History** | The last few beats, raw | Play, when a turn is committed | `<history>` every turn |
| **Ledger** | Facts: inventory, relations, knowledge, clocks, secrets | Analyst proposes; Python validates and applies | State blocks (inventory, relations, attributes) |
| **Episodic quotes** | Older turn wording | Narration accept writes the row; a background thread embeds it | `<memory_context>`, one verbatim quote per hit, cap ~1,600 chars |
| **Catalogs** | Authored items, techniques, lore, cards | Studio / JSON | Mention search (Lane M / Lane R / NCE), not the live save |

Only the ledger is simulation truth. History and quotes are text. Catalogs
are the authored baseline. Embeddings, FTS rows, summaries, and the UI are
derived. They must never become the campaign.

There is **no rolling session brief** and no summarizer that rewrites the
plot into a paragraph the narrator trusts. Older beats appear only if a
search hits them, and then as the original words.

## Authority

| Kind | Where | Role |
|------|-------|------|
| Authored baseline | `worlds/`, `library/` JSON | Pack. Not the live save. |
| Live turn | `GAME_SESSION["context"]` | Immediate inventory, scene, cooldowns during a turn. |
| Canonical session | `save_sessions` + integer memory session | Durable playthrough. Load / rewind / branch restore this. |
| Canonical events | `events`, ESE ops, versioned attributes and relations | Ordered memory and applied facts. |
| Derived search | `events_fts`, `event_vec`, `event_mentions`, `turns_fts` | Rebuildable. Never authoritative. |

Two ids: `memory_session_id` (string, saves and API) and `memory_event_id`
(integer, event tables). `engine/memory/identity.py` converts. Character DM
uses the same engine on a **private** session. `memory_isolated` is a
cross-world leak firewall, not a memory off switch.

One process, one live session (`api/state.py`). Not multi-user safe.

## What a turn writes

```mermaid
flowchart TD
  ACC["Narration accepted"] --> EV["events type=turn<br/>plus FTS and mention rows"]
  EV --> Q["Daemon thread after commit:<br/>embed into event_vec"]
  ACC --> AN["Deferred Analyst<br/>on a snapshot"]
  AN --> ESE["Python validates<br/>and applies ESE"]
  ESE --> LED["Ledger: inventory, knowledge,<br/>relations, secrets, clock"]
  NEXT["Next /api/turn"] --> HIST["Previous beat enters<br/>raw history window"]
```

- The **quote** is written when narration is accepted
  (`commit_episodic_for_pending_turn`). A regenerate replaces that row by
  turn number.
- The **vector** is queued after the write commits
  (`engine/ese/persist.py`). It must not run inside the transaction: a
  rollback would leave a dangling vector. The next token does not wait on it.
- The **ledger** is the Analyst, later. Extract is optional, deferred, and
  capped (a few attribute changes, a couple of relations). Python rejects
  keys that are not allowed. The narrator does not write the ledger.
- **History** is the previous beat, committed before the next
  `TurnPipeline.run`. It is the raw live list, append-only until
  `max_his_size` (`history_turns × 2` rows) forces one epoch compact.
  Not the whole campaign. See
  [`NARRATOR_HISTORY_PREFIX.md`](NARRATOR_HISTORY_PREFIX.md).

Milestones (`events.type='milestone'`) are short ranking documents for
keyword search. Injection joins back to the **turn** quote. Milestone prose
is never pasted as the memory.

## What a later turn reads

The narrator prompt is assembled in `engine/context/prompts/assemble.py`.
For an old beat, the model can be fed it in only these ways:

1. It is still inside `<history>` (recent).
2. It is on the **ledger**, so a state block names it every turn
   (inventory line, relation memo, `knowledge.*`).
3. Episodic search returns it as a **quote** in `<memory_context>`.
4. Session-recall FTS fills a gap when episodic hits are empty
   (`search_session_turns`). The query is the current player line. Hits
   already inside `<history>` are dropped. Empty is preferred to echoing
   what is already on screen.
5. A spoken off-scene name adds a short packet under `[FACTS]`
   (`engine/memory/campaign_facts.py`): appearance, personality, background,
   and that person's own public relationship rows. People in the room also
   contribute their public note about them. A ledger edge for the same pair
   replaces the card line. Secret edges stay out. The lines are rebuilt
   each turn and are not a second ledger. World lore stays on its own key
   match.

Graph relation chains exist (`retrieval_graph.py`) and can fill leftover
slots when `include_graph=True`. The live narrator path keeps that **off**,
because relations are already injected as their own block.

Episodic hits that repeat a turn already in `<history>` are dropped, in each lane
and before the cut, so they cannot use up the slots. "In `<history>`" means what
was really sent: `_history_beats_sent` records a transcript trimmed to fit. Fact
lines are not history, so a card or lore hit still fills `<memory_context>`
when every quote was already on screen. If neither lane has a line, the
block is omitted. Witness / scene-public filters still apply to quotes
(`event_is_scene_public`: a scene is recallable whenever everyone now on stage was
there, even if a bystander has left; otherwise every witness must still be present;
multi-person plants stay injectable after the cast grows; solo asides stay private
when extras are on stage). Two exceptions (`_player_remembers`): scenes the player
shared with somebody who is still here, whoever else has arrived or left
(`event_shared_with_present`), and scenes shared with somebody who is away, when
the player's line names them (`event_shared_with_absent`). Beats told in confidence
get neither. Every quote somebody on stage missed is marked `(<name> not present
and has not heard this)`, and one told in confidence says so (`told_in_confidence`). The token budget can drop the block even after a hit
(`rag_min_score`, `episodic_snippet_max_chars`, memory share of the pack).
When the memory share is tight, settled facts take at most 35% of it, quotes are
shortened evenly down to 300 chars, and only then the least relevant scene goes
(`assemble_memory.py`). Scenes found by words and by meaning alternate in rank, so
neither kind is dropped first.

**Narrator recall embeds the subject, not the previous scene.** The
subject query is the player line plus who it is about: a name written in
the line, or, when the line only says he / she / they, the off-scene
roster names the previous beat already used. A name the player already
used in part is not completed: "my mare, Ren? Ren Carver" finds what Ren
said, not the mare. The current window embeds
that short string (`semantic_query`) and may still keyword-search the
clipped previous narration for an exact token. The recent window stays
keyword-only. The lookup uses the local CPU embedder (bundled Nomic ONNX
when that file is present). Keyword search still runs. If the embedder is
missing or returns nothing, the vector list is empty and recall stays
keywords only. Fact vectors warm in the background; a name match does not
wait on them. Stored turns are embedded when `memory_embeddings_enabled`
is true, so a paraphrase can hit a beat whose words do not match.

NPC intent uses a witnessed variant (`retrieve_witnessed_episodic`): only
beats that character was present for.

## The two search eyes

Every episodic recall builds two lists, then fuses them. They do not
replace each other.

```mermaid
flowchart LR
  Q["Recall query<br/>recent prose + this line"] --> BM25
  Q --> SEM
  BM25["FTS5 BM25<br/>pure code"] --> FUSE
  SEM["sqlite-vec<br/>768-d CPU embedder"] --> FUSE
  FUSE["RRF on session + turn"] --> FLT["Witness, scene, recency, score"]
  FLT --> QUOTE["Verbatim turn quote"]
```

**Keyword (BM25).** SQLite FTS5. No model, no GPU, no key. Wins on names,
watchwords, and rare tokens that were actually written (`necklace`,
`cinder-nine`). This is the spine. The live path alternates the recency-weighted
order with the plain one (`_keyword_rows`): weighted alone, an exact answer from
hundreds of turns ago ranks below any recent turn that shares a common word. When
a short question finds nothing with every word, any word will do.

**Only this story.** One index holds the vectors of every chat, and a branch copies its
parent's. The search by meaning therefore names this story's turns inside the query;
filtering afterwards let other chats fill the list. An index rebuild that was cut short is
finished the next time a story loads (`vec_index.fill_gaps`).

**What is shown of a quote.** The closest turn note, if there is one, is added to the
question for this. A turn longer than the snippet cap is cut around the
sentence that answers the question (`excerpt_for_question`), not at the front. The
scrub of old times and bonds spares a sentence the player is asking about. Quotes
never carry the turn's `<ledger>` block.

**Semantic (CPU ONNX).** `nomic-embed-text-v1.5-Q`, about 130 MB, in
`models/nomic-embed-text-v1.5/`. FastEmbed + onnxruntime, **CPU**. No CUDA.
The story model may use a GPU (Ollama or a cloud chat API). This file does
not. One short quote, in the background, on a PC that may have no NVIDIA
stack. A GPU runtime would add drivers and fight the chat model, and would
not make “gift” mean “necklace.”

`event_vec` is created at the width of the embedder that fills it. The
default file is 768-wide. A different model, or a vector of a different
length, drops the table and rebuilds it from stored turns. Turns without a vector
(an import, or play without an embedder) are embedded in the background when the
story is loaded (`embed_missing_turns`). Do not pad a
short vector. Until the new index matches the query, semantic search is
empty and keyword search still runs. Auto tries this file first, then
Ollama, OpenAI, Gemini. A missing file does not raise; the semantic list
is empty and recall is keywords only.

Stored turns are prefixed `search_document:`. Lookups are prefixed
`search_query:`. FastEmbed does not add those. Vectors are L2-normalized
before `event_vec`, because sqlite-vec ranks by distance. One embedder per
save: Ollama Nomic, OpenAI-truncated-to-768, and this file are not the same
768 numbers. Mixing them makes distances noise.

**Fuse (RRF).** `fuse_episodic_hits` keys both lists on
`(session_id, turn_number)`. A beat both eyes like is `fused` and rises.
Keyword-only stays. Semantic-only gets **at most one** slot when BM25
already has hits, so a vague vector cannot drown exact tokens. Default mode
is `rrf`. `legacy_fill` is BM25-first and is not the live path.

**Shortlist rerank.** Live RRF over-fetches into a shortlist
(`shortlist_limit`) with the same one-slot semantic-only cap, then
`rerank_episodic_shortlist` blends normalized `fusion_score`, semantic
relevance, and query↔content token overlap and truncates to
`total_limit`. This is prompt ranking only — not simulation truth.
`legacy_fill` skips rerank so BM25-first baselines stay comparable.

**Questions in other words.** Any shared word outranks a scene that only means the
same thing, so the right scene was often found by meaning and then cut. After the
cut the current-line window adds up to four more scenes (`_MEANING_EXTRA`): two
through notes, then the closest whole scenes.

A **note** is one plain sentence about one thing in a finished turn ("Mira's brother
drowned when she was nine"), with a vector of its own. One vector for a whole scene
is mostly scenery, which is why whole-scene search fades as a story grows. After
the Analyst is done, `schedule_turn_notes` asks the same model for up to six notes
for the newest turns that have none, three turns at a time, so an older story
catches up as it is played. The latest turn waits, because it may be regenerated.
`event_notes` rows are children of the turn row and go with it. A note cannot widen
who may hear a scene: it passes the witness rule of its turn. Without an embedder
there are no notes and no extra calls.

Right scene in the prompt, asked with no shared key word, on real replies from a
114-turn story: 25 of 85 before, 62 after. In the 1,000-turn scripted story: 7 of 20
before, 15 after.

**Facts this message calls for** (`engine/memory/lasting_facts.py`). "You're cooking
tonight. Anything you must not put in my bowl?" resembles nothing in "Jordan is
allergic to walnuts", by words or by meaning. Two steps cover that:

1. In the background, `sort_new_notes` marks the few notes that stay true after the
   scene (family, debts, injuries, promises), about 25 notes per request.
   `event_notes.about` holds the person; NULL is not sorted yet, empty is not lasting.
2. Before the reply, `pick_needed` shows the analyst's model every lasting fact plus
   the 60 notes closest to the message, already cut to what the people here may know.
   It names at most six, and those are the `[LASTING]` block, at most 1,500 characters
   on top of the memory cap.

   The message is searched twice: whole, and only what is said in it. "I turn to Ilse."
   in front of a question put the right note in place 102 instead of 3. Lasting facts and
   close notes each have their own room in the list (16,000 and 6,500 characters),
   because at turn 250 the lasting facts filled all of it. The model also reads the end
   of the last reply, and which promises were called off.
3. The two best picks are repeated in `<needed>`, right after the player's message. In a
   250-turn test the needed fact was in the prompt for 53 of 54 questions, but a list
   further up was often overlooked.

Nobody waits for step 2 longer than six seconds. When it fails, is too slow, or the
model runs on the player's own machine, the block lists the lasting facts closest to
the message instead. The pick only chooses lines for the prompt. It writes nothing.

**Is this right?** (`engine/memory/check_reply.py`, `POST /memory/check`). On request, the
analyst's model reads one reply next to the lasting facts and the 60 closest notes from
before it, and names the ones it contradicts. A row whose quote is not in the reply is
dropped, and notes from scenes the player was not in are never shown. It writes nothing.

**When a memory is wrong** (`engine/memory/note_fixes.py`). The player can reword or
forget a note, or forget a scene, from the Logs panel (`PUT /memory/notes/{id}`,
`PUT /memory/scenes/{id}`). A reworded note is marked as corrected in `[LASTING]`, and a
quote from its scene carries the correction, because the scene's own text still says the
old thing. A forgotten note keeps an empty row so it is not written again. A forgotten
scene gets an empty row with the model `hidden`, and its turn joins the turns that no
lane may return. These are `event_notes` rows, so they go with a replaced turn and a
branch copies them.

**When it does not fit.** With `memory_context_max_chars` set, the least relevant
scene is left out. It used to be the newest.

The small model is subsidized on purpose. Code holds exactness. The vector
only covers paraphrase. They are not fighting.

## What the vector will and will not do

It has **no session memory**. It ranks how alike two strings look. A hit
injects the whole quote. If that quote already stated the fact, the story
model is fed the fact. The embedder did not “know” the campaign.

**Alias, when the defining sentence used the same words.** Live scores for
“That gift from your sister.”:

| Stored turn | Cosine |
|-------------|--------|
| “She gave her a gift from her sister.” | 0.78 |
| “…the gift from her sister is a silver necklace.” | 0.73 |
| “She tucked the silver necklace from her sister into her coat.” | 0.66 |
| “The radiator knocked all night.” | 0.52 |

So the later alias **does** retrieve the gift beat, and the quote carries
“silver necklace” if that beat said so.

**A leap the words do not support.** “Where is the necklace?” against a
turn that only said “gift from her sister” (never necklace) ties the
radiator (~0.427). The vector will not invent an identity that is not in
that quote.

**The three-beat chain.** This is the product case, and it is not solved
by the embedder.

| Turn | Text | What search can see |
|------|------|---------------------|
| 1 | “I have this silver necklace for my sister.” | silver, necklace, sister |
| 4 | “Turns out it’s actually gold.” | gold. No necklace. No gift. |
| 18 | “Here, take this, it’s a gift.” | gift |

Live scores for T18 (“Here, take this, it is a gift.”):

| Stored turn | Cosine |
|-------------|--------|
| The same gift-handoff wording | 0.84 |
| A turn that already says gift **and** necklace | 0.63 |
| T1, silver necklace for my sister | 0.48 |
| T4, “actually gold” | 0.49 |
| The radiator | 0.50 |

On embeddings and raw keyword search alone, T18 does not retrieve T1 or
T4. `gift` is not in T1 or T4, and `necklace` / `gold` are not in T18.
Nothing in the handoff looks like the earlier beats. The embedder is
matching stored strings. After the card stores `alias.gift` and the
visible material, Python expands “it's a gift” with the catalog name and
gold, and Lane B can return the T1 and T4 quotes.

If T1 had been “this gift for my sister is a silver necklace,” T18 would
have a chance on keywords alone, because the stored quote contains `gift`.
The gold correction would still be a second fact.

## Where that object has to live

Binding “this gift **is** that necklace, and it is gold now” is **ledger**
work. The older slots below cannot hold that identity by themselves. The
story-object card is where the bind actually lives, after the ledger,
the Analyst, or the beat bind writes it.

| Slot | What it can hold | What it cannot |
|------|------------------|----------------|
| **Inventory** `inventory.<id>` | Possession, if the id is already in the catalog or session items. Narrator sees carried **names** every turn (`format_inventory_for_prompt`). | Unknown items are not minted from “take this.” There is no material field. Silver → gold is not an inventory update. |
| **Knowledge** `knowledge.<topic>` | A durable fact the Analyst emits and Python accepts. The newest ones about people on stage or named in the line reach the narrator as `[ESTABLISHED]` in `<memory_context>` (`known_facts_for_prompt`). Each says which people on stage were not there to hear it. A topic named after an authored secret does not. A good extract could write “sister’s gift = silver necklace” on T1 and rewrite it to gold on T4. | Not guaranteed. Extract is deferred, capped, and skipped on thin beats. It is not a story-object with aliases. |
| **Relation memo** | Flavor on an edge between two people. Injected as the social map / off-scene relations. | Not an item identity. |
| **Secrets** | Authored secret bodies, discovered via `secret_discover`. | Not a stand-in for “the gift changed metal.” |
| **Quote** | The original sentence, if search hits that turn. | One beat’s wording. It does not merge T1 + T4 + T18. |

Analyst prompt already asks for `inventory.<item_id>` and
`knowledge.<topic>` as durable deltas, and tells the extractor to treat the
canonical frame as established truth and emit only what this turn changes.
The Analyst is one writer for “it is gold now.” The ledger and the beat
bind can write the card even when that extract is skipped. If none of
those writers fill the card, the later handoff has nothing to be reminded
of except words that do not match.

## Lanes that are not campaign memory

| Lane | What it searches | Truth? |
|------|------------------|--------|
| B episodic | Past turns (this document) | Quotes only |
| M / R | Technique, item, status catalogs | Authored blurbs |
| NCE | World lore sections | Authored lore |
| Relations | `relations.memo` | Live edges, separate block |
| ESE | Not a search. Apply path for the ledger | Yes, after Python accepts |
| Analyst archive | Cap overflow the player can Keep or Dismiss later | No. Proposals only. Excluded from retrieval, replay, and the narrator prompt. A Keep writes the ledger; until then the row is not campaign truth. |

Dreaming, dossiers, importance scores, and a narrator session brief are
out. Do not add a second memory writer on the play loop
(`engine/memory/policy.py`).

## Story-object cards

A card and a pocket are one prop, two views. The pocket
(`character.state["inventory"]`, `/inv`) is who is carrying it. The card
is the identity: label, material, aliases, and the history of those facts.
Do not mint a second necklace record for the same id.

Cards are ordinary `entities` rows with `type=item` (a promise is
`type=concept`, with no holder). The entity name is `s{session}:{slug}`
because names are unique per world and two saves must not share a necklace.
Display name, material, and aliases are attributes (`label`, `material`,
`alias.<word>`, `catalog_id`). `set_attribute` closes the previous value
and keeps `turn_number`, so silver stays in the row after gold replaces it.
Rewind deletes the forward rows and clears `superseded_by`.

The holder is a `holds` relation. Inventory apply is the only writer: when
it adds or removes a catalog id that already exists, it updates the pocket
and the edge together. A gain sets this holder's strength to 1 and supersedes
every other current `holds` row for that card. A loss supersedes that holder's
row, so a release is the absence of a current edge. Readers also skip a
`holds` row at strength 0 or below. An open promise is stored at strength 0
on purpose and stays a current row. A bare “take this” still does not mint
a card. The Analyst cannot commit a `holds` relation (`holds_is_pocket`);
the pocket sync is the writer.

The Analyst keeps the normal attribute op. Python accepts `label`,
`material`, `catalog_id`, and `alias.<word>` only when the target is an
item or concept in **this** session. Other keys, other sessions, and
confidence under 0.60 are rejected. Those keys are not character keys, and
character keys are not written onto the card.

The narrator ledger can write the bind: `fact "sister gift" alias "the gift"`
commits as `alias.gift`, and `fact "sister gift" material "gold"` still
writes material. A colour fact whose value is a metal, such as `gold`,
also writes `material`. A gift handover writes `alias.gift` on the card
that changed hands. A take reuses a card already labeled with that prop.
When the subject is a shorter phrase of exactly one card, such as
`necklace` for `silver necklace`, Python reuses that card. The metal is
material, so `gold necklace` reuses that same card. A card already filed under
one item id is never reused for another id: a letter opener is not the letter,
and a silver key and a gold key in two pockets are two cards. If the player names
a metal prop, the narration repeats that phrase, and the ledger closes
as `none`, Python still writes the card and the material. A later player
correction that names the card and the new metal updates that material.
When the current label contains the old metal, Python rewrites the label
to the new metal and keeps the old name as an alias. The prompt shows the
label the current scene is allowed to know, so a private gold correction
does not rename the card for someone who was not there.
An alias line does not mint a new card. The card has to exist already,
and this beat has to name the subject or the alias phrase, unless the
same ledger is taking that subject. Bare tokens such as `this` still mint
nothing.

A closed ledger may skip the Analyst on an ordinary `stable_turn` or
`material_cue`. Gift, handover, “turns out”, and a material correction
are prop-bind cues. If that beat closed without writing `alias.*` or
`material` for the prop, the Analyst still runs. Slash commands, a frozen
ledger, and a closed ledger that already saved the bind still skip.

Before episodic recall, a stored alias matches its exact phrase or every
content word of that alias. “the gift” and “it's a gift” both append that
card’s label, catalog name, other aliases, and the material the current
scene is allowed to know. A shorter phrase names the card when exactly
one label or alias contains it, so “the necklace” wakes `silver necklace`.
“this” alone adds nothing. The prompt
gets a short `<story_objects>` block rendered by Python: cards the line
named, or cards touched in the last few beats, at most six lines. A fact
is shown only when the turn that wrote it is scene-public
(`events.witnesses_json`). A private “it’s gold” does not replace a public
“it’s silver.” No event row means the fact came from the pocket sync and
is shown.

People stay character entities and places stay location entities. A spoken
title, nickname, or former name is a session `alias.<word>` on that same
person or place, plus any authored aliases already on the character card
or location record. `fact Ren Carver alias "the locksmith"` writes
`alias.locksmith` on Ren. It does not write `knowledge.alias`, and it does
not mint a story-object card. The display name stays. Python refuses a
bare pronoun, a bare mint token, and an alias that is already another
roster person’s name. `job` and `home` stay `knowledge.*`. If one sentence
uniquely names that person or place and the title, Python writes the alias
even when the ledger closes as `none`. A unique `knowledge.job` also writes
the alias. Two named people, or a title with no host in that sentence,
leave the alias unbound.

Lane B also searches a derived mention index, `event_mentions`. When a
`type=turn` quote is written, Python scans it for known phrases only:
roster and world character names, places, catalog and session items,
card `label`, `alias.*`, and `catalog_id`, and those person and place
aliases. A later alias or label write backfills that phrase onto this
save’s existing quotes. Before episodic recall, if the query uses a
stored or authored alias, Python appends the canonical person or place
name. The same content-word rule as cards applies: `the locksmith` wakes
`locksmith`, and the earlier turn that named Ren but not locksmith can
come back. Search collects those phrases from the query, fetches the
matching turn rows, then applies the same session scope, turn cap,
history exclude, and scene-public filter as BM25. Injection is the
canonical turn quote. Entity-only hits are capped so they cannot flood
the BM25 list. The index is omitted from export and rebuilt on import,
clone, and a first search of a save that still has turns. Another save
and Character DM do not see this save’s session aliases.

The embedder still does not decide identity. Search will not walk three
turns by itself. The card and the mention index join them, and only after
the ledger, the Analyst, or the inventory apply wrote the alias and the
material.

## Open, for thinking

The architecture already separates “what was said” from “what is true.”
The card above is the object that can change across turns. What is still
open:

1. **The card has to be bound.** A gift or material beat that closed
   without `alias.*` or `material` still extracts. An
   `inventory.<id>` the Analyst names becomes the pocket and the card in
   one apply. `label`, `material`, and `alias.<word>` update that card.
   A successful empty extract still leaves the ledger unchanged.
2. **Pocket cutover is later.** `/inv` and the JSON list stay. The card
   is written beside them, not instead of them.
3. **Temporal re-rank.** Entity recall returns older quotes that named
   the same known object. It does not prefer first or last mention, and
   it does not collapse near-duplicate quotes.
4. **Query vectors are live.** Narrator recall embeds both windows on the
   local CPU model. A missing embedder leaves that lane empty. Keyword
   still runs.
5. **One writer.** Whichever embedder a save uses has to stay that
   embedder. A GPU story model does not change this CPU file, and should
   not share its index with a different 768-wide model.

None of those are a reason to move ONNX onto a GPU. Width 768 is enough
for paraphrase of one quote. The three-turn necklace is a bind the ledger
and the mention index now have to keep.
