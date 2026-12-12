"""teeny_hands.rest: the JSON-over-HTTPS client every REST hand shares.

An answer nested too deeply is unreadable, not a traceback: `json.loads`
raises RecursionError past the interpreter's limit, and `_parse` used to
let it escape, so a service answering with a 20,000-deep body crashed the
hand instead of the RestError the module promises.
"""

from __future__ import annotations

import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "lib"))

from teeny_hands.rest import RestApi, RestError  # noqa: E402

DEPTH = 20000
NESTED = ("[" * DEPTH + "]" * DEPTH).encode()


class _Handler(BaseHTTPRequestHandler):
    routes: dict[str, tuple[int, dict[str, str], bytes]] = {}

    def do_GET(self):
        status, headers, body = self.routes[self.path]
        self.send_response(status)
        for name, value in headers.items():
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class RestTest(unittest.TestCase):
    def setUp(self):
        self.server = HTTPServer(("127.0.0.1", 0), _Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.api = RestApi("test-service", f"http://127.0.0.1:{self.server.server_address[1]}",
                           key=None, agent="test/1")

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()

    def test_a_success_answer_nested_too_deeply_is_unreadable_not_a_traceback(self):
        _Handler.routes = {"/deep": (200, {"Content-Type": "application/json"},
                                     b'{"ok": true, "deep": ' + NESTED + b"}")}
        with self.assertRaises(RestError) as caught:
            self.api.call("GET", "/deep", auth=False)
        self.assertIn("sent something unreadable", str(caught.exception))

    def test_an_error_answer_nested_too_deeply_is_a_plain_rest_error(self):
        _Handler.routes = {"/deep": (429, {"Content-Type": "application/json"},
                                     b'{"error": "slow down", "deep": ' + NESTED + b"}")}
        with self.assertRaises(RestError) as caught:
            self.api.call("GET", "/deep", auth=False)
        self.assertEqual(caught.exception.status, 429)


if __name__ == "__main__":
    unittest.main()
