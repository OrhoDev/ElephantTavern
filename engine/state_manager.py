"""
Engine core: authoritative world/character state for ElephantTavern.

Design wedge (vs. prose-only chat UIs): HP, CE, techniques, cooldowns, and world
JSON are loaded here and enforced in Python (see chat.process_turn). The LLM
narrates; it does not own the save file. Lane M (techniques) uses an FTS5/BM25
retriever; Lane A (canon lore) uses the Narrative Context Engine.
"""

import json
from pathlib import Path

from engine.universe_manager import apply_universe_to_character, get_universe_state
from engine.technique_retrieval import TechniqueRetriever
from engine.dialogue_bank import DialogueExchangeBank
from engine.catalog_resolve import resolve_items_catalog, resolve_techniques_catalog
from engine.inventory import ensure_state_inventory
from engine.memory_store import ensure_schema, bootstrap_world_to_db, get_entity_id_by_name
from engine.nce import NceEngine, NceInjectionResult


ROOT_DIR = Path(__file__).parent.parent


def _normalize_techniques_dict(raw: dict) -> dict:
    """Studio may store structured technique objects; engine RAG expects name -> description string."""
    if not isinstance(raw, dict):
        return {}
    out = {}
    for name, val in raw.items():
        if isinstance(val, str):
            out[name] = val
        elif isinstance(val, dict):
            desc = (val.get("description") or "").strip()
            cost = (val.get("cost") or "").strip()
            req = (val.get("requirements") or "").strip()
            parts = [desc]
            if cost:
                parts.append(f"Cost: {cost}")
            if req:
                parts.append(f"Requirements: {req}")
            out[name] = "\n".join(p for p in parts if p)
        else:
            out[name] = str(val)
    return out


def _flatten_world_json_sections(wr: dict) -> dict:
    """Merge nested `sections` from Studio/RAG saves into flat string fields for retrieval."""
    if not isinstance(wr, dict):
        return {}
    merged = dict(wr)
    sec = merged.pop("sections", None)
    if isinstance(sec, dict):
        for sk, sv in sec.items():
            if isinstance(sv, str) and sv.strip():
                key = sk if str(sk).startswith("chunk_") or str(sk).startswith("studio_") else f"section_{sk}"
                merged[key] = sv
    return merged


class StateManager:
    def __init__(self, world_name="jjk", enable_retriever=True):
        self.world_name = world_name
        self.world_path = ROOT_DIR / "worlds" / world_name
        
        self.characters = self._load_characters()
        self.techniques = self._load_techniques()
        self.items_catalog = resolve_items_catalog(self.world_name)
        wr = self._load_json("world.json")
        if not isinstance(wr, dict):
            wr = {}
        wr = _flatten_world_json_sections(wr)
        # Lorebooks are NOT merged into `world_rules` anymore — that feed went
        # exclusively to the narrator via legacy injection paths and produced
        # double exposure with NCE. They still bootstrap into the deterministic
        # state DB on first load, and the NCE compiler reads them directly off
        # disk for canon retrieval. `self.world_rules` is `world.json` only and
        # exists to back `_baseline_world_rules_text` when NCE is unavailable.
        self.world_rules = dict(wr)
        self.examples = self._load_json("examples.json")
        self.config = self._load_json("config.json")
        self.universe = get_universe_state(world_name)
        # Lane M — techniques only, FTS5/BM25 (no Ollama). `world_rules` live on
        # the state for legacy bootstrap / fallbacks but are NOT indexed here;
        # Lane A canon retrieval is owned by `self.nce`.
        self.retriever = TechniqueRetriever(self.techniques, self.config) if enable_retriever else None
        self.dialogue_bank = DialogueExchangeBank(self.world_path, self.characters, self.config)
        self._referenced_entity_index = None

        # Lane A — Narrative Context Engine (NCE)
        self.nce: NceEngine | None = None
        if enable_retriever:
            try:
                self.nce = NceEngine.load(self.world_path, world_config=self.config)
            except Exception as exc:
                print(f"[NCE] failed to load index for world '{world_name}': {exc}")
                self.nce = None

        # State Layer Bootstrap
        ensure_schema()
        if not get_entity_id_by_name(world_name):
            print(f"[state] Bootstrapping deterministic state for world '{world_name}'...")
            bootstrap_world_to_db(world_name, wr, self.characters)

    def _load_json(self, filename):
        file_path = self.world_path / filename
        if not file_path.exists():
            return {}
        with open(file_path, "r", encoding="utf-8") as f:
            return json.load(f)

    def _load_characters(self):
        """Merge world character stubs with global library records (same as Studio/home catalog)."""
        from engine import character_storage as cs
        from engine.studio.library_manager import load_character

        cs.migrate_monolithic_if_needed()
        out: dict = {}
        for cid in cs.list_world_character_ids(self.world_name):
            stub = cs.load_world_entry(self.world_name, cid)
            if isinstance(stub, dict) and stub.get("is_override"):
                out[cid] = stub
                continue
            if isinstance(stub, dict) and (stub.get("name") or stub.get("personality")):
                if not cs.is_world_stub_entry(stub):
                    out[cid] = stub
                    continue
            full = load_character(self.world_name, cid)
            if full:
                out[cid] = full
            elif isinstance(stub, dict) and stub and not cs.is_world_stub_entry(stub):
                out[cid] = stub
        return out

    def _load_techniques(self) -> dict:
        """Resolve techniques (library + per-world overrides, or legacy world file)."""
        return _normalize_techniques_dict(resolve_techniques_catalog(self.world_name))

    def _merge_lorebooks_into_world_rules(self, world_rules: dict) -> dict:
        """
        Legacy: append character card lorebooks (worlds/<id>/lorebooks/*.json)
        as extra `world_rules` sections. Kept for DB bootstrap and the
        deterministic `_baseline_world_rules_text` fallback only — the narrator
        and referee both go through `self.nce` (Lane A) for canon retrieval.
        """
        merged = dict(world_rules)
        lb_dir = self.world_path / "lorebooks"
        if not lb_dir.is_dir():
            return merged
        for path in sorted(lb_dir.glob("*.json")):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    data = json.load(f)
            except (OSError, json.JSONDecodeError):
                continue
            if not isinstance(data, dict):
                continue
            entries = data.get("entries")
            if not isinstance(entries, list) or not entries:
                continue
            blocks = []
            for ent in entries:
                if not isinstance(ent, dict):
                    continue
                if not ent.get("enabled", True):
                    continue
                keys = ent.get("keys")
                if keys is None and ent.get("key") is not None:
                    keys = [ent["key"]]
                if not isinstance(keys, list):
                    keys = []
                keys = [str(k).strip() for k in keys if str(k).strip()]
                content = (ent.get("content") or "").strip()
                if not content:
                    continue
                key_line = ", ".join(keys) if keys else "(no keys)"
                blocks.append(f"[Keywords: {key_line}]\n{content}")
            if blocks:
                section_key = f"lorebook:{path.stem}"
                merged[section_key] = "\n\n---\n\n".join(blocks)
        return merged

    def get_character(self, name):
        """Retrieve a character by exact or partial name."""
        name = name.lower().strip()
        found_char = None

        if name in self.characters:
            found_char = self.characters[name]
        else:
            for rk, char_data in self.characters.items():
                if str(rk).lower() == name:
                    found_char = char_data
                    break
            if found_char is None:
                for key, char_data in self.characters.items():
                    if not isinstance(char_data, dict):
                        continue
                    display = (char_data.get("name") or "").strip().lower()
                    if display and name in display:
                        found_char = char_data
                        break

        if found_char and not isinstance(found_char, dict):
            found_char = None
        if found_char:
            if "stats" not in found_char.setdefault("state", {}):
                math_cfg = self.config.get("system_math", {})
                max_hp = math_cfg.get("base_max_health", 100)
                max_energy = math_cfg.get("base_max_energy", 100)
                
                all_techs = found_char.get("base_techniques", []) + found_char["state"].get("unlocked_techniques",[])
                overrides = math_cfg.get("trait_overrides", {})
                
                for tech in all_techs:
                    if tech in overrides:
                        max_hp = overrides[tech].get("max_health", max_hp)
                        max_energy = overrides[tech].get("max_energy", max_energy)
                        
                found_char["state"]["stats"] = {
                    "hp": max_hp, "max_hp": max_hp,
                    "energy": max_energy, "max_energy": max_energy
                }
                found_char["state"]["cooldowns"] = {}
                
            # Apply universe-level progression overrides
            found_char = apply_universe_to_character(self.world_name, found_char)
            ensure_state_inventory(found_char, self.items_catalog)

        return found_char

    def get_technique_details(self, technique_list):
        """
        Fetch technique descriptions using prefix matching logic.
        For each Root technique, also fetch all sub-techniques that start with "Root:".
        """
        details = []
        
        for root_name in technique_list:
            # Add the Root technique itself
            root_desc = self.techniques.get(root_name)
            if root_desc:
                details.append(f"**{root_name}**: {root_desc}")
            
            # Add all sub-techniques with this Root prefix
            for tech_key, tech_desc in self.techniques.items():
                if tech_key.startswith(f"{root_name}:"):
                    details.append(f"**{tech_key}**: {tech_desc}")
        
        return "\n".join(details)

    def retrieve_knowledge(self, query_text, allowed_techniques, top_k=None, max_chars=None):
        """Return ranked knowledge snippets for prompt injection."""
        if not self.retriever:
            return []
        if top_k is not None and int(top_k) <= 0:
            if self.retriever:
                self.retriever.last_debug = {
                    "enabled": True,
                    "reason": "token_economy_rag_top_k_zero",
                    "top_k": int(top_k),
                }
            return []
        return self.retriever.retrieve(
            query_text, allowed_techniques, top_k=top_k, max_chars=max_chars
        )

    def get_retrieval_debug(self):
        if not self.retriever:
            return {}
        return self.retriever.last_debug

    def select_dialogue_exchanges(self, active_ids, state, tier, query_text, economy=None):
        if not self.dialogue_bank:
            return []
        return self.dialogue_bank.select(active_ids, state, tier, query_text, economy=economy)

    def get_dialogue_bank_debug(self):
        if not self.dialogue_bank:
            return {}
        return self.dialogue_bank.last_debug

    def run_lore_context(
        self,
        history,
        scene,
        extras=None,
        active_state=None,
        max_token_budget=None,
    ) -> "NceInjectionResult | None":
        """
        Lane A canon retrieval. Returns None when NCE is disabled or unavailable
        so that callers can fall through to the deterministic baseline.
        """
        if not self.nce:
            return None
        return self.nce.run_turn(
            history=history,
            scene=scene or "",
            extras=extras,
            active_state=active_state or [],
            max_token_budget=max_token_budget,
        )

    def run_retrieval_bundle(
        self,
        *,
        query_text,
        allowed_techniques,
        rag_top_k=None,
        rag_max_chars=None,
        active_ids=None,
        dialogue_state="downtime",
        dialogue_tier="tier3",
        dialogue_economy=None,
        history=None,
        scene="",
        extras=None,
        active_state=None,
        nce_budget_chars=None,
    ):
        """
        Unified retrieval fan-out for one turn.

        This keeps all retrieval lanes on one code path so prompt assembly does
        not duplicate per-lane setup and query derivation.
        """
        retrieved = self.retrieve_knowledge(
            query_text,
            allowed_techniques,
            top_k=rag_top_k,
            max_chars=rag_max_chars,
        )
        retrieval_debug = self.get_retrieval_debug()

        nce_result = self.run_lore_context(
            history=history or [],
            scene=scene or "",
            extras=extras or [],
            active_state=active_state or [],
            max_token_budget=nce_budget_chars,
        )

        exchanges = self.select_dialogue_exchanges(
            active_ids=active_ids or [],
            state=dialogue_state,
            tier=dialogue_tier,
            query_text=query_text,
            economy=dialogue_economy or {},
        )
        dialogue_debug = self.get_dialogue_bank_debug()

        return {
            "retrieved": retrieved,
            "retrieval_debug": retrieval_debug,
            "nce_result": nce_result,
            "exchanges": exchanges,
            "dialogue_debug": dialogue_debug,
        }

    @property
    def referenced_entity_index(self):
        if self._referenced_entity_index is None:
            from engine.referenced_entities import ReferencedEntityIndex

            self._referenced_entity_index = ReferencedEntityIndex.build(self)
        return self._referenced_entity_index

    def invalidate_referenced_entity_index(self) -> None:
        self._referenced_entity_index = None

    def reload_lore_index(self) -> None:
        """Force a fresh NCE compile after card import or world.json save."""
        self.characters = self._load_characters()
        self.techniques = self._load_techniques()
        self.items_catalog = resolve_items_catalog(self.world_name)
        wr = self._load_json("world.json")
        if not isinstance(wr, dict):
            wr = {}
        self.world_rules = _flatten_world_json_sections(wr)
        if self.retriever:
            self.retriever = TechniqueRetriever(self.techniques, self.config)
        self.invalidate_referenced_entity_index()
        if not self.nce:
            try:
                self.nce = NceEngine.load(self.world_path, world_config=self.config)
            except Exception as exc:
                print(f"[NCE] reload failed: {exc}")
                self.nce = None
            return
        try:
            self.nce = NceEngine.recompile(self.world_path, world_config=self.config)
        except Exception as exc:
            print(f"[NCE] recompile failed: {exc}")
