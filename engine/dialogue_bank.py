import json
from pathlib import Path
from typing import Dict, List, Optional, Tuple


def _canon_id(name: str) -> str:
    return (name or "").strip().lower().replace(" ", "_")


def _tokenize(text: str) -> set:
    return {tok for tok in "".join(c.lower() if c.isalnum() else " " for c in (text or "")).split() if len(tok) > 2}


class DialogueExchangeBank:
    """
    Dynamic ensemble dialogue examples.
    Loads JSONL exchanges, validates structure, and selects best matches
    for active participants + state/tier.
    """

    def __init__(self, world_path: Path, characters: Dict, config: Dict):
        self.world_path = world_path
        self.characters = characters or {}
        self.config = config or {}
        self.entries: List[Dict] = []
        self.errors: List[str] = []
        self.last_debug: Dict = {}
        self._load_jsonl()

    def _known_character_ids(self) -> set:
        ids = set()
        for key, data in self.characters.items():
            ids.add(_canon_id(key))
            ids.add(_canon_id(data.get("name", key)))
        return ids

    def _validate_entry(self, obj: Dict, line_no: int, known_ids: set) -> Tuple[bool, str]:
        required = ["id", "participants", "participant_mode", "state", "tier", "lines"]
        for k in required:
            if k not in obj:
                return False, f"line {line_no}: missing '{k}'"

        if not isinstance(obj.get("participants"), list) or not obj["participants"]:
            return False, f"line {line_no}: participants must be non-empty array"
        participants = [_canon_id(p) for p in obj["participants"]]

        mode = obj.get("participant_mode")
        if mode not in {"exact", "subset", "any_pair"}:
            return False, f"line {line_no}: participant_mode must be exact|subset|any_pair"

        if obj.get("state") not in {"downtime", "combat", "critical", "any"}:
            return False, f"line {line_no}: state must be downtime|combat|critical|any"
        if obj.get("tier") not in {"tier1", "tier2", "tier3", "any"}:
            return False, f"line {line_no}: tier must be tier1|tier2|tier3|any"

        lines = obj.get("lines")
        if not isinstance(lines, list) or len(lines) < 3 or len(lines) > 6:
            return False, f"line {line_no}: lines must contain 3..6 items"

        for i, ln in enumerate(lines):
            if not isinstance(ln, dict):
                return False, f"line {line_no}: lines[{i}] must be object"
            spk = _canon_id(ln.get("speaker", ""))
            txt = (ln.get("text") or "").strip()
            if not spk:
                return False, f"line {line_no}: lines[{i}].speaker required"
            if not txt:
                return False, f"line {line_no}: lines[{i}].text required"
            if spk not in participants:
                return False, f"line {line_no}: lines[{i}].speaker not in participants"

        # Soft validation: participant IDs should map to known characters.
        unknown = [p for p in participants if p not in known_ids]
        if unknown:
            return False, f"line {line_no}: unknown participant ids {unknown}"

        return True, ""

    def _load_jsonl(self):
        path = self.world_path / "dialogue_exchanges.jsonl"
        if not path.exists():
            self.entries = []
            return

        known_ids = self._known_character_ids()
        ids_seen = set()
        parsed = []
        errors = []
        with open(path, "r", encoding="utf-8") as f:
            for idx, line in enumerate(f, start=1):
                raw = line.strip()
                if not raw:
                    continue
                try:
                    obj = json.loads(raw)
                except Exception:
                    errors.append(f"line {idx}: invalid JSON")
                    continue
                ok, err = self._validate_entry(obj, idx, known_ids)
                if not ok:
                    errors.append(err)
                    continue
                ex_id = obj.get("id")
                if ex_id in ids_seen:
                    errors.append(f"line {idx}: duplicate id '{ex_id}'")
                    continue
                ids_seen.add(ex_id)
                obj["participants"] = [_canon_id(p) for p in obj["participants"]]
                parsed.append(obj)
        self.entries = parsed
        self.errors = errors

    def select(
        self,
        active_ids: List[str],
        state: str,
        tier: str,
        query_text: str,
        economy: Optional[Dict] = None,
    ) -> List[Dict]:
        cfg = self.config.get("dialogue_bank", {})
        top_k = int(cfg.get("top_k", 2))
        max_chars = int(cfg.get("max_chars", 1200))
        economy = economy or {}
        if economy.get("dialogue_bank_top_k") is not None:
            top_k = int(economy["dialogue_bank_top_k"])
        if economy.get("dialogue_bank_max_chars") is not None:
            max_chars = int(economy["dialogue_bank_max_chars"])
        if top_k <= 0:
            self.last_debug = {
                "entries_loaded": len(self.entries),
                "validation_errors": self.errors[:20],
                "active_ids": sorted({_canon_id(a) for a in active_ids if a}),
                "requested_state": state,
                "requested_tier": tier,
                "query_preview": (query_text or "")[:180],
                "selected_count": 0,
                "selected": [],
                "skipped_reason": "token_economy_dialogue_bank_top_k_zero",
            }
            return []

        active = {_canon_id(a) for a in active_ids if a}
        q_tokens = _tokenize(query_text)
        scored = []

        for ex in self.entries:
            if ex.get("enabled", True) is False:
                continue

            participants = set(ex.get("participants", []))
            mode = ex.get("participant_mode", "subset")

            participant_score = 0.0
            if mode == "exact":
                participant_score = 1.0 if participants == active else 0.0
            elif mode == "subset":
                participant_score = 0.6 if participants.issubset(active) else 0.0
            elif mode == "any_pair":
                participant_score = 0.4 if len(participants.intersection(active)) >= 2 else 0.0

            if participant_score <= 0.0:
                continue

            score = participant_score
            ex_state = ex.get("state", "any")
            ex_tier = ex.get("tier", "any")
            if ex_state == state or ex_state == "any":
                score += 0.4
            if ex_tier == tier or ex_tier == "any":
                score += 0.3

            triggers = [str(t).lower() for t in ex.get("trigger_tags", [])]
            if triggers and q_tokens:
                overlap = sum(1 for t in triggers if t in q_tokens)
                if overlap > 0:
                    score += 0.2

            score += float(ex.get("priority", 0.0))
            scored.append((score, ex))

        scored.sort(key=lambda x: x[0], reverse=True)

        selected = []
        used_chars = 0
        for score, ex in scored:
            lines_txt = "\n".join([f"{ln.get('speaker')}: \"{ln.get('text')}\"" for ln in ex.get("lines", [])])
            payload = f"[Exchange {ex.get('id')}]\n{lines_txt}\n"
            if used_chars + len(payload) > max_chars:
                continue
            selected.append({**ex, "_score": round(score, 4)})
            used_chars += len(payload)
            if len(selected) >= top_k:
                break

        self.last_debug = {
            "entries_loaded": len(self.entries),
            "validation_errors": self.errors[:20],
            "active_ids": sorted(active),
            "requested_state": state,
            "requested_tier": tier,
            "query_preview": (query_text or "")[:180],
            "selected_count": len(selected),
            "selected": [{"id": e.get("id"), "score": e.get("_score")} for e in selected],
        }
        return selected
