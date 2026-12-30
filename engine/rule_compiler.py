"""
Compile natural-language hard rules into a trigger vocabulary, once per rule.

A hard rule is free-form text ("Nobody in this city may speak the king's true name"),
so deciding whether a player's action violates it needs interpretation. Doing that with
an LLM on every turn is unaffordable, and skipping it on common turn types is how hard
rules quietly stop being hard.

The compromise is to move the model cost to authoring time. Each rule is expanded once
into the terms and synonyms that would signal the rule is in play. At turn time a pure
Python check decides whether any rule is plausibly implicated; only then does the
referee run, and only on the rules that matched.

A rule with no compiled triggers is always treated as relevant. The gate may only ever
narrow the referee's work for rules it has actually analyzed.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set

from engine.prompt_overrides import resolve_section

logger = logging.getLogger(__name__)

COMPILE_SOURCE_MODEL = "model"
COMPILE_SOURCE_LEXICAL = "lexical"

MAX_TRIGGER_TERMS = 40

_STOPWORDS = frozenset(
    """
    a an and any are as at be been being but by can cannot could did do does doing done
    for from had has have having he her hers him his how i if in into is it its may me
    might must my no nor not of off on once only or other our out over own same shall
    she should so some such than that the their them then there these they this those
    to too under until up upon very was we were what when where which while who whom why
    will with would you your yours never always must ever anyone anything someone
    something everyone everything nobody nothing under within without
    """.split()
)

_WORD_RE = re.compile(r"[a-z0-9']+")


def _normalize_word(word: str) -> str:
    """
    Fold a token to its matchable form.

    Possessives matter here: a rule about "the king's true name" must trigger on an
    action mentioning "the king", and it only does if both sides normalize identically.
    """
    text = word.strip("'")
    if text.endswith("'s"):
        text = text[:-2]
    return text

_COMPILE_SYSTEM = """You expand a roleplay world rule into the vocabulary that signals the rule might be in play.

Return ONLY a JSON object: {"triggers": ["term", ...]}

Rules for the term list:
- Include the rule's own key content words.
- Include synonyms, near-synonyms, and common paraphrases a player would actually type.
- Include the specific nouns, names, places, and abilities the rule constrains.
- Include verb forms a player would use (fly, flies, flying, soar, levitate, hover).
- Use lowercase single words or short phrases. No punctuation, no explanations.
- 5 to 25 terms. Prefer recall over precision: a missed term means the rule is not enforced.
"""


def _tokens(text: str) -> List[str]:
    out = []
    for raw in _WORD_RE.findall(str(text or "").lower()):
        word = _normalize_word(raw)
        if word:
            out.append(word)
    return out


def lexical_triggers(rule_text: str) -> List[str]:
    """
    Fallback trigger set: the rule's own content words.

    Strictly worse than model expansion because it cannot cover paraphrase, but it still
    skips the referee on turns that share no vocabulary with any rule at all.
    """
    seen: List[str] = []
    for word in _tokens(rule_text):
        if len(word) < 3 or word in _STOPWORDS:
            continue
        if word not in seen:
            seen.append(word)
    return seen[:MAX_TRIGGER_TERMS]


def _parse_trigger_response(raw: str) -> List[str]:
    text = str(raw or "").strip()
    if not text:
        return []
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        return []
    try:
        data = json.loads(text[start : end + 1])
    except (ValueError, TypeError):
        return []
    terms = data.get("triggers") if isinstance(data, dict) else None
    if not isinstance(terms, list):
        return []
    out: List[str] = []
    for item in terms:
        term = str(item or "").strip().lower()
        term = re.sub(r"[^a-z0-9' ]+", "", term).strip()
        if term and term not in out:
            out.append(term)
    return out[:MAX_TRIGGER_TERMS]


def compile_rule_text(
    rule_text: str,
    *,
    routing_config: Optional[dict] = None,
    use_model: bool = False,
) -> tuple[List[str], str]:
    """
    Expand one rule into trigger terms. Returns (terms, source).

    Default is lexical-only. Pass ``use_model=True`` for classifier synonym expansion.
    """
    text = str(rule_text or "").strip()
    if not text:
        return [], COMPILE_SOURCE_LEXICAL

    fallback = lexical_triggers(text)
    if not use_model:
        return fallback, COMPILE_SOURCE_LEXICAL
    try:
        from engine.llm_router import ask_sync

        raw, _p, _c, _s = ask_sync(
            "classifier",
            f"World rule:\n{text}",
            system=resolve_section("rule_compiler", _COMPILE_SYSTEM),
            routing_config=routing_config,
            temperature=0.0,
            max_tokens=256,
        )
        terms = _parse_trigger_response(raw)
    except Exception as ex:
        logger.warning("rule compile failed, using lexical triggers: %s", ex)
        return fallback, COMPILE_SOURCE_LEXICAL

    if not terms:
        return fallback, COMPILE_SOURCE_LEXICAL

    # Keep the literal words too; the model sometimes paraphrases away the exact term the
    # author wrote, and that term is the one most likely to appear verbatim.
    merged = list(terms)
    for word in fallback:
        if word not in merged:
            merged.append(word)
    return merged[:MAX_TRIGGER_TERMS], COMPILE_SOURCE_MODEL


def compile_rule(rule_id: int, rule_text: str, *, routing_config: Optional[dict] = None) -> List[str]:
    """Compile one rule and persist its triggers."""
    from engine.memory_store import set_rule_triggers

    terms, source = compile_rule_text(rule_text, routing_config=routing_config)
    set_rule_triggers(rule_id, terms, source=source)
    return terms


def compile_rule_in_background(rule_id: int, rule_text: str) -> None:
    """Authoring must not block on a model call; the gate is fail-safe until this lands."""

    def _worker() -> None:
        try:
            compile_rule(int(rule_id), str(rule_text))
        except Exception as ex:
            logger.warning("background rule compile failed for rule %s: %s", rule_id, ex)

    from engine.memory.schema import spawn_db_thread

    spawn_db_thread(_worker, name="rule-compile")


def rule_trigger_terms(rule: Dict[str, Any]) -> Optional[List[str]]:
    """
    Compiled terms for a rule row, or None when the rule has not been compiled.

    None and an empty list mean different things: None is "unknown, assume relevant",
    an empty list is "compiled and matched nothing", which should not happen because
    compilation always falls back to lexical terms.
    """
    raw = rule.get("trigger_terms_json")
    if raw in (None, ""):
        return None
    try:
        terms = json.loads(raw)
    except (ValueError, TypeError):
        return None
    if not isinstance(terms, list):
        return None
    return [str(t).strip().lower() for t in terms if str(t).strip()]


def _input_surface(user_input: str) -> tuple[str, Set[str]]:
    lowered = " " + " ".join(_tokens(user_input)) + " "
    return lowered, set(_tokens(user_input))


def rule_matches_input(rule: Dict[str, Any], user_input: str) -> bool:
    terms = rule_trigger_terms(rule)
    if not terms:
        # None means "not compiled yet"; empty means compilation produced nothing usable.
        # Both must fall back to running the referee.
        return True
    padded, words = _input_surface(user_input)
    for term in terms:
        # Normalize the stored term the same way as the input; model-generated terms are
        # not guaranteed to arrive pre-normalized.
        parts = _tokens(term)
        if not parts:
            continue
        if len(parts) > 1:
            if f" {' '.join(parts)} " in padded:
                return True
        elif parts[0] in words:
            return True
    return False


def select_triggered_rules(
    rules: Sequence[Dict[str, Any]],
    user_input: str,
) -> List[Dict[str, Any]]:
    """Subset of rules whose trigger vocabulary appears in the player's action."""
    return [r for r in rules if rule_matches_input(r, user_input)]


def uncompiled_rule_ids(rules: Iterable[Dict[str, Any]]) -> List[int]:
    out: List[int] = []
    for rule in rules:
        if rule_trigger_terms(rule) is None:
            try:
                out.append(int(rule.get("id")))
            except (TypeError, ValueError):
                continue
    return out


def backfill_uncompiled(rules: Sequence[Dict[str, Any]]) -> None:
    """Compile rules authored before this gate existed, off the turn's critical path."""
    pending = [r for r in rules if rule_trigger_terms(r) is None and r.get("id") is not None]
    if not pending:
        return

    def _worker() -> None:
        for rule in pending:
            try:
                compile_rule(int(rule["id"]), str(rule.get("rule_text") or ""))
            except Exception as ex:
                logger.warning("rule backfill failed for %s: %s", rule.get("id"), ex)

    from engine.memory.schema import spawn_db_thread

    spawn_db_thread(_worker, name="rule-backfill")
