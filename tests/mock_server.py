"""A tiny stand-in for the Factory I/O Web API.

Supports the read endpoint plus the five write endpoints, so the runtime
control code (:mod:`factoryio_scene.faults`) can be tested without Factory I/O.
"""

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

# write endpoint -> (tag field it drives, whether the value is the flag itself)
_WRITE_ENDPOINTS = {
    "/api/tag/values-alwaysoff": "openCircuit",
    "/api/tag/values-alwayson": "shortCircuit",
}

_FAULT_ENDPOINTS = ("/api/tag/values-alwaysoff", "/api/tag/values-alwayson")


class _Handler(BaseHTTPRequestHandler):
    tags = TAGS

    # ------------------------------------------------------------------ GET
    def do_GET(self):  # noqa: N802
        if not self.path.startswith("/api/tags"):
            self.send_response(404)
            self.end_headers()
            return
        self._send(200, self.tags)

    # ------------------------------------------------------------------ PUT
    def do_PUT(self):  # noqa: N802
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length).decode("utf-8") if length else ""
        try:
            payload = json.loads(raw) if raw.strip() else []
        except json.JSONDecodeError:
            self._send(400, [{"code": 400, "error": "bad JSON"}])
            return

        path = self.path.split("?")[0]

        if path in _WRITE_ENDPOINTS:
            field = _WRITE_ENDPOINTS[path]
            for item in payload:
                tag = self._by_id(item.get("id"))
                if tag is not None:
                    tag[field] = bool(item.get("value"))
            self._send(200, payload)
            return

        if path == "/api/tag/values-force":
            for item in payload:
                tag = self._by_id(item.get("id"))
                if tag is not None:
                    tag["isForced"] = True
                    tag["forcedValue"] = item.get("value")
            self._send(200, payload)
            return

        if path == "/api/tag/values-release":
            for tag_id in payload:
                tag = self._by_id(tag_id)
                if tag is not None:
                    tag["isForced"] = False
                    tag["forcedValue"] = False
            self._send(200, payload)
            return

        if path == "/api/tag/values":
            for item in payload:
                tag = self._by_id(item.get("id"))
                if tag is None:
                    continue
                if (tag.get("kind") or "").lower() == "input":
                    self._send(200, [{"id": item.get("id"), "code": 406,
                                      "error": "Not allowed to set value of an input tag."}])
                    return
                tag["value"] = item.get("value")
            self._send(200, payload)
            return

        self._send(404, [{"code": 404, "error": "no such endpoint: %s" % path}])

    # -------------------------------------------------------------- helpers
    def _by_id(self, tag_id):
        for tag in self.tags:
            if tag.get("id") == tag_id:
                return tag
        return None

    def _send(self, status, obj):
        body = json.dumps(obj).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):  # silence
        pass


def fresh_tags() -> list:
    """A deep copy of :data:`TAGS`, so tests never share state."""
    return json.loads(json.dumps(TAGS))


def start(port: int = 0, tags=None):
    handler = type("Handler", (_Handler,), {"tags": tags if tags is not None else fresh_tags()})
    server = ThreadingHTTPServer(("127.0.0.1", port), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def base_url(server) -> str:
    return "http://127.0.0.1:%d" % server.server_address[1]
