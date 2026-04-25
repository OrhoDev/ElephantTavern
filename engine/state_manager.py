"""
Engine core: authoritative world/character state for ElephantTavern.

Design wedge (vs. prose-only chat UIs): HP, CE, techniques, cooldowns, and world
JSON are loaded here and enforced in Python (see chat.process_turn). The LLM
narrates; it does not own the save file. HybridRetriever adds optional semantic
ranking with permission gating on technique docs.
"""

import json
from pathlib import Path

try:
    from engine.universe_manager import apply_universe_to_character, get_universe_state
    from engine.retrieval import HybridRetriever
    from engine.dialogue_bank import DialogueExchangeBank
    from engine.inventory import ensure_state_inventory
    from engine.memory_store import ensure_schema, bootstrap_world_to_db, get_entity_id_by_name
except ImportError:
    from universe_manager import apply_universe_to_character, get_universe_state
    from retrieval import HybridRetriever
    from dialogue_bank import DialogueExchangeBank
    from inventory import ensure_state_inventory
    from memory_store import ensure_schema, bootstrap_world_to_db, get_entity_id_by_name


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
        wr = self._load_json("world.json")
        if not isinstance(wr, dict):
            wr = {}
        wr = _flatten_world_json_sections(wr)
        self.world_rules = self._merge_lorebooks_into_world_rules(wr)
        self.examples = self._load_json("examples.json")
        self.config = self._load_json("config.json")
        self.universe = get_universe_state(world_name)
        self.retriever = HybridRetriever(self.techniques, self.world_rules, self.config) if enable_retriever else None
        self.dialogue_bank = DialogueExchangeBank(self.world_path, self.characters, self.config)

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
        try:
            from engine.studio_ops import load_character
        except ImportError:
            from studio_ops import load_character
        
        char_keys = self._load_json("characters.json").keys()
        chars = {}
        for k in char_keys:
            c = load_character(self.world_name, k)
            if c:
                chars[k] = c
        return chars

    def _load_techniques(self) -> dict:
        """Resolve techniques from global library, falling back to legacy world file."""
        library_path = ROOT_DIR / "library" / "techniques.json"
        config = self._load_json("config.json")
        technique_ids = config.get("techniques")

        # New style: config has a list of library IDs
        if isinstance(technique_ids, list) and library_path.is_file():
            try:
                with open(library_path, "r", encoding="utf-8") as f:
                    all_techniques = json.load(f)
            except Exception:
                all_techniques = {}
            resolved = {}
            for tid in technique_ids:
                entry = all_techniques.get(tid)
                if entry is None:
                    print(f"[state] technique '{tid}' not found in library, skipping")
                    continue
                if isinstance(entry, dict):
                    resolved[tid] = entry
                else:
                    resolved[tid] = str(entry)
            return _normalize_techniques_dict(resolved)

        # Legacy fallback: world-scoped techniques.json
        return _normalize_techniques_dict(self._load_json("techniques.json"))

    def _merge_lorebooks_into_world_rules(self, world_rules: dict) -> dict:
        """
        Append character card lorebooks (worlds/<id>/lorebooks/*.json) as extra
        world_rule sections for HybridRetriever — additive to world.json.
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
            for key, char_data in self.characters.items():
                if name in char_data["name"].lower():
                    found_char = char_data
                    break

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
            ensure_state_inventory(found_char)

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
