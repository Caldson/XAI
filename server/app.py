"""XAI local API server and XAI Desktop backend.

Endpoints (OpenAI Chat Completions compatible):
  GET  /v1/models
  POST /v1/chat/completions
  POST /v1/messages            (Anthropic Messages compatible)
  GET  /api-docs/
  GET  /api/status
  POST /api/ui/chat            (Desktop UI, supports local / cloud / external providers)
"""
from __future__ import annotations

import argparse
import json
import os
import re
import socket
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR / "server"))
from model_engine import LocalEngine  # noqa: E402
from pricing import calculate, period_name  # noqa: E402
from tools import TOOL_SPECS, execute  # noqa: E402

XAI_CLOUD = os.environ.get("XAI_CLOUD_URL", "https://xai.caldson.us.ci")
VTX_API = os.environ.get("VTX_API", "https://xsmmc.caldson.us.ci/api")
MODEL_ID = "xring-ai:0.8b"
ENGINE = LocalEngine()

TOOL_PROMPT = """
你可以使用以下工具。需要调用工具时，只输出一个 JSON 对象，格式：
{"tool":"web-search","args":{"query":"..."}}
{"tool":"web-fetch","args":{"url":"..."}}
{"tool":"file-edit","args":{"path":"...","content":"...","mode":"write"}}
收到工具结果后继续回答；不需要工具时直接回答用户。可用工具：web-search、web-fetch、file-edit。
""".strip()


def prompt_chars(messages: list[dict]) -> int:
    total = 0
    for message in messages or []:
        content = message.get("content", "")
        if isinstance(content, list):
            content = " ".join(part.get("text", "") for part in content if isinstance(part, dict))
        total += len(str(content))
    return total


def simple_web_fetch(url: str, headers: dict | None = None, data: bytes | None = None, method: str = "GET") -> tuple[int, str]:
    request = urllib.request.Request(url, data=data, headers=headers or {}, method=method)
    with urllib.request.urlopen(request, timeout=120) as response:
        return response.status, response.read().decode("utf-8", "replace")


def call_openai(base_url: str, api_key: str, payload: dict) -> dict:
    url = base_url.rstrip("/") + "/chat/completions"
    headers = {"Content-Type": "application/json", "Authorization": f"Bearer {api_key or ''}"}
    status, body = simple_web_fetch(url, headers, json.dumps(payload).encode("utf-8"), "POST")
    if status >= 400:
        raise RuntimeError(body[:500])
    return json.loads(body)


def call_cloud(messages: list[dict], token: str, model: str, max_tokens: int, temperature: float, tools: bool) -> dict:
    payload = {
        "model": model or MODEL_ID,
        "messages": messages,
        "max_tokens": max_tokens,
        "temperature": temperature,
        "stream": False,
    }
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    status, body = simple_web_fetch(XAI_CLOUD.rstrip("/") + "/v1/chat/completions", headers, json.dumps(payload).encode("utf-8"), "POST")
    if status >= 400:
        raise RuntimeError(body[:500])
    return json.loads(body)


def extract_tool_call(text: str) -> tuple[str, dict] | None:
    match = re.search(r"\{[\s\S]*?\"tool\"[\s\S]*?\}", text)
    if not match:
        return None
    try:
        data = json.loads(match.group(0))
        if "tool" in data:
            return str(data["tool"]), data.get("args") or {}
    except Exception:
        return None
    return None


def local_chat(messages: list[dict], use_tools: bool, max_tokens: int, temperature: float) -> dict:
    working = [dict(m) for m in messages]
    if use_tools:
        working = [{"role": "system", "content": TOOL_PROMPT}] + working
    all_usage = {"prompt_tokens": 0, "completion_tokens": 0}
    for round_index in range(4):
        text, usage = ENGINE.chat(working, max_tokens=max_tokens, temperature=temperature)
        all_usage["prompt_tokens"] += usage["prompt_tokens"]
        all_usage["completion_tokens"] += usage["completion_tokens"]
        call = extract_tool_call(text) if use_tools and round_index < 3 else None
        if not call:
            return {"content": text, "tool_calls": [], "usage": all_usage, "tool_log": working if round_index else []}
        name, args = call
        result = execute(name, args)
        working.append({"role": "assistant", "content": text})
        working.append({"role": "user", "content": f"[工具 {name} 返回]\n{result}\n请基于以上结果回答用户。"})
    return {"content": text, "tool_calls": [], "usage": all_usage}


def openai_external(base_url: str, api_key: str, model: str, messages: list[dict], use_tools: bool, max_tokens: int, temperature: float) -> dict:
    working = [dict(m) for m in messages]
    usage = {"prompt_tokens": 0, "completion_tokens": 0}
    for round_index in range(5):
        payload = {"model": model, "messages": working, "max_tokens": max_tokens, "temperature": temperature}
        if use_tools:
            payload["tools"] = TOOL_SPECS
            payload["tool_choice"] = "auto"
        data = call_openai(base_url, api_key, payload)
        choice = (data.get("choices") or [{}])[0]
        message = choice.get("message") or {}
        usage["prompt_tokens"] += int((data.get("usage") or {}).get("prompt_tokens") or 0)
        usage["completion_tokens"] += int((data.get("usage") or {}).get("completion_tokens") or 0)
        calls = message.get("tool_calls") or []
        if not calls or round_index >= 4:
            content = message.get("content") or ""
            return {"content": content, "tool_calls": calls, "usage": usage}
        working.append(message)
        for call in calls:
            fn = call.get("function") or {}
            try:
                args = json.loads(fn.get("arguments") or "{}")
            except Exception:
                args = {}
            result = execute(fn.get("name", ""), args)
            working.append({"role": "tool", "tool_call_id": call.get("id", ""), "content": result})
    return {"content": "", "tool_calls": [], "usage": usage}


class Handler(BaseHTTPRequestHandler):
    server_version = "XAI/0.8b"

    def log_message(self, fmt, *args):
        print("[xai]", fmt % args, flush=True)

    def _json(self, status: int, data: dict):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def _html(self, status: int, text: str):
        body = text.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(body)

    def _body(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        try:
            return json.loads(raw.decode("utf-8") or "{}")
        except Exception:
            return {}

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "authorization, content-type, x-api-key, anthropic-version, x-xai-token")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.end_headers()

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        if path in ("/", "/index.html"):
            self._html(200, (BASE_DIR / "desktop" / "web" / "index.html").read_text("utf-8"))
            return
        if path in ("/api-docs", "/api-docs/", "/docs"):
            self._html(200, (BASE_DIR / "API-docs.html").read_text("utf-8"))
            return
        if path == "/v1/models":
            self._json(200, {"object": "list", "data": [{"id": MODEL_ID, "object": "model", "owned_by": "xring", "created": 0}]})
            return
        if path == "/api/status":
            self._json(200, {"ok": True, "model": MODEL_ID, "engine": ENGINE.status(), "period": period_name(), "cloud": XAI_CLOUD})
            return
        if path == "/api/tools":
            self._json(200, {"tools": [t["function"]["name"] for t in TOOL_SPECS]})
            return
        self._json(404, {"error": {"message": "not found", "type": "not_found"}})

    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        body = self._body()
        if path in ("/v1/chat/completions", "/v1/messages"):
            self._openai_compatible(path, body)
            return
        if path == "/api/ui/chat":
            self._ui_chat(body)
            return
        if path == "/api/ui/tool":
            name = body.get("tool", "")
            args = body.get("args") or {}
            self._json(200, {"ok": True, "result": execute(name, args)})
            return
        self._json(404, {"error": {"message": "not found", "type": "not_found"}})

    def _openai_compatible(self, path: str, body: dict):
        messages = body.get("messages") or []
        if not isinstance(messages, list):
            self._json(400, {"error": {"message": "messages must be an array"}})
            return
        model = str(body.get("model") or MODEL_ID)
        max_tokens = int(body.get("max_tokens") or body.get("max_completion_tokens") or 256)
        temperature = float(body.get("temperature", 0.7))
        tools = bool(body.get("tools")) and path == "/v1/chat/completions"
        try:
            result = local_chat(messages, tools, max_tokens, temperature)
        except Exception as error:
            self._json(500, {"error": {"message": str(error), "type": "engine_error"}})
            return
        usage = result.get("usage") or {}
        prompt_tokens = int(usage.get("prompt_tokens") or 0)
        completion_tokens = int(usage.get("completion_tokens") or 0)
        content = result.get("content") or ""
        if path == "/v1/messages":
            self._json(200, {
                "id": "msg_" + uuid.uuid4().hex, "type": "message", "role": "assistant", "model": model,
                "content": [{"type": "text", "text": content}],
                "stop_reason": "end_turn", "stop_sequence": None,
                "usage": {"input_tokens": prompt_tokens, "output_tokens": completion_tokens},
            })
            return
        self._json(200, {
            "id": "chatcmpl-" + uuid.uuid4().hex, "object": "chat.completion", "created": int(time.time()), "model": model,
            "choices": [{"index": 0, "message": {"role": "assistant", "content": content}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": prompt_tokens, "completion_tokens": completion_tokens, "total_tokens": prompt_tokens + completion_tokens},
        })

    def _ui_chat(self, body: dict):
        provider = str(body.get("provider") or "local")
        messages = body.get("messages") or []
        tools = bool(body.get("tools", True))
        max_tokens = int(body.get("max_tokens") or 256)
        temperature = float(body.get("temperature", 0.7))
        token = str(body.get("token") or "")
        try:
            if provider == "local":
                result = local_chat(messages, tools, max_tokens, temperature)
            elif provider == "cloud":
                cloud = call_cloud(messages, token, MODEL_ID, max_tokens, temperature, tools)
                choice = (cloud.get("choices") or [{}])[0].get("message") or {}
                result = {"content": choice.get("content") or "", "tool_calls": choice.get("tool_calls") or [], "usage": cloud.get("usage") or {}, "billing": cloud.get("xai_billing")}
            else:
                result = openai_external(str(body.get("baseUrl") or ""), str(body.get("apiKey") or ""), str(body.get("model") or "gpt-4o-mini"), messages, tools, max_tokens, temperature)
        except Exception as error:
            self._json(502, {"error": {"message": str(error)}})
            return
        self._json(200, {"ok": True, "provider": provider, "result": result})


def port_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        return sock.connect_ex(("127.0.0.1", port)) != 0


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=0)
    args = parser.parse_args()
    candidates = [args.port] if args.port else [4350, 4372, 5050, 8080]
    port = next((p for p in candidates if port_free(p)), candidates[0])
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print(f"XAI Desktop/API listening on http://127.0.0.1:{port}", flush=True)
    print(f"OpenAI base URL: http://127.0.0.1:{port}/v1/", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
