# Architecture Audit Prompt

Paste the block below to an agent working in this repository. It assumes
`docs/architecture/KNOWN_DEFECTS.md` and the other files in `docs/architecture/` exist.

Run it in phases. Do not ask one agent to do all four phases in one pass — the output
degrades into a summary of the input.

---

## Phase 1 — Remediation design (read-only)

```
You are auditing ElephantTavern, a local-first AI roleplay simulation engine
(Python/FastAPI, SQLite, React). Its core promise: the LLM narrates, but Python and
SQLite own simulation truth.

Read first, in order:
  docs/architecture/AGENT_ARCHITECTURE.md
  docs/architecture/KNOWN_DEFECTS.md
  docs/architecture/DATABASE_AND_STATE.md

KNOWN_DEFECTS.md contains twelve defects already verified against source. Do not
re-litigate whether they exist. Your job is to design the fix.

The register identifies four root causes behind most defects:
  1. No durable turn identity (immutable turn ID, state revision, generation)
  2. Non-atomic state commit spread across stores and transactions
  3. Silent failure defaults (bare except, permissive fallbacks)
  4. Provider capability assumed before the provider is known

Produce a remediation design that fixes the CAUSES, not the twelve symptoms. For each
of the four themes, deliver:

  - The concrete mechanism you propose, named against real modules and functions in
    this repo. Not "add a transaction layer" — say which function becomes the single
    commit point and what its signature is.
  - Every call site that must change, with file paths.
  - What breaks in existing saves, and the migration or compatibility path. Real users
    have existing engine.db files; a design that orphans them is a failed design.
  - The blast radius on: Character DM isolation, branch lineage, rewind, regeneration
    drafts, and the deferred analyst.
  - What you deliberately are NOT changing, and why.

Sequence the work so each step is independently shippable and leaves the engine in a
working state. State which defects each step closes.

Constraints:
  - Preserve the local-first, single-player-per-process deployment model. Do not
    propose a distributed workflow engine, an external vector database, or an agent
    framework.
  - Keep SQLite.
  - Do not propose fixes whose only verification is "it looks right."

Where the right answer depends on a product decision the code cannot settle — for
example, whether replay must reconstruct all mechanics or whether checkpoints become
the sole authority at a tight interval — present the tradeoff and recommend one. Do
not silently pick.

Read-only. Produce the design; change nothing.
```

---

## Phase 2 — Failing tests first (writes tests only)

```
Using docs/architecture/KNOWN_DEFECTS.md, write tests that FAIL against current code
and will pass once each defect is fixed. Follow the conventions in tests/ and the
existing fixtures in tests/conftest.py.

Priority order: D1, D2, D3, D8, D9, D10.

Requirements per test:
  - Assert full materialized simulation state, not a single field. Comparing only HP
    is what let D2 survive. Compare characters, inventory, cooldowns, statuses, scene,
    combat state, relations, and chronology.
  - Drive the real code path. Do not reimplement pipeline or replay logic inside the
    test.
  - Name the defect ID in the docstring.
  - Make the failure message state what diverged, not just that it diverged.

For D1 specifically: play to a checkpoint turn, let the deferred analyst commit,
reload, and assert equality with pre-reload state.

For D2: play a run that spends energy, sets and decrements cooldowns, applies and
expires a status, and mutates inventory across a checkpoint boundary. Assert
reload equals continuous play.

For D8 and D9: prove the race rather than describing it — concurrent turn submission,
and a retry after a simulated mid-stream failure, must not double-apply mechanics.

Report which tests fail and the exact divergence each one surfaces. Do not fix the
production code in this phase.
```

---

## Phase 3 — Implementation

```
Implement the approved remediation design from Phase 1, one shippable step at a time.
The Phase 2 tests define done.

Rules:
  - Fix causes. If you find yourself special-casing a symptom, stop and say so.
  - No bare `except` that swallows a fault into a permissive default. If a fault must
    be tolerated, log it and make the degraded state visible to the caller. D5 and D10
    both exist because a failure was silent.
  - Every state mutation you touch must have exactly one declared authority.
  - Update docs/architecture/ in the same change when an invariant moves.
  - Run the full test suite, not just your new tests.

After each step, report: what changed, which defects are now closed, which tests flipped
to passing, and what regressed.
```

---

## Phase 4 — Adversarial review (read-only)

```
A remediation of the defects in docs/architecture/KNOWN_DEFECTS.md has been
implemented. Your job is to find where it is wrong or incomplete.

Specifically hunt for:
  - Defects marked closed whose root cause is still reachable by another path.
  - New silent-failure paths introduced by the fix.
  - Concurrency guards that protect the common case but not load-during-turn,
    rewind-during-analyst, or branch-during-stream.
  - Migration paths that corrupt or orphan existing engine.db saves.
  - Character DM isolation leaks introduced by new shared state.
  - Tests that assert the implementation rather than the behavior — a test that passes
    because it mirrors the code it tests is worse than no test.

For each finding give the file, line, the exact interleaving or input that triggers it,
and the user-visible consequence. Read-only.
```

---

## Notes on running this

**Do not merge the phases.** An agent asked to audit and fix in one pass will produce a
plausible narrative and shallow changes.

**Phase 2 before Phase 3 is the important ordering.** Most of this register describes
state that is wrong only after a reload — exactly the class of bug that "I tested it and
it worked" never catches.

**The register is input, not scripture.** If Phase 1 finds a defect entry is wrong, that
is a valid and useful result. Update `KNOWN_DEFECTS.md` rather than working around it.
