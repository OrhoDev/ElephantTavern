# ElephantTavern — Remediation Plan

Recommended fix order after June 2026 audit. Each item includes effort, risk, and acceptance criteria.

---

## Sprint 0 — Critical Bugs (do first, blocks everything)

| ID | Work | Effort | Risk | Acceptance criteria |
|----|------|--------|------|---------------------|
| S0-1 | Fix slash-command `NameError` in pipeline preflight | S | Low | `/damage`, `/inv`, `/give` return 200 with panels; test added |
| S0-2 | Fix `memory_session_id` / `log_event` integer mapping | M | Med | `events` rows appear after turn 2+; embeddings scheduled |
| S0-3 | Ollama adapter respects routed `model` | S | Low | Settings Ollama model appears in Ollama logs |
| S0-4 | Merge `patch_latest` handlers; delete duplicate routes (first 500 lines of dupes) | M | Med | Edit turn N only changes turn N; OpenAPI loads; one route per path |
| S0-5 | Add `tenacity` to `requirements.txt` | S | Low | Fresh `pip install -r requirements.txt` imports engine |

**Sprint 0 exit:** All P0 bugs in `BUG_REPORT.md` closed; `pytest` green; manual slash + patch smoke test.

---

## Sprint 1 — Wiring Gaps (high-value, low-risk)

| ID | Work | Effort | Risk | Acceptance criteria |
|----|------|--------|------|---------------------|
| S1-1 | Persist `nce_active` in session save/load | S | Low | Reload mid-session preserves activation; test in `test_context_recall_nce.py` extended |
| S1-2 | Fix `AnalystLogs` revert URL (`API_BASE`) | S | Low | Revert works on :5173 dev setup |
| S1-3 | Fix `DeploymentPanel` systems reset (Lane R keys) | S | Low | Toggle survives world switch |
| S1-4 | Surface `prompt_budget` failures in diagnostics | S | Low | `diagnostics.waterfall_error` when allocate throws |
| S1-5 | Validate world slugs on all Studio write endpoints | M | Low | `../../etc` slug rejected with 400 |
| S1-6 | `GET /api/studio/portrait` — validate `char_id` like POST | S | Low | Invalid char id returns 400 |

---

## Sprint 2 — Wiring Gaps (medium complexity)

| ID | Work | Effort | Risk | Acceptance criteria |
|----|------|--------|------|---------------------|
| S2-1 | Frontend turn streaming (`stream: true` + NDJSON reader) | L | Med | Narration appears incrementally; fallback to non-stream |
| S2-2 | `GAME_SESSION` concurrency lock | M | Med | Prefs update during turn does not corrupt context |
| S2-3 | Wire Settings `classifier` task OR remove from UI | M | Low | No misleading Settings row |
| S2-4 | Implement or remove `summarizer` task | M | Low | Chronicle memos or task removed from defaults |
| S2-5 | `loadSession` / `fetchSessionsOnMount` error UX | S | Low | User sees toast on failure |
| S2-6 | `MangaPage` respects `chapter_turns` | S | Low | Chapter splash matches prefs |
| S2-7 | `studio_analyst.py` use routed model not hardcoded qwen | S | Low | Studio AI assist uses Settings |

---

## Sprint 3 — Feature Completion

| ID | Work | Effort | Risk | Acceptance criteria |
|----|------|--------|------|---------------------|
| S3-1 | Split `api/__init__.py` into routers (`settings`, `studio`, `play`, `keys`) | L | Med | File < 1000 lines per module; all tests pass |
| S3-2 | Embedding health indicator in Settings | M | Low | Shows active provider + probe result |
| S3-3 | Slash command help UI (wire `showCommandHelp`) | M | Low | `?` or `/` shows descriptions |
| S3-4 | Session export error handling | S | Low | Failed export shows message |
| S3-5 | Reduce `/api/api_status` poll frequency or websocket | M | Low | 50% fewer poll requests during play |
| S3-6 | Document and test Character DM `memory_isolated` guarantees | M | Low | Test proves no global memory writes |

---

## Deferred / Won't Fix (for now)

| Item | Reason |
|------|--------|
| Full multi-user auth | Out of scope — local single-player design |
| OpenRouter provider | Not implemented; no env key in `.env.example` |
| SillyTavern feature parity | Explicit non-goal |
| Remove all `worlds/dm_*` sandboxes from repo | Runtime data; gitignore candidate only |
| HybridRetriever `world_rule` dead branch | Low impact; remove in refactor |

---

## Suggested timeline

- **Week 1:** Sprint 0 (P0)  
- **Week 2:** Sprint 1  
- **Week 3–4:** Sprint 2  
- **Ongoing:** Sprint 3 as maintenance window allows  

---

## Verification checklist (run after each sprint)

```text
[ ] pytest tests/ -q
[ ] npm run start — API binds :8000, UI :5173
[ ] Settings → Embeddings loads (no 404)
[ ] Deploy → Launch → 3 turns → diagnostics populated
[ ] /damage and /inv return panels
[ ] Edit non-latest turn → only that turn changes
[ ] Analyst revert in dev mode succeeds
```
