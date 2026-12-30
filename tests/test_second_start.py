"""A second start shows the first one; a stranger on the port only moves us to the next."""

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from engine import already_open


@pytest.fixture
def serve():
    servers = []

    def _serve(body):
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                data = body.encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *_a):
                pass

        server = HTTPServer(("127.0.0.1", 0), Handler)
        servers.append(server)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        return server.server_port

    yield _serve
    for server in servers:
        server.shutdown()
        server.server_close()


def test_the_running_app_is_shown(serve):
    from api.routers.health import api_ping

    port = serve(json.dumps(api_ping()))
    assert already_open.pick_port(port) == (port, True)


@pytest.mark.parametrize("body", ["<html>router</html>", "[]", '{"ok": true}'])
def test_another_program_moves_us_on(serve, body):
    port = serve(body)
    found, running = already_open.pick_port(port)
    assert found > port and not running


def test_a_second_start_never_reaches_the_saves(serve, monkeypatch, tmp_path):
    import webbrowser

    import engine.paths
    from desktop import run_desktop

    opened = []
    monkeypatch.setattr(webbrowser, "open", opened.append)
    monkeypatch.setattr(engine.paths, "ensure_data_layout", lambda: pytest.fail("touched the data folder"))
    port = serve('{"ok": "true", "desktop": true}')
    assert run_desktop.main(["--port", str(port)]) == 0
    assert opened == [f"http://127.0.0.1:{port}"]
