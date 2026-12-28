"""Did the narrator's ledger leave a change out of this turn?

Each sentence the player wrote, or a character said aloud, that sounds like a
change has to be matched by a saved line. A restatement of a change already
saved this turn is covered. One unmatched sentence, or one line the engine
could not save, calls the Analyst, once for the whole turn. Description is
left to the ledger: figurative prose ("the old wood took the weight") reads
like a change. This is plain word matching; no model is involved.
"""

from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Optional, Tuple

from engine.pipeline.dpr import _material_state_hit

# A saved line accounts for a sentence that shares ``needed`` of these words.
Clue = Tuple[frozenset, int]

# Changes the general material cue does not name. Only this check reads them.
_CHANGE_WORDS_RE = re.compile(
    r"(?i)\bturn(?:s|ed)?\s+out\b|\blied\b|\bpromis(?:e|es|ed|ing)\b|"
    r"\b(?:swears?|swore|sworn|vows?|vowed)\b|\bgift(?:s|ed)?\b|"
    r"\b(?:give|gives|gave|hands?|handed)\b[^.!?\n]{0,40}\bback\b"
)
_SENTENCE_RE = re.compile(r"(?<=[.!?;\u2026])[\"'\u201d\u2019)]*\s+|\n+")
_SPEECH_TAG_RE = re.compile(r"<(?!/)[^<>/\n]{1,60}>(.*?)</[^<>\n]{0,60}>", re.DOTALL)
_QUOTE_RE = re.compile(r'["\u201c]([^"\u201c\u201d]+)["\u201d]')
# A new prop needs one of these beside its name.
_HANDOVER_RE = re.compile(
    r"(?i)\b(?:take[sn]?(?!\s+(?:a|another)\s+(?:look|breath|moment|step|seat))|taking|took|"
    r"giv(?:e[sn]?|ing)|gave|gift(?:s|ed)?|accept(?:s|ed|ing)?|receiv(?:e[sd]?|ing)|"
    r"grab(?:s|bed|bing)?|pocket(?:s|ed|ing)|handed|handing|buys?|bought|steals?|stole|"
    r"collect(?:s|ed)?|claim(?:s|ed)?|it(?:'s| is) yours|"
    r"(?:press(?:es|ed)?|slip(?:s|ped)?|tuck(?:s|ed)?|stuff(?:s|ed)?|drop(?:s|ped)?|puts?|places?|placed)\s+"
    r"(?:[\w\u2019']+\s+){0,4}into\s+(?:your|my|his|her|their|\w+['\u2019]s)|"
    r"loot(?:s|ed|ing)?|obtain(?:s|ed)?|acquire[sd]?|retrieve[sd]?|snatch(?:es|ed)?|"
    r"sells?|sold|lends?|lent|award(?:s|ed)?|reward(?:s|ed)?|"
    r"pick(?:s|ed|ing)?\s+(?:\w+\s+){0,3}up|"
    r"pass(?:es|ed)?\s+(?:it|him|her|me|you|them|over)|"
    r"hands?\s+(?:\w+\s+){0,3}(?:over|back)|"
    r"hands?\s+(?:him|her|them|me|you|(?-i:[A-Z][\w'\u2019-]+))|"
    r"(?:in|into)\s+(?:[\w\u2019']+\s+){1,2}(?:hands?|palm|pocket|fist|bag|satchel|pack|backpack|pouch|purse|coat|belt))\b"
)
_FILLER_WORDS = frozenset(
    "a an and are as at be by for from he her him his i in is it its me my not of on or "
    "our s she that the their them they this to was we will with would you your".split()
)


def _stem(word: str) -> str:
    for suffix in ("ing", "ed", "es", "s"):
        if suffix == "s" and word.endswith("ss"):
            continue
        if word.endswith(suffix) and len(word) - len(suffix) >= 3:
            word = word[: -len(suffix)]
            break
    return word[:-1] if len(word) > 3 and word.endswith("e") else word


def words(text: str) -> List[str]:
    """Content words, lightly stemmed so ``takes`` meets ``take``."""
    return [
        _stem(w)
        for w in re.findall(r"[^\W_]+", str(text or "").casefold())
        if w not in _FILLER_WORDS
    ]


_BOND_WORDS = {
    "trust": ("trust", "trusts", "trusted", "trusting"),
    "fear": ("fear", "fears", "feared", "fearing", "afraid"),
    "owe": ("owe", "owes", "owed", "owing", "debt", "debts", "indebted"),
}
_SECRET_WORDS = ("secret", "secrets", "password", "passphrase", "watchword", "cipher")


def _bond_clue(predicate: str) -> Optional[Clue]:
    word = str(predicate or "").strip().lower()
    for stem, forms in _BOND_WORDS.items():
        if word in forms or word.startswith(stem):
            return frozenset(_stem(f) for f in forms), 1
    return None


def _phrase_clue(phrase: str, names: frozenset) -> Optional[Clue]:
    """Two shared words, so one adjective in common is not a match."""
    found = frozenset(words(phrase)) - names
    return (found, min(2, len(found))) if found else None


def _thing_clue(name: str, names: frozenset) -> Optional[Clue]:
    """The thing itself: the last word of ``silver compass`` or ``spare key``."""
    found = [w for w in words(name) if w not in names and not w.isdigit()]
    return (frozenset(found[-1:]), 1) if found else None


def line_clues(
    saved: Iterable[Dict[str, Any]],
    promises: Iterable[str],
    roster: Iterable[str],
) -> List[Clue]:
    """What the saved ledger rows account for. Character names never count."""
    names = frozenset(w for name in roster for w in words(name))
    clues: List[Optional[Clue]] = [_phrase_clue(what, names) for what in promises]
    for row in saved:
        kind = str(row.get("type") or "")
        attribute = str(row.get("attribute") or "")
        if kind == "relation":
            clues.append(_bond_clue(row.get("predicate")))
        elif kind == "secret_discover":
            clues.append((frozenset(_stem(w) for w in _SECRET_WORDS), 1))
        elif attribute.startswith("inventory."):
            item = attribute.split(".", 1)[1]
            item = item[len("session-"):] if item.startswith("session-") else item
            clues.append(_thing_clue(re.sub(r"[-_]+", " ", item), names))
        elif attribute:
            value = str(row.get("new_value") or "")
            clues.append(_phrase_clue(value, names))
            if attribute.startswith("knowledge."):
                clues.append(_bond_clue(attribute.split(".", 1)[1]))
            else:
                clues.append(_thing_clue(str(row.get("entity") or ""), names))
    return [clue for clue in clues if clue]


def _spoken(narration: str) -> str:
    """What characters say aloud: name-tagged lines and quoted lines."""
    text = re.sub(r"</?\s*narration\b[^>]*>", "\n", str(narration or ""))
    tagged = _SPEECH_TAG_RE.findall(text)
    quoted = _QUOTE_RE.findall(_SPEECH_TAG_RE.sub("\n", text))
    return "\n".join(tagged + quoted)


def changes_hands(
    name: str, user_input: str, narration: str = "", *, player: str = ""
) -> bool:
    """A hand-over is described where the thing is named, or one sentence away.

    With ``player`` set, the hand-over also has to involve them: "I" or "me" in
    their own line, "you" or their name in the narration.
    """
    # A minted id is ``session-silver-compass``. The beat names the compass.
    # The last content word is the thing handed over: ``scarf`` for
    # ``red_wool_scarf``. A ledger take still has to name the whole object.
    spoken = re.sub(r"(?i)^session[\s_\-]+", "", str(name or "").strip())
    head = [w for w in words(spoken) if not w.isdigit()][-1:]
    if not head:
        return False
    sentences = [
        (sentence, own)
        for text, own in ((user_input, True), (narration, False))
        for sentence in _SENTENCE_RE.split(re.sub(r"<[^>]*>", "\n", str(text or "")))
        if sentence.strip()
    ]
    names = [re.escape(part) for part in player.split() if len(part) > 2]
    to_player = {
        True: re.compile(rf"(?i)\b(?:{'|'.join(['i', 'me', 'my'] + names)})\b"),
        False: re.compile(rf"(?i)\b(?:{'|'.join(['you', 'your', 'yours'] + names)})\b"),
    }
    return any(
        head[0] in words(sentence)
        and any(
            _HANDOVER_RE.search(other) and (not player or to_player[own].search(other))
            for other, own in sentences[max(0, i - 1):i + 2]
        )
        for i, (sentence, _own) in enumerate(sentences)
    )


_PROMISE_CUE_RE = re.compile(
    r"(?i)\b(?:promis(?:e|es|ed|ing)|swears?|swore|sworn|vows?|vowed)\b"
)
_FACT_ECHO_RE = re.compile(r"(?i)\bturn(?:s|ed)?\s+out\b|\blied\b")
_ITEM_ECHO_RE = re.compile(
    r"(?i)\bgift(?:s|ed)?\b|\b(?:give|gives|gave|hands?|handed|handing)\b"
    r"|\btake[sn]?\b|\btook\b|\baccept(?:s|ed|ing)?\b"
)
_STATE_CUE_RE = re.compile(
    r"(?i)\b(?:left|leaves|leaving|arrived|arrives|arrive|entered|enters|enter|"
    r"exited|exits|walked\s+away|combat|spawn)\b"
)


def saved_kinds(saved: Optional[Iterable[Dict[str, Any]]] = None) -> Dict[str, Any]:
    """Kinds this turn already recorded, for restatement covering."""
    kinds = {"promise": False, "fact": False, "item": False, "bonds": set()}
    for row in saved or []:
        if not isinstance(row, dict):
            continue
        kind = str(row.get("type") or row.get("kind") or "")
        attribute = str(row.get("attribute") or "")
        if kind == "promise" or row.get("kind") == "promise":
            kinds["promise"] = True
        elif kind == "relation" or row.get("kind") == "rel":
            pred = str(row.get("predicate") or "").strip().lower()
            if pred:
                kinds["bonds"].add(pred)
        elif attribute.startswith("inventory.") or row.get("kind") == "item":
            kinds["item"] = True
        elif attribute or row.get("kind") == "fact":
            kinds["fact"] = True
    return kinds


def _sentence_cues(sentence: str) -> set:
    cues = set()
    if _PROMISE_CUE_RE.search(sentence):
        cues.add("promise")
    if _FACT_ECHO_RE.search(sentence):
        cues.add("fact")
    if _ITEM_ECHO_RE.search(sentence) or _HANDOVER_RE.search(sentence):
        cues.add("item")
    for stem, forms in _BOND_WORDS.items():
        if any(re.search(rf"(?i)\b{re.escape(form)}\b", sentence) for form in forms):
            cues.add(stem)
    if _STATE_CUE_RE.search(sentence):
        cues.add("state")
    return cues


def restatement_covered(sentence: str, saved: Optional[Iterable[Dict[str, Any]]] = None) -> bool:
    """True when every change cue in the sentence restates a row saved this turn."""
    cues = _sentence_cues(sentence)
    if not cues or "state" in cues:
        return False
    kinds = saved_kinds(saved)
    for cue in cues:
        if cue == "promise" and kinds["promise"]:
            continue
        if cue == "fact" and kinds["fact"]:
            continue
        if cue == "item" and kinds["item"]:
            continue
        if cue in {"trust", "fear", "owe"} and any(
            cue in bond or bond.startswith(cue) for bond in kinds["bonds"]
        ):
            continue
        return False
    return True


def draft_saved_rows(ledger: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Committed-shaped rows from a peeled draft, before Python applies them."""
    rows: List[Dict[str, Any]] = []
    for row in (ledger or {}).get("rows") or []:
        if not isinstance(row, dict):
            continue
        kind = row.get("kind")
        if kind == "promise":
            rows.append({"type": "promise", "kind": "promise"})
        elif kind == "rel":
            rows.append({"type": "relation", "kind": "rel", "predicate": row.get("predicate")})
        elif kind == "item":
            rows.append({
                "type": "attribute",
                "kind": "item",
                "attribute": f"inventory.{row.get('item_id') or ''}",
            })
        elif kind == "fact":
            rows.append({"type": "attribute", "kind": "fact", "attribute": "detail.fact"})
        elif kind in {"secret", "agenda"}:
            rows.append({"type": kind, "kind": kind})
    return rows


def clues_from_draft(ledger: Optional[Dict[str, Any]], roster: Iterable[str]) -> List[Clue]:
    """Clues a draft ledger would account for, before commit."""
    promises = [
        str(row.get("what") or "")
        for row in (ledger or {}).get("rows") or []
        if isinstance(row, dict) and row.get("kind") == "promise"
    ]
    saved = []
    for row in (ledger or {}).get("rows") or []:
        if not isinstance(row, dict):
            continue
        kind = row.get("kind")
        if kind == "rel":
            saved.append({"type": "relation", "predicate": row.get("predicate")})
        elif kind == "item":
            saved.append({
                "type": "attribute",
                "attribute": f"inventory.{row.get('item_id') or row.get('name') or ''}",
                "new_value": row.get("op") != "drop",
            })
        elif kind == "fact":
            saved.append({
                "type": "attribute",
                "attribute": str(row.get("topic") or "detail"),
                "entity": row.get("subject"),
                "new_value": row.get("value"),
            })
    return line_clues(saved, promises, roster)


def unrecorded_sentences(
    user_input: str,
    narration: str,
    clues: List[Clue],
    *,
    player_only: bool = False,
    saved: Optional[Iterable[Dict[str, Any]]] = None,
) -> List[str]:
    """Said or typed sentences about a change that no saved line accounts for."""
    missed: List[str] = []
    spoken = "" if player_only else _spoken(narration)
    blob = str(user_input or "") if player_only else f"{user_input or ''}\n{spoken}"
    for sentence in _SENTENCE_RE.split(blob):
        if not (_material_state_hit(sentence) or _CHANGE_WORDS_RE.search(sentence)):
            continue
        said = set(words(sentence))
        if any(len(said & found) >= needed for found, needed in clues):
            continue
        if restatement_covered(sentence, saved):
            continue
        missed.append(sentence.strip())
    return missed


_PROP_BIND_RE = re.compile(
    r"(?i)\b(?:gift(?:s|ed|ing)?|turn(?:s|ed)?\s+out|"
    r"actually\s+(?:gold|silver|brass|iron|bone|wooden|glass|copper|steel)|"
    r"(?:made|crafted)\s+of\s+\w+)\b"
)


def prop_bind_cue(user_input: str = "", narration: str = "") -> bool:
    """True when this beat may have named, handed over, or corrected a prop."""
    blob = f"{user_input or ''}\n{narration or ''}"
    return bool(_PROP_BIND_RE.search(blob) or _HANDOVER_RE.search(blob))


def ledger_bound_prop(committed: Optional[List[Dict[str, Any]]]) -> bool:
    """True when the closed ledger already wrote a card alias or material."""
    for row in committed or []:
        if not isinstance(row, dict):
            continue
        attr = str(row.get("attribute") or "").strip().lower()
        if attr == "material" or attr.startswith("alias."):
            return True
    return False


def ledger_needs_analyst(
    ledger: Optional[Dict[str, Any]],
    *,
    signal: str,
    missed: List[str],
    moved: bool = False,
    lost: int = 0,
    prop_unbound: bool = False,
    cast_doubt: bool = False,
) -> bool:
    """True when a closed ledger still needs the Analyst.

    ``lost`` counts lines that were written but not saved. Uncovered cue
    sentences do not reopen the Analyst after a closed block.

    ``signal`` is the material-state reason for the turn. Combat, spawns, and a
    place change (``moved``) are not things a ledger line records, so they still
    call. ``prop_unbound`` reopens extract when a gift, handover, or material
    correction left the card without an alias or material write. ``cast_doubt``
    is a beat where somebody may have arrived or left without a scene tag.
    """
    if not (ledger or {}).get("closed"):
        return False
    if cast_doubt:
        return True
    if signal == "material_cue_uncorroborated":
        return False
    _ = missed
    if lost or moved or prop_unbound or signal not in {"stable_turn", "material_cue"}:
        return True
    return False
