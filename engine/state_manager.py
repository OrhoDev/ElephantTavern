"""
Engine core: authoritative world/character state for ElephantTavern.

Design wedge (vs. prose-only chat UIs): HP, CE, techniques, cooldowns, and world
JSON are loaded here and enforced in Python (see ``TurnPipeline.run``). The LLM
narrates; it does not own the save file. Lane M (techniques) uses an FTS5/BM25
retriever; Lane A (canon lore) uses the Narrative Context Engine.
"""

import json
from pathlib import Path

from engine.technique_retrieval import TechniqueRetriever
from engine.dialogue_bank import DialogueExchangeBank
from engine.catalog_resolve import (
    resolve_items_catalog,
    resolve_status_catalog,
    resolve_techniques_catalog,
)
from engine.catalog_text import technique_prompt_map
from engine.character_vitals import ensure_character_stats
from engine.inventory import ensure_state_inventory
from engine.memory_store import (
    bootstrap_world_to_db,
    ensure_schema,
    get_entity_id_by_name,
    sync_world_rules_to_db,
)
from engine.nce import NceEngine, NceInjectionResult
from engine.paths import data_root

ROOT_DIR = data_root()


def _normalize_techniques_dict(raw: dict) -> dict:
    """id -> prompt string for injection. Catalog objects stay on ``techniques_catalog``."""
    return technique_prompt_map(raw if isinstance(raw, dict) else {})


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
        raw_techs = resolve_techniques_catalog(self.world_name)
        self.techniques_catalog = raw_techs if isinstance(raw_techs, dict) else {}
        self.techniques = _normalize_techniques_dict(self.techniques_catalog)
        self.items_catalog = resolve_items_catalog(self.world_name)
        self.status_catalog = resolve_status_catalog(self.world_name)
        wr = self._load_json("world.json")
        if not isinstance(wr, dict):
            wr = {}
        wr = _flatten_world_json_sections(wr)
        # world_rules = world.json only; lorebooks are NCE/compiler canon, not merged here.
        self.world_rules = dict(wr)
        self.config = self._load_json("config.json")
        # Lane M - technique BM25 (canon lore is Lane A / NCE).
        self.retriever = (
            TechniqueRetriever(
                self.techniques_catalog,
                self.config,
                items=self.items_catalog,
                statuses=self.status_catalog,
            )
            if enable_retriever
            else None
        )
        self.dialogue_bank = DialogueExchangeBank(self.world_path, self.characters, self.config)
        self._referenced_entity_index = None

        # Lane A - NCE
        self.nce: NceEngine | None = None
        if enable_retriever:
            try:
                self.nce = NceEngine.load(self.world_path, world_config=self.config)
            except Exception as exc:
                print(f"[NCE] failed to load index for world '{world_name}': {exc}")
                self.nce = None

        ensure_schema()
        from engine.studio.world_authoring import (
            load_hard_rules,
            load_locations,
            load_secrets,
            sync_world_hard_rules_to_db,
            sync_world_locations_to_db,
        )

        self.locations = load_locations(world_name)
        if self.locations:
            try:
                sync_world_locations_to_db(self.locations, world_id=world_name)
            except Exception as exc:
                print(f"[state] location sync failed for '{world_name}': {exc}")
        self.hard_rules = load_hard_rules(world_name)
        # File present (even empty) means the pack owns world-scoped rules.
        if (self.world_path / "hard_rules.json").is_file():
            try:
                sync_world_hard_rules_to_db(self.hard_rules, world_id=world_name)
            except Exception as exc:
                print(f"[state] hard-rule sync failed for '{world_name}': {exc}")
        self.secrets = load_secrets(world_name)
        if not get_entity_id_by_name(world_name, world_id=world_name):
            print(f"[state] Bootstrapping deterministic state for world '{world_name}'...")
            bootstrap_world_to_db(world_name, wr, self.characters)
        else:
            from engine.agenda_manager import seed_agendas_from_characters

            try:
                seed_agendas_from_characters(world_name, self.characters)
            except Exception as exc:
                print(f"[state] agenda seed failed for '{world_name}': {exc}")
        try:
            sync_world_rules_to_db(wr, world_id=world_name)
        except Exception as exc:
            print(f"[state] world-rule sync failed for '{world_name}': {exc}")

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
        raw = resolve_techniques_catalog(self.world_name)
        self.techniques_catalog = raw if isinstance(raw, dict) else {}
        return _normalize_techniques_dict(self.techniques_catalog)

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
            ensure_character_stats(found_char, self.config.get("system_math"))
            ensure_state_inventory(found_char, self.items_catalog)

        return found_char

    def get_technique_details(self, technique_list):
        """
        Fetch technique prompt lines using prefix matching.
        For each granted id, also include sub-techniques that start with "id:".
        """
        details = []
        seen = set()

        for root_name in technique_list:
            root_desc = self.techniques.get(root_name)
            if root_desc and root_name not in seen:
                details.append(root_desc if root_desc.startswith("**") else f"**{root_name}**: {root_desc}")
                seen.add(root_name)

            for tech_key, tech_desc in self.techniques.items():
                if tech_key.startswith(f"{root_name}:") and tech_key not in seen:
                    details.append(tech_desc if tech_desc.startswith("**") else f"**{tech_key}**: {tech_desc}")
                    seen.add(tech_key)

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
        forced_entry_ids=None,
        muted_entry_ids=None,
        present_character_ids=None,
        mention_text=None,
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
            forced_entry_ids=forced_entry_ids,
            muted_entry_ids=muted_entry_ids,
            present_character_ids=present_character_ids,
            mention_text=mention_text,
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
        nce_budget_tokens=None,
        forced_entry_ids=None,
        muted_entry_ids=None,
        include_dialogue=True,
        present_character_ids=None,
        mention_text=None,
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
            max_token_budget=nce_budget_tokens,
            forced_entry_ids=forced_entry_ids,
            muted_entry_ids=muted_entry_ids,
            present_character_ids=present_character_ids,
            mention_text=mention_text,
        )

        if include_dialogue:
            exchanges = self.select_dialogue_exchanges(
                active_ids=active_ids or [],
                state=dialogue_state,
                tier=dialogue_tier,
                query_text=query_text,
                economy=dialogue_economy or {},
            )
            dialogue_debug = self.get_dialogue_bank_debug()
        else:
            exchanges = []
            dialogue_debug = {"skipped": "unused"}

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
            from engine.referenced_entities import ReferencedEntityIndex, schedule_referenced_entity_embedding_warm

            self._referenced_entity_index = ReferencedEntityIndex.build(self)
            schedule_referenced_entity_embedding_warm(self)
        return self._referenced_entity_index

    def close(self) -> None:
        """Release in-memory FTS connections (Lane M + NCE). Safe to call twice."""
        retriever = getattr(self, "retriever", None)
        self.retriever = None
        if retriever is not None:
            closer = getattr(retriever, "close", None)
            if callable(closer):
                try:
                    closer()
                except Exception:
                    pass
        nce = getattr(self, "nce", None)
        self.nce = None
        if nce is not None:
            closer = getattr(nce, "close", None)
            if callable(closer):
                try:
                    closer()
                except Exception:
                    pass
        self._referenced_entity_index = None
        from engine.referenced_entities import clear_referenced_entity_warm

        clear_referenced_entity_warm(self)

    def reload_from_disk(self) -> None:
        """Re-read authored JSON and rebuild FTS in place. Keeps this object identity."""
        self.examples = self._load_json("examples.json")
        self.config = self._load_json("config.json")
        self.reload_lore_index()
        self.dialogue_bank = DialogueExchangeBank(self.world_path, self.characters, self.config)
        from engine.studio.world_authoring import (
            load_hard_rules,
            load_locations,
            load_secrets,
            sync_world_hard_rules_to_db,
            sync_world_locations_to_db,
        )

        self.locations = load_locations(self.world_name)
        if self.locations:
            try:
                sync_world_locations_to_db(self.locations, world_id=self.world_name)
            except Exception as exc:
                print(f"[state] location sync failed for '{self.world_name}': {exc}")
        self.hard_rules = load_hard_rules(self.world_name)
        if (self.world_path / "hard_rules.json").is_file():
            try:
                sync_world_hard_rules_to_db(self.hard_rules, world_id=self.world_name)
            except Exception as exc:
                print(f"[state] hard-rule sync failed for '{self.world_name}': {exc}")
        self.secrets = load_secrets(self.world_name)
        try:
            from engine.memory_store import sync_world_rules_to_db

            sync_world_rules_to_db(self.world_rules, world_id=self.world_name)
        except Exception as exc:
            print(f"[state] world-rule sync failed for '{self.world_name}': {exc}")

    def invalidate_referenced_entity_index(self) -> None:
        self._referenced_entity_index = None
        from engine.referenced_entities import clear_referenced_entity_warm

        clear_referenced_entity_warm(self)

    def reload_lore_index(self) -> None:
        """Force a fresh NCE compile after card import or world.json save."""
        self.characters = self._load_characters()
        self.techniques = self._load_techniques()
        self.items_catalog = resolve_items_catalog(self.world_name)
        self.status_catalog = resolve_status_catalog(self.world_name)
        wr = self._load_json("world.json")
        if not isinstance(wr, dict):
            wr = {}
        self.world_rules = _flatten_world_json_sections(wr)
        old_retriever = self.retriever
        if old_retriever is not None:
            self.retriever = TechniqueRetriever(
                self.techniques_catalog,
                self.config,
                items=self.items_catalog,
                statuses=self.status_catalog,
            )
            if old_retriever is not self.retriever:
                closer = getattr(old_retriever, "close", None)
                if callable(closer):
                    try:
                        closer()
                    except Exception:
                        pass
        self.invalidate_referenced_entity_index()
        old_nce = self.nce
        try:
            self.nce = NceEngine.recompile(self.world_path, world_config=self.config) if old_nce else NceEngine.load(
                self.world_path, world_config=self.config
            )
        except Exception as exc:
            print(f"[NCE] reload failed: {exc}")
            if old_nce is None:
                self.nce = None
        else:
            if old_nce is not None and old_nce is not self.nce:
                closer = getattr(old_nce, "close", None)
                if callable(closer):
                    try:
                        closer()
                    except Exception:
                        pass


def close_state_manager(sm) -> None:
    """Close catalog FTS handles if ``sm`` is a StateManager. Ignores mocks/None."""
    closer = getattr(sm, "close", None)
    if not callable(closer):
        return
    try:
        closer()
    except Exception:
        pass
