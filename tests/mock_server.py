"""A tiny stand-in for the Factory I/O Web API (``/api/tags``)."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

TAGS = [
    {"name": "Lids emitter", "id": "t4", "address": 4, "type": "Bit", "kind": "Output",
     "value": True, "openCircuit": False, "shortCircuit": False,
     "isForced": False, "forcedValue": False},
    {"name": "Bases emitter", "id": "t11", "address": 11, "type": "Bit", "kind": "Output",
     "value": True, "openCircuit": False, "shortCircuit": False,
     "isForced": False, "forcedValue": False},
    {"name": "Bases center (produce lids)", "id": "t7", "address": 7, "type": "Bit", "kind": "Output",
     "value": False, "openCircuit": False, "shortCircuit": False,
     "isForced": False, "forcedValue": False},
    {"name": "Lids center (busy)", "id": "i0", "address": 0, "type": "Bit", "kind": "Input",
     "value": True, "openCircuit": False, "shortCircuit": False,
     "isForced": False, "forcedValue": False},
]


class _Handler(BaseHTTPRequestHandler):
    tags = TAGS

    def do_GET(self):  # noqa: N802
        if not self.path.startswith("/api/tags"):
            self.send_response(404)
            self.end_headers()
            return
        body = json.dumps(self.tags).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):  # silence
        pass


def start(port: int = 0, tags=None):
    handler = type("Handler", (_Handler,), {"tags": tags if tags is not None else TAGS})
    server = ThreadingHTTPServer(("127.0.0.1", port), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def base_url(server) -> str:
    return "http://127.0.0.1:%d" % server.server_address[1]
