"""Two-phase streaming parser for marker-spliced narration JSON."""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from typing import Iterator, List, Optional, Union

from engine.narration_panels.schemas import MARKER_RE, validate_dialogue_row

logger = logging.getLogger(__name__)


@dataclass
class NarrationTextEvent:
    text: str


@dataclass
class MarkerEvent:
    id: str
    speaker_hint: str


@dataclass
class DialogueFilledEvent:
    id: str
    speaker: str
    text: str


StreamEvent = Union[NarrationTextEvent, MarkerEvent, DialogueFilledEvent]


@dataclass
class BeatEvent:
    """Legacy alias kept for imports during migration."""

    beat: dict
    index: int
    valid: bool
    error: str | None = None


class DialogueItemStreamParser:
    """Bracket-depth scanner for flat objects inside the dialogue array."""

    def __init__(self, *, active_roster: Optional[list] = None):
        self._buffer = ""
        self._scan_pos = 0
        self._item_index = 0
        self._active_roster = active_roster
        self._depth = 0
        self._in_string = False
        self._escape = False
        self._start: Optional[int] = None
        self._active = False

    @property
    def item_count(self) -> int:
        return self._item_index

    def activate(self) -> None:
        self._active = True

    def feed(self, chunk: str) -> Iterator[DialogueFilledEvent]:
        if not self._active:
            return
        self._buffer += str(chunk or "")
        yield from self._scan_for_complete_items()

    def _scan_for_complete_items(self) -> Iterator[DialogueFilledEvent]:
        i = self._scan_pos
        while i < len(self._buffer):
            ch = self._buffer[i]

            if self._in_string:
                if self._escape:
                    self._escape = False
                elif ch == "\\":
                    self._escape = True
                elif ch == '"':
                    self._in_string = False
            else:
                if ch == '"':
                    self._in_string = True
                elif ch == "{":
                    if self._depth == 0:
                        self._start = i
                    self._depth += 1
                elif ch == "}":
                    self._depth -= 1
                    if self._depth == 0 and self._start is not None:
                        candidate = self._buffer[self._start : i + 1]
                        event = self._try_parse_item(candidate)
                        if event is not None:
                            yield event
                        self._start = None
            i += 1
        self._scan_pos = i

    def _try_parse_item(self, candidate: str) -> DialogueFilledEvent | None:
        try:
            parsed = json.loads(candidate)
        except json.JSONDecodeError:
            return None
        if not isinstance(parsed, dict) or "id" not in parsed:
            return None
        err = validate_dialogue_row(parsed, active_roster=self._active_roster)
        if err:
            logger.warning("dialogue_stream_invalid: %s", err)
            return None
        self._item_index += 1
        return DialogueFilledEvent(
            id=str(parsed["id"]).strip(),
            speaker=str(parsed["speaker"]).strip(),
            text=str(parsed["text"]).strip(),
        )


def _decode_json_string_char(ch: str, escape: bool) -> tuple[str, bool]:
    if escape:
        mapping = {"n": "\n", "t": "\t", "r": "\r", '"': '"', "\\": "\\"}
        return mapping.get(ch, ch), False
    return ch, False


class NarrationTextScanner:
    """Stream narration prose from the JSON ``narration`` string value."""

    _KEY_RE = re.compile(r'"narration"\s*:\s*"', re.DOTALL)

    def __init__(self) -> None:
        self._raw = ""
        self._emitted_len = 0
        self._done = False
        self._value_start: Optional[int] = None
        self._cursor = 0
        self._escape = False
        self._carry = ""

    @property
    def done(self) -> bool:
        return self._done

    def feed(self, chunk: str) -> tuple[List[StreamEvent], str]:
        self._raw += str(chunk or "")
        events: List[StreamEvent] = []

        if self._value_start is None:
            m = self._KEY_RE.search(self._raw)
            if not m:
                return events, ""
            self._value_start = m.end()
            self._cursor = self._value_start

        while self._cursor < len(self._raw):
            ch = self._raw[self._cursor]
            if self._escape:
                decoded, self._escape = _decode_json_string_char(ch, True)
                self._carry += decoded
                self._cursor += 1
                continue
            if ch == "\\":
                self._escape = True
                self._cursor += 1
                continue
            if ch == '"':
                tail_events = self._flush_carry()
                events.extend(tail_events)
                self._done = True
                self._cursor += 1
                break
            self._carry += ch
            self._cursor += 1
            partial_events = self._drain_complete_markers()
            events.extend(partial_events)

        if not self._done and self._carry:
            safe, self._carry = self._split_safe_prefix(self._carry)
            if safe:
                events.append(NarrationTextEvent(text=safe))

        unconsumed = self._raw[self._cursor :] if self._done else ""
        return events, unconsumed

    def _split_safe_prefix(self, text: str) -> tuple[str, str]:
        """Keep trailing ``[`` / ``[[`` / partial marker in carry."""
        for i in range(len(text), 0, -1):
            tail = text[i:]
            if tail.startswith("[") and "]]" not in tail:
                return text[:i], tail
        return text, ""

    def _drain_complete_markers(self) -> List[StreamEvent]:
        events: List[StreamEvent] = []
        while True:
            m = MARKER_RE.search(self._carry)
            if not m:
                break
            before = self._carry[: m.start()]
            if before:
                events.append(NarrationTextEvent(text=before))
            events.append(
                MarkerEvent(id=f"D{m.group(1)}", speaker_hint=m.group(2).strip())
            )
            self._carry = self._carry[m.end() :]
        return events

    def _flush_carry(self) -> List[StreamEvent]:
        events = self._drain_complete_markers()
        if self._carry.strip():
            events.append(NarrationTextEvent(text=self._carry))
        self._carry = ""
        return events


class NarrationDialogueStreamParser:
    """Coordinates narration string streaming then dialogue array item scanning."""

    def __init__(self, *, active_roster: Optional[list] = None):
        self._narration_scanner = NarrationTextScanner()
        self._dialogue_scanner = DialogueItemStreamParser(active_roster=active_roster)
        self._mode = "narration"
        self._raw_buffer = ""
        self._dialogue_fed_from = 0

    @property
    def dialogue_count(self) -> int:
        return self._dialogue_scanner.item_count

    def feed(self, chunk: str) -> Iterator[StreamEvent]:
        text = str(chunk or "")
        if not text:
            return
        self._raw_buffer += text

        if self._mode == "narration":
            events, _tail = self._narration_scanner.feed(text)
            for event in events:
                yield event
            if self._narration_scanner.done:
                self._mode = "dialogue"
                self._dialogue_scanner.activate()
                idx = self._raw_buffer.find('"dialogue"')
                if idx >= 0:
                    self._dialogue_fed_from = idx
                    for event in self._dialogue_scanner.feed(self._raw_buffer[idx:]):
                        yield event
            return

        if self._mode == "dialogue":
            yield from self._dialogue_scanner.feed(text)

    def finalize_document(self) -> Optional[dict]:
        text = self._raw_buffer.strip()
        if not text:
            return None
        try:
            doc = json.loads(text)
        except json.JSONDecodeError:
            return None
        if isinstance(doc, dict) and "narration" in doc:
            return doc
        return None


class BeatStreamParser(NarrationDialogueStreamParser):
    """Backward-compat name."""

    @property
    def beat_count(self) -> int:
        return self.dialogue_count

    def reconcile_finalize(self) -> List[dict]:
        doc = self.finalize_document()
        if doc and isinstance(doc.get("dialogue"), list):
            return doc["dialogue"]
        return []
