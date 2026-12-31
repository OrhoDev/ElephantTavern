"""A fake local model server, for running the whole app with no API key.

Speaks the two protocols the app uses for local models: Ollama (``/api/*``) and
OpenAI-compatible (``/v1/*``). Tests drive it in-process and can make it stall,
drop the connection, or answer badly. To click around the UI with it:

  python -m tests.helpers.mock_model --port 1234

then open Setup; it is listed as LM Studio because that is LM Studio's port.
"""

from __future__ import annotations

import argparse
import json
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable, Optional

MODEL = "mock-story:latest"
_BEAT = (
    "Ash drifts across the crossing and settles on the rail. A lantern sways over the gate, "
    "and the boards creak as the evening crowd thins out. Somewhere down the road a cart "
    "wheel grinds over gravel, then the quiet comes back and waits."
)


def beat(text: str = _BEAT, *ledger: str) -> str:
    """Narrator wire format: prose, then the closing ledger block."""
    return f"{text}\n<ledger>\n" + ("\n".join(ledger) or "none") + "\n</ledger>"


def minimal_instance(schema: Any) -> Any:
    """Smallest value that satisfies a JSON schema: empty lists, first enum value."""
    if not isinstance(schema, dict):
        return None
    if schema.get("enum"):
        return schema["enum"][0]
    for key in ("anyOf", "oneOf"):
        if schema.get(key):
            return minimal_instance(schema[key][0])
    kind = schema.get("type")
    if isinstance(kind, list):
        kind = kind[0]
    if kind == "object" or "properties" in schema:
        props = schema.get("properties") or {}
        return {k: minimal_instance(props.get(k)) for k in schema.get("required") or props}
    return {"array": [], "string": "", "integer": 0, "number": 0, "boolean": True}.get(kind)


class MockModel:
    """``fault`` is None, "error", "malformed", "drop" or "stall" (narration only)."""

    def __init__(self, port: int = 0) -> None:
        self.requests: list[dict[str, Any]] = []
        self.fault: Optional[str] = None
        self.structured_delay_s = 0.0
        self.narrate: Callable[[str], str] = lambda _prompt: beat()
        self.changes: Callable[[str], list] = lambda _prompt: []  # what the analyst reports
        self.tells: Callable[[str], dict] = lambda _prompt: {"tell": 0, "who": ""}  # who tells a secret
        self.dice: Callable[[str], dict] = lambda _prompt: {"roll": False, "action": "", "difficulty": "easy"}
        self.people: Callable[[str], list] = lambda _prompt: []  # which new names are people
        self.moves: Callable[[str], list] = lambda _prompt: []  # what others got done meanwhile
        self.storylines: Callable[[str], list] = lambda _prompt: []  # what became of storylines meanwhile
        self.new_storyline: dict = {}  # one that begins by itself
        self.answer: Callable[[str], str] = lambda _prompt: "Nobody has said."  # a question outside the story
        self.card: dict = {}  # what the character writer fills in
        self.release_stall = threading.Event()
        self.pace_s = 0.0  # pause after each streamed word
        self._server = ThreadingHTTPServer(("127.0.0.1", port), _handler_for(self))
        self._server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self._server.server_address[1]}"

    def start(self) -> "MockModel":
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        return self

    def stop(self) -> None:
        self.release_stall.set()
        self._server.shutdown()
        self._server.server_close()

    def narrator_prompts(self) -> list[str]:
        return [r["system"] + "\n" + r["prompt"] for r in self.requests if r["kind"] == "narration"]

    def reply(self, system: str, prompt: str, schema: Any) -> tuple[str, str]:
        """Return (kind, text) for one model call."""
        planted = re.search(r"Remember this token: (\S+?)\.", prompt)
        if planted:
            kind, text = "setup", planted.group(1)
        elif schema:
            answer = minimal_instance(schema)
            if isinstance(answer, dict) and "changes" in answer:
                answer["changes"] = self.changes(prompt)
            if isinstance(answer, dict) and "tell" in answer:
                answer = self.tells(prompt)
            if isinstance(answer, dict) and "roll" in answer:
                answer = self.dice(prompt)
            if isinstance(answer, dict) and "moves" in answer:
                answer["moves"] = self.moves(prompt)
            if isinstance(answer, dict) and "storylines" in answer:
                answer["storylines"] = self.storylines(prompt)
            if isinstance(answer, dict) and "about" in answer and "did" in answer:
                answer.update(self.new_storyline)
            if isinstance(answer, dict) and "people" in answer:
                answer["people"] = self.people(prompt)
            if isinstance(answer, dict) and "speaking_style" in answer and self.card:
                answer.update(self.card)
            kind, text = "structured", json.dumps(answer)
        elif "The player asks: " in prompt:
            kind, text = "ask", self.answer(prompt)
        elif "single word ready" in prompt:
            kind, text = "setup", "ready"
        elif "<ledger>" in system and "Record this beat's lasting changes" not in prompt:
            kind, text = "narration", self.narrate(prompt)
        else:
            kind, text = "other", beat("")
        self.requests.append({"kind": kind, "system": system, "prompt": prompt, "schema": schema})
        return kind, text


def _handler_for(mock: MockModel) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args: Any) -> None:
            pass

        def _json(self, body: Any, status: int = 200) -> None:
            data = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self) -> None:
            if self.path == "/api/tags":
                self._json({"models": [{"name": MODEL}]})
            elif self.path == "/v1/models":
                self._json({"data": [{"id": MODEL}]})
            elif self.path == "/api/ps":
                self._json({"models": [{"name": MODEL, "context_length": 8192}]})
            else:
                self._json({"error": "not found"}, 404)

        def do_POST(self) -> None:
            try:
                self._answer()
            except (BrokenPipeError, ConnectionResetError):
                pass

        def _answer(self) -> None:
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
            if self.path == "/api/show":
                self._json({"digest": "mock", "model_info": {"mock.context_length": 8192}})
                return
            openai = self.path.endswith("/chat/completions")
            if not openai and self.path != "/api/generate":
                self._json({"error": "not found"}, 404)  # embeddings included
                return
            if openai:
                rows = body.get("messages") or []
                system = "\n".join(str(m["content"]) for m in rows if m["role"] == "system")
                prompt = "\n".join(str(m["content"]) for m in rows if m["role"] != "system")
                schema = ((body.get("response_format") or {}).get("json_schema") or {}).get("schema")
            else:
                system, prompt = str(body.get("system") or ""), str(body.get("prompt") or "")
                schema = body.get("format")
            kind, text = mock.reply(system, prompt, schema)
            if kind == "structured" and mock.structured_delay_s:
                time.sleep(mock.structured_delay_s)
            fault = mock.fault if kind == "narration" else None
            if fault == "error":
                self._json({"error": "mock model failure"}, 500)
                return
            if fault == "malformed":
                text = "<present>\n<ledger>\nitem ??? \"\n{\"narration\": \"<<<"
            if not body.get("stream"):
                if fault == "drop":
                    self.connection.close()
                    return
                if fault == "stall":
                    mock.release_stall.wait(120)
                if openai:
                    self._json({
                        "choices": [{"message": {"content": text}}],
                        "usage": {"prompt_tokens": 1, "completion_tokens": 1},
                    })
                else:
                    self._json({"response": text, "done": True})
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream" if openai else "application/x-ndjson")
            self.end_headers()

            def send(row: Any) -> None:
                line = json.dumps(row)
                self.wfile.write((f"data: {line}\n\n" if openai else line + "\n").encode())
                self.wfile.flush()

            pieces = re.findall(r"\S+\s*", text)
            for i, piece in enumerate(pieces):
                if i == len(pieces) // 2:
                    if fault == "drop":
                        self.connection.close()
                        return
                    if fault == "stall":
                        mock.release_stall.wait(120)
                send({"choices": [{"delta": {"content": piece}}]} if openai else {"response": piece, "done": False})
                time.sleep(mock.pace_s)
            if openai:
                send({"choices": [], "usage": {"prompt_tokens": 1, "completion_tokens": 1}})
                self.wfile.write(b"data: [DONE]\n\n")
            else:
                send({"response": "", "done": True})

    return Handler


def main() -> None:
    parser = argparse.ArgumentParser(description="Fake local model server")
    parser.add_argument("--port", type=int, default=1234)
    mock = MockModel(parser.parse_args().port)
    print(f"Mock model {MODEL!r} on {mock.url}. Ctrl+C stops it.")
    try:
        mock._server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
