# Narration style and model routing

This chapter documents how ElephantTavern steers narrator prose, what we retired from early tier-based few-shots, and what we adopted from SillyTavern-style tooling without copying their full prompt stack.

## Retired: tier-keyed `examples.json`

Early worlds shipped `worlds/<id>/examples.json` with keys such as `downtime`, `tier1`, `tier2`, and `tier3`. Each entry held an `input` / `output` pair meant to teach narration intensity (social vs kinetic vs ultimate beats).

**Why it failed in production**

- Vignettes taught **plot and cast**, not just JSON marker shape. Weak models copied scenarios (wrong roster, wrong fight).
- A separate keyword tier detector (`_detect_tier`) in the system prompt path was never wired to the live pipeline; play tier comes from **DPR** (`tier2` combat / `tier3` social) only.
- Runtime few-shot was later restricted to a **generic format-only** example; world entries became Studio-only baggage.

Archived samples live in [`retired-tier-narrator-examples.json`](./retired-tier-narrator-examples.json). Existing `worlds/*/examples.json` files may remain on disk but are **ignored** at runtime.

**Do not confuse with prompt-budget “tier1/2/3”** in `engine/prompt_budget.py`: those names measure **token waterfall** slices (history vs dialogue bank vs remainder), not combat intensity.

## Current narration style model

| Layer | Source | Role |
|-------|--------|------|
| World voice | `config.json` `system_directive`, `narrator_style` | `<world_narrator_orders>` in cached system prompt |
| Scene protocol | DPR social vs combat | `library.yaml` social / combat / dramatic blocks |
| House constraints | `library.yaml` kernel + style | Player autonomy, state grounding, anti-inventory prose |
| Per-NPC diction | `speech_style` on profile | Always on for roster members in `<active_entities>` |
| Spoken cadence | `mes_example` / `example_dialogue` | `<voice_reference>`: always on for Character DM; gated in world Play (addressed, intent plan, recent, or unheard) |
| Format demo | Generic spliced few-shot | Marker + `dialogue[]` shape only; optional on repetition reprime |
| Continuity | Role-tagged `<history>` | Strongest style signal; replaces frozen “style_sample” |
| Player steering | `/good` `/bad` → `style_steering_cache` | `<style_steering>`: summarizer bullets plus raw liked pairs. `/bad` excerpts are summarizer input only |

Authors should invest in **world narrator orders** and **character speech_style + example dialogue**, not tier slots in `examples.json`.

## SillyTavern comparison (what we took and skipped)

**Their strengths (roleplay frontend)**

- **Example dialogues** (`mes_example`) are pushed out of context as chat fills; group chats default to **swap character cards** (only the active speaker’s card).
- **Post-history instructions** and **Author’s Note** sit near the bottom of the prompt for late style control.
- **OpenRouter** requests expose `repetition_penalty`, provider `order`, and `models` fallback routes.

**Our fit (simulation engine)**

- We keep a **multi-stage turn** (referee, intent, narrator, analyst). One chat completion cannot replace that.
- We **gate** card example lines like ST push-out: idle NPCs drop from `<voice_reference>` once narrator history names them.
- We use **task-based** `engine/llm_router` (narrator vs analyst chains, cooldowns, structured output tiers), not ST’s single `chat_completion_source` switch.

**Cherry-picks in code**

- **OpenRouter `repetition_penalty`** on narrator calls (light default when provider is OpenRouter) to reduce phrase looping without new Prompt Manager UI.
- **Already present:** OpenRouter multi-model route via `or_model_route` / `models` array in settings.

**Explicitly not ported**

- Per-model instruct/context preset matrices (`Llama 4 Instruct.json`, etc.).
- Prompt Manager drag-order UI, jailbreak slots, group “join all character cards” mode.
- ST’s provider-preference UI beyond our existing route stack.

## Model catalogs vs manual model lists

- **Dynamic:** OpenRouter and most OpenAI-compat hosts use `GET /models` (`engine/model_catalog.py`); Ollama is probed live.
- **Static fallbacks:** Curated lists when fetch fails or no API key (same maintenance burden as ST git updates, smaller surface).
- **Routing:** Assignments per task in SQLite; OpenRouter can list fallback model slugs on the primary assignment.

See also [`docs/architecture/TECHNOLOGY_BENCHMARK_2026.md`](../architecture/TECHNOLOGY_BENCHMARK_2026.md) for operational gaps (eval harness, durable turns).
