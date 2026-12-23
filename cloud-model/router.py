#!/usr/bin/env python3
"""Authenticated model router in front of XAI's llama.cpp servers.

Used by the cloud deployment (Oracle Always Free / VPS):

  Worker --(Bearer key)--> https://upstream.caldson.us.ci (cloudflared)
         --> this router on 127.0.0.1:18080
         --> xring-ai2.0:0.8b -> 127.0.0.1:8081
             xring-ai2.0:0.5b -> 127.0.0.1:8082

Environment:
  XAI_UPSTREAM_KEY   shared secret; must equal Worker secret UPSTREAM_API_KEY
  XAI_ROUTER_PORT    optional, default 18080

Only the OpenAI-compatible POST /v1/chat/completions is routed. Unknown
models get 404 (the Worker may still fall back for legacy xring-ai1.0).
"""
from __future__ import annotations

import http.server
import json
import os
import sys
import urllib.error
import urllib.request

KEY = os.environ.get("XAI_UPSTREAM_KEY", "").strip()
PORT = int(os.environ.get("XAI_ROUTER_PORT", "18080"))
ROUTES = {
    "xring-ai2.0:0.8b": "http://127.0.0.1:8081",
    "xring-ai2.0:0.5b": "http://127.0.0.1:8082",
}
HOST = "127.0.0.1"

if not KEY:
    sys.exit("XAI_UPSTREAM_KEY is required")


class Handler(http.server.BaseHTTPRequestHandler):
    server_version = "XAIUpstreamRouter/2.0"

    def log_message(self, fmt, *args):
        sys.stderr.write("[router] " + (fmt % args) + "\n")
        sys.stderr.flush()

    def _send(self, status, payload, content_type="application/json"):
        body = payload if isinstance(payload, (bytes, bytearray)) else json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _authorized(self):
        return self.headers.get("Authorization", "") == "Bearer " + KEY

    def _forward(self, body):
        if not self._authorized():
            self._send(401, {"error": {"message": "unauthorized", "type": "authentication_error"}})
            return
        try:
            model = str(json.loads(body.decode("utf-8")).get("model") or "")
        except Exception:  # noqa: BLE001
            self._send(400, {"error": {"message": "invalid JSON body", "type": "bad_request"}})
            return
        target = ROUTES.get(model)
        if not target:
            self._send(404, {"error": {"message": "unknown model: " + model, "type": "model_not_found"}})
            return
        request = urllib.request.Request(target + self.path, data=body, method="POST")
        request.add_header("Authorization", "Bearer " + KEY)
        request.add_header("Content-Type", self.headers.get("Content-Type", "application/json"))
        try:
            with urllib.request.urlopen(request, timeout=600) as response:
                self._send(response.status, response.read(), response.headers.get("Content-Type", "application/json"))
        except urllib.error.HTTPError as error:
            self._send(error.code, error.read(), error.headers.get("Content-Type", "application/json"))
        except Exception as error:  # noqa: BLE001
            self._send(502, {"error": {"message": "upstream router: " + str(error), "type": "upstream_error"}})

    def do_GET(self):
        if self.path in ("/", "/health"):
            self._send(200, {"ok": True, "service": "xai-upstream-router", "routes": list(ROUTES)})
            return
        if self.path == "/v1/models":
            self._send(200, {"object": "list", "data": [{"id": model, "object": "model", "owned_by": "xring", "created": 0} for model in ROUTES]})
            return
        self._send(404, {"error": {"message": "not found"}})

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else b""
        self._forward(body)


if __name__ == "__main__":
    print(f"XAI router listening on http://{HOST}:{PORT} -> {ROUTES}", flush=True)
    http.server.ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()
