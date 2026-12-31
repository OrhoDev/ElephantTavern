# ElephantTavern — User Guide

> **What this is:** A self-hosted AI roleplay *simulation engine*. Not a chat wrapper. The LLM writes the story; the database holds the truth.

---

## Table of Contents

1. [Quick Start](#1-quick-start)
2. [Modes of Play](#2-modes-of-play)
3. [The Play Screen](#3-the-play-screen)
4. [Slash Commands & Turn Control](#4-slash-commands)
5. [Combat and Techniques](#5-combat-and-techniques)
6. [Inventory](#6-inventory)
7. [Character DM Mode](#7-character-dm-mode)
8. [Sessions and Saves](#8-sessions-and-saves)
9. [Importing chats and cards](#9-importing-chats-and-cards)
10. [Prompt size](#10-prompt-size-local-and-api)
11. [Music Moods](#11-music-moods)
12. [Feedback System](#12-feedback-system)
13. [Providers and content](#13-providers-and-content)
14. [Troubleshooting](#14-troubleshooting)

---

## 1. Quick Start

1. **Install** the desktop app from [Releases](https://github.com/OrhoDev/ElephantTavern/releases) (Windows setup or portable zip, or a macOS disk image; see the [Installer guide](./INSTALLER.md)). You can also run from source as described in the README. The desktop app opens in your browser on this computer. An unsigned Windows build may show SmartScreen: **More info** → **Run anyway**. Closing the last ElephantTavern browser page quits the engine after a few seconds. A refresh does not. Desktop saves, keys, worlds, and the library live in `%APPDATA%\ElephantTavern` on Windows and `~/Library/Application Support/ElephantTavern` on macOS. A source checkout (`python scripts/start.py`) needs Python 3.10+ and uses the UI already in the clone. Setup asks for the key or a local model.
2. **Setup (host):** a first-run sheet asks for OpenRouter (recommended), another key, or Ollama on this PC. Save+Test puts that provider first and applies Story/Fast defaults. The next screen is your name and a person — that starts **Talk**. Change models only if you want. Skip is allowed; Talk and the chat box stay blocked until a backend is ready. Keys stay on this computer — phones do not set them.
3. **Talk:** from Setup, enter a name and pick a person. Later, a character card starts chat immediately when that name is saved. If the name is missing, Deploy opens so you can set one; **Talk now** is on that first step.
4. **Play:** click a world card to open Deploy. Pick a persona or a world character, NPCs, place, optional scenario, then Play. Setup can also open **The Gate Gift**, the seeded Crossing Gate chat.
5. **Demo chats:** Fresh installs show **Crossing Gate** (Play, Jordan Reed at the gate) under Latest / Recent. Ashfall remains a normal world on the Worlds shelf, and those people can be Talk targets once you have a name. Deleting that demo does not bring it back.
6. **New chat or import:** The **+** in the top bar starts a new chat (pick a world), or brings something in (character card, chat export, SillyTavern folder, or Obsidian vault — the last two only on the host). Chat export is not SillyTavern-only: SillyTavern or Chub JSONL/PNG, CAI Tools JSON, Character.AI GDPR ZIP, Janitor JSON, Backyard ChatItems JSON or `.byaf`, OpenAI/ChatGPT/ShareGPT JSON, or a `Name: line` transcript. Home → Characters also has **Import** / **Bring SillyTavern**, and you can drop a card or chat on Home. First-run Setup can open the same import after your name. A SillyTavern folder import stays on a result that lists what came in and what stayed behind. A whole world file is imported from Studio, not from this menu.
7. Type your action in the input box and press **Enter**.

Full-engine play is one session: memory, the analyst, and lore search always run. Lore and mechanics do extra work when the turn needs them. World Deploy shows **Systems** on the last step; the same extras can be flipped mid-session under Look → Systems. Character Deploy keeps those extras under **Advanced**. Character Talk never auto-picks a starting scenario; world Play only sends one if you pick it in Deploy.

**Phone:** Settings → **Phone** (same Wi-Fi). Scan the QR or open the pairing link, then **Pair** if the code is not in the URL. Pairing is HTTPS on port 8443; the phone may warn that the certificate is this computer — continue, or install the **iOS profile** / **Certificate** from that Settings panel so later visits stay quiet. HTTP on this computer (`127.0.0.1:8000`) is the PC browser only. Only paired phones can play, load saves, or use Studio. Keys, model, budget changes, and raw JSON editing stay on the computer. Windows Setup may ask once (UAC) to allow ElephantTavern on **Private** networks (TCP 8443) — do not turn Windows Firewall off. Port 8000 is only the browser on this computer.

---

## 2. Modes of Play

### Adaptive (default)
One full-engine profile. Memory, the analyst, and lore search (including semantic matches when embeddings are available) always run. Deploy → Advanced / Systems (and Look → Systems mid-session) toggles the optional systems only, with plain-language labels: inventory, off-catalog items, techniques, NPC planner, rules check, site encounters, story choices, scene plan, social promises, wait for save, and skip quiet Analyst.

### World Play
Shared-world sessions: combat math, technique gating, authored world rules, optional Studio hard rules, the Analyst writing to the world graph, occupancy arrivals, and session memory.

### Character DM
One-on-one play with a single character in a private sandbox world (`dm_*`). It uses the **same engine** as world Play: inventory, techniques, rules, analyst, event-sourced memory, unfolding story, sandbox lore/places. Occupancy stays off, so extra people cannot walk in from a campaign pack. Select a character card to **Talk**, or finish Deploy if you still need a player name.

Key difference: the roster is you plus one character, not a lighter chat. Extractions stay inside the sandbox.

### Mobile / phone
Settings → **Phone**: QR of a short-lived **pairing** URL (same Wi-Fi, HTTPS `:8443` whenever the local CA exists — including from Settings during `npm start`). After you scan, the phone claims a device token over TLS; unpaired devices on the network cannot call play, saves, or Studio. The token is an HttpOnly cookie (14 days). Keys stay on the PC. Vite's own HTTP LAN URL is not the pairing QR.

The phone gets a real touch layout, not a shrunken desktop one: navigation moves to a labelled bottom tab bar (Home / Chat / Create / Studio / Settings) with Help as a top-right button on Home / Studio / Settings and as the last Chat toolbar control (so it does not cover Logs), Home shelves become full-width list rows instead of side-scrolling cards (Recent chats, Worlds, and each Characters group start at five, with **Show N more** / **Show less** for the rest), and play wings and dialogs slide up as bottom sheets. The deployment panel (tapping a world or persona) is one of those sheets. A world on the phone is four short steps — **You**, **Cast**, **Scene**, **Session** — named in the sheet's header. On a wider screen You and Cast share the first step, then Scene, then Session. Scene (opening and place) and Session (chat name, author's note, chapters, starting clock) can be skipped: **Play now** or **Talk now** starts from whichever step you are on. On the You step a switch picks between your persona and a world character rather than showing both lists at once. The title row stays pinned at the top and the Cancel / Play / Next row at the bottom. Frosted-glass blur is dropped on phones (panels are opaque instead) so sheets and long lists stay at full frame rate. Row menus that appear on hover on desktop (for example a saved session's ⋯) are always visible on touch. It is the same app and the same server — only the layout changes, and it also applies when a phone requests the "Desktop site".

**Studio on a phone** is two screens instead of a workspace with a drawer: a full-width list, then the editor. Every list section (Characters, Worlds, Techniques, Items, Statuses, Tracks) is a plain open heading with its own search box and **+** button — nothing to expand — and picking an entry opens the editor with **All entries** at the top to go back. In an editor the fields and the Save row come first (the seed/Architect column moves below them) and that row stays pinned while you scroll a long form.

**Raw JSON is desktop-only.** The JSON/Form toggles, paste-import bars, and character `.json` Export/Import do not appear on a phone: they are wide monospace textareas for editing a deeply nested document, which no phone keyboard makes pleasant. Everything they reach is editable through the normal fields, and a computer on the same server can still do it.

**Settings on a phone** is deliberately short: the look (theme, story width, text, font, button color) and scene-music switches (stored on the phone itself), plus **writing markers** (stored on the engine, same as the PC). Text size and font show a live sample so you can see the choice. Models, API keys, token budgets, and the pairing QR are not shown there, because the server only accepts those from the computer it runs on — the phone already plays with that computer's keys and model routing. Same as SillyTavern: one machine runs the server and holds the keys, phones are browser clients on the LAN.

**Listening** in that panel means this computer accepted a TCP connection to the advertised address. It does **not** mean a phone can reach it — Windows Firewall, Public vs Private network, or a Block on `node.exe` (dev) can still drop the phone. If listening is true but the phone fails, allow ElephantTavern (or Node, for `npm start` only) on **Private** networks. Never disable the firewall.

If the panel says nothing is answering, the server is still bound to loopback: restart it (dev servers must be restarted after a `vite.config.js` change) or start the desktop app instead of `--host 127.0.0.1`.

### Standalone Mode
No world loaded. Scene, characters, and rules are provided entirely by the session init. Used for testing or custom one-offs.

---

## 3. The Play Screen

| Element | What it shows |
|---------|--------------|
| **Look panel** (left strip) | Scene, clock, weather, chapters, narration length, bar colors, layout, and sound — things that change this chat as you edit them |
| **Narration panels** | The narrator's output, broken into scene / dialogue / action panels |
| **Vitals bar** | HP, Stamina, and conditions for all characters in the scene |
| **Turn counter** | Story beats this session: your message (or Continue) plus the narrator reply that follows. Regenerate replaces the reply on the same number; slash commands do not advance it. |
| **Music mood** | Engine-derived ambiance signal — `downtime`, `combat`, or `social` — from combat and the current scene mode (not narrator text). |
| **Turn status strip** | Above the input: what the sheet recorded this beat (place, inventory, relations) plus memories recalled. On the latest beat, **Undo** clears a fact the engine can reverse; it does not restore the previous value. |
| **Diagnostics panel** | All LLM calls, token counts, extraction results (click to expand) |
| **Analyst log** | What the Analyst wrote to the database this turn |
| **Event log** | Raw event timeline (technique uses, combat impacts, scene shifts) |
| **Sampling wing** (wrench icon) | Temperature sliders, **stream narration** toggle, active model routes |

**Streaming:** Open the right **Sampling** drawer and enable **Stream narration as it generates** to see prose during the narrator call (**default: on**). If streaming fails for your provider, the turn still completes normally.

**Response time:** Before narration, hard rules are checked in Python, and the NPC planner may run when a fight needs two or more acting characters coordinated. When somebody in the scene holds a secret you do not know, a small model is asked whether they tell you now; with a model on your own computer that happens on every third turn. The **analyst** (state extraction) runs in the **background** after narration is shown, unless the beat is quiet enough to skip. After it, the same model writes a few short memory notes about older turns, so you can ask about them in other words later. Open the **Diagnostics** wing (lightbulb) and check `stage_timing_ms` — **prompt build** breaks down lore search, referenced people, and memory. If **prompt assembly** is slow, semantic memory search is always eligible when embeddings are configured — a cold cache can trigger many embedding calls; check Diagnostics → prompt build.

---

## 4. Slash Commands

Type `/` at the start of your message to issue a system command. Press space after `/` to see available commands and their syntax. Commands **do not** consume a narration turn.

**Character & inventory:**

| Command | Effect |
|---------|--------|
| `/spawn "<Character Name>"` | Add a character to the scene (use display name) |
| `/remove "<Character>"` | Remove a character from the **scene roster** (not from the world) |
| `/encounter [hint]` | Put the people of this place on stage now, without asking the narrator (debug) |
| `/give "<Character>" "<Item ID or name>"` | Add an item to a character's inventory |
| `/take "<Character>" "<Item>"` | Remove an item from inventory |
| `/inv` or `/inv <Character>` | Show what everyone in the scene carries, or one person |
| `/ginv` | Show global inventory (shared items) |
| `/gadd "<Item name>"` | Add one to global inventory |
| `/guse "<Item>"` | Consume a global item |

**Health & conditions:**

| Command | Effect |
|---------|--------|
| `/damage <amount> "<Character>"` | Subtract HP (amount first, then name) |
| `/heal <amount> "<Character>"` | Restore HP |
| `/stat energy <+/-amount> "<Character>"` | Adjust Stamina (`/stat energy +5 Kesh`) |
| `/condition "<effect>" <turns> <character>` | Apply a status effect for N turns (`/condition "Stunned" 2 Kesh`) |
| `/dead "<Character>"` | Drop to 0 HP and remove from the scene. They stay gone until you `/spawn` them, which brings them back at full HP |

**Scene & timing:**

| Command | Effect |
|---------|--------|
| `/location "<Place name>"` | Set the **scene** label (aliases `/scene`, `/loc`). This is the shared place, not one person's spot |
| `/place "<Character>" <place>` | Set that character's place only (`location.current`). The scene label stays |
| `/rel "<Subject>" "<Object>" <predicate> [memo]` | Record a stance. Valence stays neutral. Anything after the predicate is an optional memo (`/rel "Ren" "Mira" trusts shared the stall`) |
| `/time <24hr>` | Set the HUD clock (e.g., `/time 14:30` or `/time 870`) |
| `/pass <span>` | Advance time by a span (e.g., `/pass 8h`, `/pass 1h30m`, `/pass 3d`, `/pass 2w`) |
| `/lock time` or `/lock location` | Pin the clock or scene against automatic narration/analyst updates |
| `/unlock time` or `/unlock location` | Release a pin |
| `/day <number>` | Set the in-world day number (`/day 3`) |
| `/weekday <sun–sat>` | Set the weekday anchor (`/weekday fri`) |
| `/weather "<condition>"` | Set weather condition (empty clears) |
| `/chapter <turns>` | Turns per chapter (`/chapter 20`) |
| `/combat on` or `/combat off` | Set the combat flag |

**Feedback & session:**

| Command | Effect |
|---------|--------|
| `/roll I climb the wall` | Roll dice for what you try. Name the level yourself with `/roll hard ...` (easy, medium, hard, desperate) |
| `/storyline` | List what is building up. `/storyline start The well is running dry` begins one, or one your world has ready. `/storyline push 1`, `calm`, `pause`, `resume` and `end` change it by number or title. `/storyline end 1 The Guild paid.` ends it your way |
| `/ooc <instruction>` | Force a narrator/intent directive for **this turn** (not spoken in-world). Same as `(OOC: …)` or `[[ooc: …]]` inline. |
| `/good [N\|@N]` | Save liked narration for this save (`/good 12`, `/good world`, `/good refresh`) |
| `/bad [N\|@N] [note]` | Disliked sample for the style summary only (not a "don't" list in narration) |
| `/help` | Show all available commands and their syntax |

Tone stays in the scene. There is no stored mood value.

**OOC / force instruction:** Mix with your action, e.g. `*I wait.* (OOC: Don't give Sera a reply this turn)`, or send `/ooc …` alone. The note is injected as a hard player directive for that turn only and is not stored as in-character memory.

---

## 4a. Continuation

Sometimes you want the scene to advance **without** your character acting. The **Continue** button (fast-forward icon) on the latest assistant's narration lets you do this.

**When to use:** After a dramatic NPC action or dialogue, you might want to let the scene unfold naturally—reactions, follow-up dialogue, physical beats—without typing a placeholder like "I wait." Click **Continue** to advance the narration.

**How it works:** Continuation is a full story beat with no player action. The narrator continues from the last beat, and the turn counter advances by one. The analyst still runs when the beat changes something durable. Use it when you want the scene to keep moving without typing "I wait."

**Availability:** Only appears when the last turn has narration to build from. If the screen is blank or loading, the button is disabled.

To skip time, type it (`the next morning`, `two hours later`) or use `/pass 8h` / `/time`. Python owns the clock (montage phrases commit immediately; vague “N days later” may need a quick classifier check); the narrator is told not to invent a morning or a dream unless you skip in your own words.

**Time-of-day phases:** The HUD shows a fuzzy band (Late Night, Dawn, Morning, Midday, Afternoon, Dusk, Evening, Night)—not a ticking watch. Next to the time **lock** pin, **Advance phase** (double-chevron) moves to the next band when a scene should feel later without typing a command. From **Night**, that rolls to the **next calendar day** at **Morning**. Use **`/pass`** for longer skips (hours or days). **Lock time** blocks automatic story skips only; manual phase advance, `/time`, and `/pass` still work.

---

## 4b. Turn editing & regeneration

After a turn completes, you have several options to refine or redo it:

### Regenerate
Click the **circular regenerate icon** (curved arrow) on the last assistant message. The engine re-runs narration **and** the analyst for that turn. Each regenerate creates a new draft; the **active draft** owns simulation state (milestones, vitals, relations) for that turn. Discarded drafts keep their prose and their own analyst snapshot, but they do not remain mixed into live SQLite.

### Redo with a note
Click the **regenerate icon with lines in it** to say what should change, such as "colder, and shorter" or "she refuses". The narrator sees your note and the reply it replaces, and writes a new draft. The note is used for that one draft and does not enter the story or the memory.

### Draft carousel
When regenerate is in progress, a **numbered badge** (e.g., `1 / 3`) appears. Click the **arrow buttons** to browse earlier attempts. Click **regenerate** again to create a new draft. Switching drafts restores that draft's analyst state for the turn. The badge grows as you generate more options—useful for picking the best prose variant.

### Edit assistant message
Click the **pencil icon** on any assistant narration block. You can edit the text directly in a textarea, then **Save** to apply your version to the game state (analyst will not re-extract; you are authoring the final narration).

### Edit or re-run player action
Click the **pencil icon** on your player action (user message) to edit what you said. You can then **Regenerate** to re-run the turn with the new action.

### When the model gets it wrong

The narrator can describe the wrong place, cast, clock, or stance. The sentence is prose. Simulation truth is the live context and SQLite, and Python is what writes those. Tone stays in the text; it is not a stored stat. Not sure? The **check mark** under a reply asks a small model whether it goes against anything this chat remembers. It costs one small request, only when you press it, and changes nothing by itself. A slash command does not spend a narration turn. The same edits are in the left rail: **God** (crown) opens **Sandbox** — turn on **Unlock edits**.

| What looks wrong | What writes the truth |
|------------------|------------------------|
| Scene name | `/location Market square` (also `/scene`, `/loc`) |
| One character's place | `/place "Ren Carver" back room` |
| Who is here | The narrator decides who travels with you. `/spawn "Name"` brings them in, `/remove "Name"` takes them out of the scene |
| Clock | `/time 14:30`, `/pass 8h`, or **Advance phase** beside the time lock |
| HP, energy, conditions, items | `/damage`, `/heal`, `/stat`, `/condition "Stunned" 2 Name`, `/give`, `/take` |
| How someone stands toward someone else | `/rel "Ren Carver" "Mira Ashford" trusts` with an optional memo after the predicate. Valence stays neutral; Sandbox can set positive or negative |
| Combat flag | `/combat on` or `/combat off` |
| Someone's pronouns | Studio → the character → **Pronouns**. Counts from the next reply, also in chats you already play. A card that says nothing leaves the narrator to go by the story |
| Tone | Edit the narration, or regenerate. Tone stays in the text |
| A remembered fact, or an old scene that should not come back | **Logs** → *Earlier in this chat* lists what the narrator was reminded of for that reply. **Correct** rewords a fact, **Forget** drops it, and **Forget this scene** keeps an old scene out until you allow it again. Only this chat changes: a branch has its own copy |
| The sentences only | The pencil on an assistant message saves the prose you type. It does not re-run the analyst. **Regenerate** re-runs narration and the analyst. Slash commands and Sandbox write place, stance, cast, clock, and vitals directly |

`/rel`, `/place`, and `/combat` drop an in-flight analyst from the previous narration after they apply, so that extract cannot merge back over the edit. Sandbox does the same for every control in that panel.

---

## 4c. Session timeline & branches

Your session preserves a full history of turns. You can navigate, branch, or rewind at any point.

### Rewind to a turn
Hover over any completed turn and click the **rewind icon**. This **loads that turn as the endpoint**—all future turns are discarded, and the next turn you take continues from that point. Analyst state is restored, but any hand-edits you made after that turn are gone. Your settings (Look, systems, clock pace, model options) stay as they are now. Pins stay too, except those on discarded turns.

### Branch at a turn
Hover over a turn and click the **branch icon**. This **saves the current session and forks a new branch** starting from that turn. The new session is labeled `<Original> (branch at turn N)`. Both branches keep their own history; branching from one does not affect the other.

### Delete a turn
Click the **trash icon** on a turn to remove it. This **rewinds to the previous turn** and discards the deleted turn and all later turns. The opening stays.

### Park (leave & resume)
At any point, click **Home** to leave play. Your session is auto-saved. When you return to the session card, it resumes from the last turn without losing progress. Parking is different from branching—there is only one "current" session per world, and resuming overwrites any changes made elsewhere.

---

## 4d. Session customization

Open **Look** on the left Chat strip anytime. These controls change this session as you edit them:

| Setting | Effect |
|---------|--------|
| **Scene description** | How the opening scene is narrated (name or custom text) |
| **Author's note** | A standing instruction for this session, set on Deploy or here. Empty means none. A one-turn `(OOC: …)` still overrides it for that message. |
| **Chapter length** | How many turns before an auto-chapter-break. `/chapter 20` sets that length |
| **World time** | Clock is frozen by default. Skip in narration, `/time`, `/pass`, **Advance phase** (chevron beside the time lock), or an opt-in minutes-per-turn rate |
| **Off-screen beats** | People who are not with you can meet. A separate cheap model writes one or two sentences. You only hear it if you were there, or if someone who was there is with you. Look → Atmosphere turns it off and sets how often (default 12; more often than every 10 starts to feel like too much). The model is Settings → Models → Off-screen beats, not the story model. A higher temperature there is on purpose. |
| **While time passes** | When about eight hours or more of story time pass (`/pass 3d`, "a week later", or an ordinary night), one to four people or factions who are elsewhere get a step closer to a goal, or run into trouble. You notice what a stranger could notice. What is behind it you hear only from those who did it. Nobody finishes a goal, dies, or turns up without you. Nothing moves while the app is closed. The off-screen beats switch turns this off too |
| **Storylines** | Trouble that builds up with or without you: Quiet, Signs, Open, Breaking point, then over. They move when story days pass, never while the app is closed. The app rolls whether one gets worse, holds, or eases; the people behind it and what you do in a scene pull on that roll. The narrator only gets what somebody could notice, and decides when it shows. What is behind it you hear from those who are part of it. One can end without you, but nobody with a name dies there. Up to two new ones at once grow from rival groups, secrets and broken promises. The list is in the Cast panel, with Push, Calm, Pause and End; one that is still quiet, or that grew from a secret your character does not know, has no title there. Rewind, branches, drafts and exported chats keep them right. Pace, luck and the off switches are in Tuning, and the off-screen beats switch stops them too |
| **Dice** | Off until you switch them on under Systems. When something you try could really fail, the app rolls a 20-sided die, shows it above the reply, and the narrator has to write that result. Most messages need no roll. Regenerate keeps the roll; changing your message rolls again. The odds are in Tuning, also per world |
| **Met in this story** | Cast panel. People the story made up, with what is known about them. **Keep as a character** writes a full character card from the scenes they were in. It goes to your library, and the narrator can bring them into this chat. It does not put them in the scene, and other chats in the same world do not get them. **Not a person** takes a wrong one off the list |
| **Relationship labels** | A hostile tie can be renamed neutral once its strength is under the number in Look → Atmosphere. The default is 0.35. Zero keeps enemies, rivals, hate, and fear as those words. One lets almost any strength become neutral. A crush becoming lovers is not limited by that number. The card stays as written. The session keeps the new word. |
| **Day of week** | Starting day; `/day` cycles it |
| **Weather** | Starting weather condition; `/weather` changes it mid-scene |
| **Narration length** | Prose per turn: **Minimal → Brief → Normal → Rich → Vivid** (Customization → Presentation, or **Sampling** wing with −/+ steppers) |
| **Cast & dialogue** | How many NPCs speak and how long lines run: **Minimal voices → Focused (1–2) → Social (2–3) → Ensemble** (same places) |
| **Vitals color scheme** | HP/energy bar colors |

These settings persist across saves for that world. **Sampling** (right rail) mirrors prose and cast pacing with quick −/+ controls. Wrappers for action, speech, and thought are not here — they are app-wide under Settings → **Writing**.

## 4e. Writing markers

**Settings → Look** changes this device only: dark, light, or the device's own theme, how wide the story runs, text size, line spacing, font, and button color. **Your own CSS** can restyle anything. If a rule hides something you need, open the app with `/?plain` at the end of its address and your CSS stays out. **Save look as a file** keeps all of it, or gives it to somebody; a look you load cannot fetch anything from the internet.

**Ask the narrator** (speech bubble beside the message box) answers a question about the story without passing a turn: who somebody was, what you promised, what the world pages say. It knows only what your character has seen. Nothing is saved, and the answers disappear with the panel. **Tell the story this** puts an answer in your message as an `(OOC: …)` line.

**Prompt bar** (under the message box): how full the last story prompt was. Click it to see what filled it. A full bar is normal in a long story: the oldest scenes stop being sent word for word and come back as memories.

**Settings → Writing** (on a phone, the Writing markers block on Settings). Four wrappers tell the narrator and the play log how you mark narration, action, speech, and thought. Empty means unmarked plain text. Defaults: unmarked narration, `*` action, `"` speech, `'` thought. You can leave the quotation marks out: the narrator then reads for itself what you said and what you did. They apply to every chat on this engine, not one save, and take effect from the next line you send.

## 4f. Tuning: prompts, numbers and switches

**Settings → Tuning** (host only) holds every instruction the engine sends and the numbers behind it. A dot marks what you changed. **Show original** compares your text with the shipped one, and a note appears when an update changed the original of a prompt you edited; yours still counts.

**Numbers and switches** are grouped as Memory, People, World, Storylines, Dice and Writing help. Switching a job off saves its requests: memory notes, lasting facts, picking facts before a reply, new people, secrets, goals over time, and storylines.

**Tuning sets.** Main is used everywhere. **New from this** makes a copy with its own prompts and numbers, and **Use it in…** gives it to a world or to all Talk chats. Every other place stays on Main. Studio always follows Main. **Save as file** keeps a set or gives it to somebody; **Load file** makes a new set and never changes one you have. A prompt from another version whose tags no longer fit is left out, and the app says which.

XML tags in the text, and words in braces such as `{user_character}`, cannot be edited. Grey text under the editor is the fixed reply shape, planner JSON, or analyst keys. The question mark explains the story prompts.

A change counts from the next message you send. It does not change turns already in the log, and it does not replace the other layers:

- **World narrator orders** (Studio, the world directive) are added after the engine style block so they set voice for that world.
- **Character** psychology, speech, and goals travel inside the turn, because the cast changes.
- **Writing style** only sets how you mark action, speech, and thought.
- **Talk** uses the character sandbox’s narrator line, not the Narrator prompts here. The memory, suggestion and question prompts do count there.
  Isolation is the private folder and cast, not a ban on the character’s own card.

A blank block is omitted. **Reset** restores the shipped text. On a small model, an unedited Style block is shortened. After you edit Style, your text is what gets sent.

**Narrator.** Kernel is the role and the hard rules: the player’s character is already acted, gear comes from the scene, resolved NPC outcomes stand, and private thoughts are not heard. `{user_character}` becomes the active character’s name. Style is a short guardrail; the world’s narrator orders set voice and density. Combat, Dramatic, and Social are scene protocols, and only one is sent: Combat for a kinetic scene, Dramatic when techniques and inventory are both off, Social for conversation.

**Planner.** Decision chooses what each acting NPC does before the scene is written. Intent JSON under the box is the shape Python reads. Unknown actors and extra fields are dropped.

**Analyst.** Extractor, Mood, Combat mood, and Validator propose durable changes after the scene: inventory, location, relations, techniques, itinerary. The Mood blocks tell the extractor to leave tone in the prose and not store a mood value. Attribute keys under those boxes are the stored names. Python still drops illegal ids and missing permissions.

**Studio.** Prose craft is for Studio when it writes sample dialogue, a first message, a world directive, or narrator voice. It is not sent to the narrator, the planner, or the analyst.

**Time skip.** Policy for whether story time actually moved. A performed cut counts. Plans and invitations do not. The JSON for the jump is added by the engine.

**Memory.** Notes writes down what happened in a turn. Lasting facts marks the notes that stay true about a person. Facts for a reply picks the old facts your message calls for; `{limit}` is the number from Numbers and switches. Is this right? checks a reply against earlier facts.

**World.** Goals over time, Storylines over time, New storylines, Off-screen events, New people (who the story made up), and Who tells a secret. An emptied text here goes back to the shipped one, because a job without instructions is no use.

**Writing help.** Ask the narrator, Suggested lines with their examples, and Style from likes.

**Reply tags** under the narrator blocks are the names of the turn’s input sections. The narrator’s reply shape is added by the engine and is not one of the text areas. An instruction that fights a locked block loses. A reply in the wrong shape uses the usual repair for that turn.

---

## 5. Combat and Techniques

A known technique name in your message, or `/use TechniqueName`, is a technique use. A punch, kick, or the word "attack" is not. If the technique has a damage level, a hit on somebody you name rolls a random number in that level's range. Without a level, only `/use` does damage.

**When the use is allowed, the engine:**
1. Checks that your character has the technique (base or unlocked).
2. Checks cooldowns.
3. Checks that your character is not stunned / incapacitated.
4. Deducts energy cost.
5. Sets cooldown turns.

If a check fails, the scene is still written. Nothing is charged. A system note names the reason (cooldown, energy, lock). Techniques that are turned off for the session do not block the turn either.

**Techniques are defined per world in `techniques.json`.** **World rules** from `world.json` are always in the narrator prompt as authored baseline. **Hard rules** (`hard_rules.json` / Studio → Hard rules, plus character Rules) are optional compiled triggers; they only fire when you add them. Ashfall ships world-rule prose and no hard-rule rows.

**NPC combat:** NPCs also have their technique energy deducted by the intent stage — but only if their character card has a `state.stats.energy` field. Cards without stats skip energy deduction silently.

---

## 6. Inventory

Items are tracked per character in their `state.inventory` list. The narrator respects the **Gear Lock rule**: it may only use props listed in the character's **Inventory** and **Appearance** in the prompt.

**Studio first:** Analyst possession changes apply only when the item exists in the world's Studio item catalog, unless **Off-catalog items** is enabled in Deploy → Systems (on by default when Inventory is on). Then a clear buy/give/pick-up beat can mint a **session-only** prop (saved in the session, not written to `items.json`). Turn off Off-catalog items for strict catalog-only runs.

Add items with `/give "<Character>" "<Item>"` or by authoring the character's starting inventory in the Studio. Remove items with `/take "<Character>" "<Item>"`, or let the Analyst emit the same `inventory.<slug>` with false/0 when prose shows a drop or give-away (resolved catalog or session props only).

**Techniques:** Move definitions live in Studio; characters start with `base_techniques` on their card. Analyst `technique.<catalog_id>.unlock` **true** adds a catalog move to `unlocked_techniques`; **false** removes it from that session list only (never strips card loadout). It never invents new technique names at runtime.

**Travel plans:** When you and an NPC agree on an ordered list of next stops, the **Analyst** can persist that queue (`session_itinerary`). The narrator is not given hard rules about the queue — it follows recent `<history>` and the place in `<now>`. When plans change in dialogue (cancelled, skipped, “we’re not going”), the Analyst should emit `clear` or a new `set_stops`; `complete_stop` is for stops actually finished on-screen, not auto-guessed from scene moves.

---

## 7. Character DM Mode

1. On Home, click a character card (**Talk**) or finish Deploy if you still need a player name. Fresh installs already have **Crossing Gate** under Recent as the world example.
2. A private sandbox world is created (named `dm_<id>`). The character card, kit, lorebook, and the factions they belong to (with who those stand with and against) are copied. Occupancy stays off so extra people cannot walk in; sandbox lore search, analyst, and memory stay on.
3. Play as normal. Event-sourced memory for this chat (milestones, relations) is stored on the sandbox session. The analyst may mint scene places into the sandbox `locations.json`. Lore promotion writes the sandbox `world.json`.
4. The sandbox is deleted when you delete the save.

Character DM is a sandbox, not a lighter quality mode. Inventory, techniques, rules, memory, and story evolution stay on. Occupancy cannot walk extra people in from another pack.

---

## 8. Sessions and Saves

Desktop installs keep sessions in the app data folder: `%APPDATA%\ElephantTavern` on Windows, `~/Library/Application Support/ElephantTavern` on macOS. A source checkout uses `saves/` in the repo unless `ELEPHANTTAVERN_DATA_DIR` is set. The database file is `saves/engine.db` inside that data folder.

- **Auto-save:** Every turn writes the session to disk.
- **Load:** From the Home screen, click an existing session card.
- **Export:** From the session header → Export. Produces a portable JSON bundle.
- **Import ElephantTavern session JSON:** Home drop, or the existing session import file picker.
- **Import chats:** see [§9](#9-importing-chats-and-cards).
- **Rename:** Click the session title to edit it inline.
- **Continue saved branch:** Session cards show branch labels if forked; click to resume.

> **Note:** Saves and session memory live in `saves/engine.db`. If you delete that file, the chats and their history are gone.

### Automatic backups

Once a day, the app copies your stories, worlds, characters, portraits, music and settings into `backups/` inside the data folder. It does the same before a new version first opens your data. The seven newest automatic copies are kept; the ones you make with **Back up now** stay until you delete them. API keys and phone pairings are not copied.

**Settings → Backups** lists them. **Bring back stories** replaces only the stories. **Bring back everything** also replaces worlds, characters and settings. Then close the app and open it again: that is when it happens. What you had before is kept as a backup too, so you can go back.

If the stories file is damaged or missing, Home says so and leads you there.

These copies are on the same disk as your stories. If the disk fails, they are gone too, so also do this now and then:

### Back up everything

1. Quit ElephantTavern. Closing its last browser page quits it after a few seconds. A copy made while it is running can miss the latest turns.
2. Copy the whole data folder somewhere safe. It holds saves, worlds, characters, portraits, settings, and the automatic backups. A copy of `engine.db` alone does not include worlds or characters.

The folder also holds `.env`, which contains your API keys. Do not share a backup without removing that file.

**To restore:** quit the app, rename the current data folder, put the copy in its place under the original name, and start the app.

### Move one chat or one world

- A chat: session header → **Export**, then import the JSON file on the other computer. Its memory comes with it. For a Talk chat that is everything. For Play in a world you made, move the world too.
- A world: export it from Studio as an `.etw` file, then import that. Its characters come with it, and its music when it is stored with the world. A world can hold 500 MB; a bigger one is not exported.
  - If you already have a character with the same id but a different card, your card stays as it is and the imported world gets its own copy of the one it came with.
  - A technique, item, or library track with the same id stays yours, and the imported world uses yours. The import message names them.

---

## 9. Importing chats and cards

Home and Studio share the same Import modal. The top-bar **+** is Import. Drop files on Home, or use **Import** on the Characters shelf.

**SillyTavern folder (host):** Top-bar **+** → SillyTavern folder, Home → **Bring SillyTavern**, or Import → **SillyTavern folder**. Paste the SillyTavern install or `data\default-user` (or use Browse). Scan lists cards, chats, lore, and personas, and it lists what will stay behind before you confirm. After import, the same screen stays open: **Came in** (people, chats, lore books, personas) and **Stayed behind** (instruct presets, context presets, regex scripts, World Info scripts, swipe alternatives, extensions, and group chats, with a count when the folder has them). Those extras are not imported and do not run. Chat text stays in the log. It does not set inventory, health, or location. **Also add to a world** is optional (default **None**) and also links people into that world. SillyTavern extensions stay in the source folder and do not run. Generic ZIP is not a product path. The only archives Import chat reads are a **Character.AI GDPR ZIP** and a **Backyard `.byaf`**. Single-file drop still works for one card or chat, and that result says the same limit: the log is text, not inventory, health, or location. Swipes, regex, and scripts in a SillyTavern chat file stay behind.

**Obsidian vault (host):** Top-bar **+** → Obsidian vault, or Import → **Obsidian vault**. Paste the vault folder and pick which world the notes belong to. Wikilinks, tags, and aliases are the search keys. Obsidian does not have to be open. The notes stay prompt material.

**SillyTavern / Chub cards (PNG / JSON):** V1 JSON and V2–V3 PNG cards ingest into the library the same way Studio Character Import always did. Chub uses this card format; you do not need a converter. Lorebook on the card maps. Talk from Home after import.

**SillyTavern / Chub chats:** Export a chat as JSON/JSONL (`data/chats/<char>/<file>.jsonl`, or Chub’s ST JSONL). User lines become `user_action` panels (markup kept). Character lines become narration/dialogue panels (lossy). The result is a Character DM session with isolated memory. Swipes, regex, World Info scripts, and other extras are dropped. Lorebook belongs on the card, not on the chat log.

**Character.ai (CAI Tools JSON or GDPR ZIP):** Export chats with [CAI Tools](https://github.com/irsat000/CAI-Tools) transferable JSON (`histories` → `msgs` with `src.is_human` and `text`), or drop the emailed Character.AI GDPR `.zip`. Both become Character DM sessions. A GDPR archive can hold many chats: preview lists titles, then you pick which to import (up to 40). Import will not silently take the first 40 from a huge dump. Character definitions are usually thin (name only). Import creates a stub card plus history; drop a PNG or paste a definition in Studio if you have one. Live C.ai scrapes are not supported. Generic ZIP files are still rejected.

**Janitor:** Chat Downloader JSON (`{role, content}` arrays, or a wrapper with `chat` / `messages` and `is_bot`) imports as a Character DM session. Personality is usually missing; drop a card if you have one.

**Backyard:** `ChatItems` JSON (`input` / `output` pairs) or a `.byaf` ZIP (`manifest` + character + `scenarios[].messages`). `.byaf` persona text can land on a stub card. Same picker as GDPR when an archive has many scenarios. Backgrounds, swipes, and model settings are skipped.

**Other chat JSON / transcripts:** Import chat also sniffs OpenAI-style `{messages:[{role,content}]}`, ChatGPT export `mapping`, ShareGPT `conversations`, Agnai-style `msg`/`handle`, line-delimited JSONL of those objects, and a plain `Name: text` transcript (`.txt` / `.md`). Same Character DM session result. Live scrapes and arbitrary ZIP dumps are not a product path.

Imported history is playable and searchable (FTS on turns). It is not shared world memory and it is **not** HUD/mechanics truth (inventory, HP, injuries, NPC mood stay untouched). After import, ElephantTavern asks whether to **scan** the chat into the character's private sandbox memory (relationship notes, milestones, relations, and that session's own event-sourced memory) so Talk can remember. Scan does not hydrate combat or inventory from the transcript. Choose **Not now** to keep history only.

---

## 10. Prompt size (local and API)

ElephantTavern does not use off / moderate / aggressive prompt presets. Every
turn still runs the same systems (rules check, NPC planner, narrator, analyst, memory,
lore). The Story model's context window decides how *much* of each block is
sent: shorter history, compact instructions, thinner retrieval. Caps never go
to zero to “save context.”

Settings → Models → Token budget is an expert ceiling for large API windows (history
turns, lore share, a 24k-character narrator cap). Small local models are
fitted automatically and do not need those fields turned down.

### Model lists (Settings → Models)

On the **computer that runs the engine**, each provider row can **refresh** its model list from the provider API (OpenRouter, OpenAI, Groq, and others). Lists are fetched server-side using your saved keys, cached for about twelve minutes, and shown in a searchable dropdown — similar to SillyTavern’s Connect → model list. If a key is missing, the UI falls back to saved defaults until you add a key and refresh.

**OpenRouter auto:** choose `openrouter/auto` as the primary model and OpenRouter picks a model per prompt. Prefer this for **Narrator**; avoid it on structured JSON jobs (Analyst, Intent, Referee, Classifier) where a fixed model is more reliable.

**OpenRouter fallback stack:** when the provider is OpenRouter, **Add OpenRouter fallback model** builds an ordered list sent as OpenRouter’s `models[]` array (rate limits and provider errors try the next slug in one request). That is separate from ElephantTavern’s **next provider row** (for example Groq after OpenRouter), which still runs if the whole OpenRouter hop fails.

World JSON may still include `system_runtime.token_economy` as a numeric overlay
(`rag_max_chars`, and so on). A legacy preset string such as `"moderate"` is
ignored.

---

## 11. Music Moods

Each turn, the engine sets **music mood** from simulation state (combat flag and scene mode), not from narrator output. Values you may see:

- `downtime` — no active combat and not in a social scene
- `combat` — combat is active or the turn is a combat scene
- `social` — a dialogue or social scene without active combat

**In the play UI:** with **Smart BGM** enabled (session preferences) and linked tracks that carry mood tags, ElephantTavern can auto-select a matching track from the world / library catalog. Mood does not change simulation rules — it drives ambiance only.

---

## 12. Feedback System

After any turn you can type `/good` or `/bad [note]`. Use `/good 12` (or `/good @12`) to rate a past turn; the composer suggests recent turns.

- Ratings default to **this save**. Add `world` (`/good world`) to store a default shared by saves in that world.
- After a few ratings (default three), a small background model writes a few style bullets (what to do or avoid). The narrator also sees one or two raw liked lines. Disliked narration text is not pasted verbatim, only fed into that summary step.
- `/bad` is input to that summary only, so the summary does not copy patterns you disliked.
- `/good refresh` forces a new summary. Look → Presentation can turn steering off or ignore world defaults. The model is Settings → Models → Style notes.

This is prompt steering, not model training.

---

## 13. Providers and content

ElephantTavern does **not** add a host-side NSFW or morality filter. The only narration “safety” pass strips **defeated-NPC dialogue**. World `forbidden_words` are **style clichés**, not themes.

Your **provider** may still refuse or mute:

- **Gemini:** SDK safety is fixed to **least restrictive** (`BLOCK_NONE`). ElephantTavern does not add a host-side filter. Google can still apply account or model limits.
- **OpenAI / Anthropic / Groq / OpenRouter:** each has its own policy. BYOK does not repeal it.
- **Local Ollama:** uncensored only if the weights are.

Route conflict/romance play to local models or an uncensored OpenRouter model. The kernel prompt is not a jailbreak; player-boundary LAW_1 stays.

---

## 14. Troubleshooting

| Symptom | Likely cause | Fix |
|---------|-------------|-----|
| System note: technique on cooldown | The move was not charged | The scene still plays; wait the stated turns before it spends energy |
| Narration doesn't mention an item you have | Item not in `state.inventory` | Use Studio to add it |
| NPC keeps repeating the same action | History loop in intent prompt | `/bad` notes the pattern for the next style summary |
| "No narration block returned." / empty turn error | Model returned empty or failed output | Click **Regenerate**; check API keys / cooldowns in Settings; empty turns are no longer committed as fake narration |
| Session memory seems to forget past events | Search index may be inconsistent | Stop the app, start it again, and retry the chat. The engine checks and repairs that index on startup |
| Phone shows “Pair this phone” | Device is on LAN without a pairing token | Scan Settings → Phone on the PC, or paste the code |
| Phone warns the connection is unsafe / not private | Desktop pairing is HTTPS with this computer's certificate | Continue, or install **iOS profile** / **Certificate** from Settings → Phone, then reopen the link |
| Phone loads then APIs fail / 403 | Token missing, expired, or revoked | New code on the PC, scan again; revoke unused devices in Settings → Phone |
| Windows SmartScreen blocks Setup | The build is unsigned | **More info** → **Run anyway** |
| The app disappears after the browser closes | Closing the last ElephantTavern page quits the engine | Open ElephantTavern again. A refresh does not quit it |
| Phone cannot open the QR URL | Firewall / Public Wi-Fi / loopback bind | Keep Windows Firewall on. Allow ElephantTavern on **Private** (installer rule `ElephantTavern Phone Access`, TCP 8443). Dev: allow Node.js Private. Same Wi-Fi, not guest/AP isolation. Desktop must not use `--host 127.0.0.1` |
| Phone says pairing needs HTTPS | Opened an HTTP Wi-Fi page | Scan the QR again (`https://…:8443`). Install **Certificate** / **iOS profile** from Settings → Phone on the computer if the phone refuses the cert. |
| Settings says listening but phone fails | Local TCP probe cannot see firewall | Same as above — `listening` is not “phone reachable” |
| Model returns garbage in streaming mode | Provider streaming misconfiguration | Try again; switch narrator provider or disable stream fallback in dev tools |

---

*Install: [INSTALLER.md](./INSTALLER.md). Bundle layout: [WORLD_BUNDLE_REFERENCE.md](./WORLD_BUNDLE_REFERENCE.md).*
