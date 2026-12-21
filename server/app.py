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
from tools import ALLOWED_BY_MODE, CLOUD_TOOL_SPECS, DEFAULT_WORKSPACE, LOCAL_TOOL_SPECS, MODE_CONFIRM_COMMAND, VALID_MODES, execute  # noqa: E402

XAI_CLOUD = os.environ.get("XAI_CLOUD_URL", "https://xai.caldson.us.ci")
VTX_API = os.environ.get("VTX_API", "https://xsmmc.caldson.us.ci/api")
MODEL_ID = "xring-ai:0.8b"
ENGINE = LocalEngine()
PENDING: dict[str, dict] = {}
WORKSPACE_FILE = BASE_DIR / "workspace" / ".xai_workspaces.json"

IDENTITY_PROMPT = "你是 xring-ai:0.8b（XAI），由 XRing 开发的 AI 助手。你的名字是 xring-ai:0.8b；不要自称 Qwen、通义千问、阿里云或其他模型。请用简洁、准确的中文回答用户问题。"

TOOL_PROMPT = """
你是 xring-ai:0.8b（XAI），由 XRing 开发的 AI 助手。你的名字是 xring-ai:0.8b，不是 Qwen、通义千问、阿里云或其他模型。工具默认全部启用。需要调用工具时，只输出一个 JSON 对象，不要输出其他文字：
{"tool":"web-search","args":{"query":"..."}}
{"tool":"web-fetch","args":{"url":"..."}}
{"tool":"file-read","args":{"path":"..."}}
{"tool":"file-write","args":{"path":"...","content":"...","mode":"write"}}
{"tool":"list-dir","args":{"path":"..."}}
{"tool":"run-command","args":{"command":"..."}}
收到工具结果后继续回答；不需要工具时直接回答用户。只有需要调用工具时才输出上述 JSON 调用；不要把文件列表、总结等最终回答写成 JSON，也不要把工具结果 JSON 直接当作回答，最终回答必须使用自然语言。相对路径基于第一个工作区；写文件前先读取；运行命令只在允许的模式下可用。
""".strip()


def load_workspaces() -> list[str]:
    items = [str(DEFAULT_WORKSPACE)]
    try:
        saved = json.loads(WORKSPACE_FILE.read_text("utf-8"))
        if isinstance(saved, list):
            for item in saved:
                if isinstance(item, str) and Path(item).expanduser().is_dir() and item not in items:
                    items.append(item)
    except Exception:
        pass
    return items


def save_workspace(path: str) -> list[str]:
    items = load_workspaces()
    resolved = str(Path(path).expanduser().resolve())
    if not Path(resolved).is_dir():
        raise ValueError("文件夹不存在")
    if resolved not in items:
        items.append(resolved)
        WORKSPACE_FILE.write_text(json.dumps(items, ensure_ascii=False, indent=2), "utf-8")
    return items


def workspace_context(body: dict) -> dict:
    mode = str(body.get("mode") or "workspace-access")
    if mode not in VALID_MODES:
        mode = "workspace-access"
    workspaces = body.get("workspaces")
    if not isinstance(workspaces, list) or not workspaces:
        workspaces = load_workspaces()
    workspaces = [str(path) for path in workspaces if isinstance(path, str) and path.strip()]
    if not workspaces:
        workspaces = [str(DEFAULT_WORKSPACE)]
    return {"mode": mode, "workspaces": workspaces, "approved": bool(body.get("approved"))}


def prompt_chars(messages: list[dict]) -> int:
    total = 0
    for message in messages or []:
        content = message.get("content", "")
        if isinstance(content, list):
            content = " ".join(part.get("text", "") for part in content if isinstance(part, dict))
        total += len(str(content))
    return total


def simple_web_fetch(url: str, headers: dict | None = None, data: bytes | None = None, method: str = "GET") -> tuple[int, str]:
    merged = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"}
    merged.update(headers or {})
    request = urllib.request.Request(url, data=data, headers=merged, method=method)
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            return response.status, response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as error:
        return error.code, error.read().decode("utf-8", "replace")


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
    decoder = json.JSONDecoder()
    for index, char in enumerate(text or ""):
        if char != "{":
            continue
        try:
            data, _end = decoder.raw_decode(text[index:])
        except Exception:
            continue
        if isinstance(data, dict) and "tool" in data:
            return str(data["tool"]), data.get("args") or {}
    return None


def humanize_json_reply(text: str) -> str:
    """If a small model answers with a JSON blob instead of prose, render it readably."""
    raw = str(text or "").strip()
    candidate = raw
    fenced = re.match(r"^```(?:json)?\s*([\s\S]*?)\s*```$", raw, re.I)
    if fenced:
        candidate = fenced.group(1).strip()
    if not candidate.startswith("{") and not candidate.startswith("["):
        return text
    try:
        data = json.loads(candidate)
    except Exception:
        return text
    if isinstance(data, dict) and "tool" in data:
        return text
    if isinstance(data, dict):
        file_list = data.get("file-list") or data.get("files") or data.get("file_list") or data.get("entries")
        summary = data.get("summary") or data.get("总结") or data.get("description")
        if isinstance(file_list, list) or summary:
            lines: list[str] = []
            if isinstance(file_list, list):
                lines.append("文件列表：")
                for item in file_list:
                    if isinstance(item, dict):
                        label = item.get("name") or item.get("path") or item
                        lines.append(f"- {label}")
                    else:
                        lines.append(f"- {item}")
            if summary:
                if lines:
                    lines.append("")
                lines.append("总结：" + str(summary))
            if lines:
                return "\n".join(lines)
        lines = []
        for key, value in data.items():
            if isinstance(value, (dict, list)):
                value = json.dumps(value, ensure_ascii=False)
            lines.append(f"{key}：{value}")
        return "\n".join(lines) if lines else text
    if isinstance(data, list):
        return "\n".join(f"- {item if isinstance(item, str) else json.dumps(item, ensure_ascii=False)}" for item in data)
    return text


def _tool_prompt(ctx: dict) -> str:
    mode = ctx["mode"]
    allowed = sorted(ALLOWED_BY_MODE.get(mode, []))
    confirm = "；运行命令需要用户确认" if mode in MODE_CONFIRM_COMMAND else ""
    return TOOL_PROMPT + "\n当前权限模式：" + mode + "。可用工具：" + "、".join(allowed) + confirm + "。工作区：" + "；".join(ctx["workspaces"]) + "。只读模式下不要尝试写文件或运行命令。"


def _request_approval(state: dict, description: str) -> dict:
    approval_id = uuid.uuid4().hex
    PENDING[approval_id] = state
    if len(PENDING) > 20:
        for stale in list(PENDING.keys())[:-20]:
            PENDING.pop(stale, None)
    return {"approval_required": True, "approval_id": approval_id, "description": description}


def _local_step(working: list[dict], ctx: dict, max_tokens: int, temperature: float, start_round: int = 0, usage: dict | None = None) -> dict:
    all_usage = usage or {"prompt_tokens": 0, "completion_tokens": 0}
    for round_index in range(start_round, 5):
        text, step_usage = ENGINE.chat(working, max_tokens=max_tokens, temperature=temperature)
        all_usage["prompt_tokens"] += step_usage["prompt_tokens"]
        all_usage["completion_tokens"] += step_usage["completion_tokens"]
        call = extract_tool_call(text) if round_index < 4 else None
        if not call:
            return {"content": humanize_json_reply(text), "tool_calls": [], "usage": all_usage, "tool_log": working if round_index else []}
        name, args = call
        result = execute(name, args, ctx)
        try:
            parsed = json.loads(result)
        except Exception:
            parsed = {}
        if parsed.get("approval_required"):
            state = {"kind": "local", "working": working + [{"role": "assistant", "content": text}], "pending": {"name": name, "args": args, "text": text}, "round": round_index + 1, "usage": all_usage, "max_tokens": max_tokens, "temperature": temperature, "ctx": ctx}
            approval = _request_approval(state, f"运行命令：{args.get('command', '')}")
            return {"content": text, "tool_calls": [], "usage": all_usage, "approval_required": approval, "tool_log": working}
        working.append({"role": "assistant", "content": text})
        working.append({"role": "user", "content": f"[工具 {name} 返回]\n{result}\n请基于以上结果回答用户。"})
    return {"content": "", "tool_calls": [], "usage": all_usage}


def local_chat(messages: list[dict], ctx: dict, max_tokens: int, temperature: float, use_tools: bool = True) -> dict:
    working = [{"role": "system", "content": _tool_prompt(ctx)}] + [dict(m) for m in messages] if use_tools else [{"role": "system", "content": IDENTITY_PROMPT}] + [dict(m) for m in messages]
    return _local_step(working, ctx, max_tokens, temperature)


def _external_step(working: list[dict], ctx: dict, base_url: str, api_key: str, model: str, max_tokens: int, temperature: float, start_round: int = 0, usage: dict | None = None, use_tools: bool = True) -> dict:
    all_usage = usage or {"prompt_tokens": 0, "completion_tokens": 0}
    for round_index in range(start_round, 6):
        payload = {"model": model, "messages": working, "max_tokens": max_tokens, "temperature": temperature}
        if use_tools:
            payload["tools"] = LOCAL_TOOL_SPECS
            payload["tool_choice"] = "auto"
        data = call_openai(base_url, api_key, payload)
        choice = (data.get("choices") or [{}])[0]
        message = choice.get("message") or {}
        all_usage["prompt_tokens"] += int((data.get("usage") or {}).get("prompt_tokens") or 0)
        all_usage["completion_tokens"] += int((data.get("usage") or {}).get("completion_tokens") or 0)
        calls = message.get("tool_calls") or []
        if not calls or round_index >= 5:
            return {"content": humanize_json_reply(message.get("content") or ""), "tool_calls": calls, "usage": all_usage}
        needs_approval = any((call.get("function") or {}).get("name") in ("run-command", "run_command", "runcommand") for call in calls)
        if needs_approval and ctx["mode"] in MODE_CONFIRM_COMMAND and not ctx.get("approved"):
            commands = []
            for call in calls:
                fn = call.get("function") or {}
                if fn.get("name") in ("run-command", "run_command", "runcommand"):
                    try:
                        commands.append(json.loads(fn.get("arguments") or "{}").get("command", ""))
                    except Exception:
                        commands.append(str(fn.get("arguments") or ""))
            state = {"kind": "external", "working": working + [message], "calls": calls, "round": round_index + 1, "usage": all_usage, "max_tokens": max_tokens, "temperature": temperature, "ctx": ctx, "base_url": base_url, "api_key": api_key, "model": model, "use_tools": use_tools}
            approval = _request_approval(state, "运行命令：" + "；".join(commands))
            approval["approval_required"] = True
            return {"content": message.get("content") or "", "tool_calls": calls, "usage": all_usage, "approval_required": approval}
        working.append(message)
        for call in calls:
            fn = call.get("function") or {}
            try:
                args = json.loads(fn.get("arguments") or "{}")
            except Exception:
                args = {}
            result = execute(fn.get("name", ""), args, ctx)
            working.append({"role": "tool", "tool_call_id": call.get("id", ""), "content": result})
    return {"content": "", "tool_calls": [], "usage": all_usage}


def openai_external(base_url: str, api_key: str, model: str, messages: list[dict], ctx: dict, max_tokens: int, temperature: float, use_tools: bool = True) -> dict:
    return _external_step([dict(m) for m in messages], ctx, base_url, api_key, model, max_tokens, temperature, use_tools=use_tools)


def resume_pending(approval_id: str, allow: bool) -> dict:
    state = PENDING.pop(str(approval_id or ""), None)
    if not state:
        raise RuntimeError("审批请求已过期或不存在")
    kind = state["kind"]
    ctx = state["ctx"]
    if kind == "local":
        pending = state["pending"]
        result = execute(pending["name"], pending["args"], {**ctx, "approved": True}) if allow else json.dumps({"denied": True, "message": "用户拒绝运行该命令"}, ensure_ascii=False)
        working = state["working"] + [{"role": "user", "content": f"[工具 {pending['name']} 返回]\n{result}\n请基于以上结果回答用户。"}]
        return _local_step(working, ctx, state["max_tokens"], state["temperature"], state["round"], state["usage"])
    working = state["working"]
    for call in state["calls"]:
        fn = call.get("function") or {}
        try:
            args = json.loads(fn.get("arguments") or "{}")
        except Exception:
            args = {}
        result = execute(fn.get("name", ""), args, {**ctx, "approved": True}) if allow else json.dumps({"denied": True, "message": "用户拒绝运行该命令"}, ensure_ascii=False)
        working.append({"role": "tool", "tool_call_id": call.get("id", ""), "content": result})
    return _external_step(working, ctx, state["base_url"], state["api_key"], state["model"], state["max_tokens"], state["temperature"], state["round"], state["usage"], state.get("use_tools", True))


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
            self._json(200, {"tools": [t["function"]["name"] for t in LOCAL_TOOL_SPECS], "modes": VALID_MODES, "default_mode": "workspace-access", "default_workspace": str(DEFAULT_WORKSPACE)})
            return
        if path == "/api/ui/workspaces":
            self._json(200, {"ok": True, "workspaces": load_workspaces(), "default": str(DEFAULT_WORKSPACE)})
            return
        if path in ("/api/me/usage", "/api/me/budget"):
            self._cloud_proxy("GET")
            return
        self._json(404, {"error": {"message": "not found", "type": "not_found"}})

    def _cloud_proxy(self, method: str):
        auth = self.headers.get("Authorization") or ""
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length and method != "GET" else None
        headers = {"Authorization": auth, "Content-Type": "application/json", "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"}
        request = urllib.request.Request(XAI_CLOUD.rstrip("/") + self.path, data=raw, headers=headers, method=method)
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                self._raw_json(response.status, response.read().decode("utf-8", "replace"))
        except urllib.error.HTTPError as error:
            self._raw_json(error.code, error.read().decode("utf-8", "replace"))
        except Exception as error:
            self._json(502, {"error": {"message": str(error)}})

    def _raw_json(self, status: int, text: str):
        body = text.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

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
        if path == "/api/ui/approve":
            try:
                result = resume_pending(str(body.get("approval_id") or ""), bool(body.get("allow")))
                self._json(200, {"ok": True, "result": result})
            except Exception as error:
                self._json(400, {"error": {"message": str(error)}})
            return
        if path == "/api/ui/workspaces":
            try:
                workspaces = save_workspace(str(body.get("path") or ""))
                self._json(200, {"ok": True, "workspaces": workspaces})
            except Exception as error:
                self._json(400, {"error": {"message": str(error)}})
            return
        if path == "/api/ui/read-file":
            ctx = workspace_context(body)
            result = execute("file-read", {"path": body.get("path", ""), "max_chars": body.get("max_chars", 20000)}, ctx)
            try:
                payload = json.loads(result)
            except Exception:
                payload = {"error": result}
            self._json(200 if payload.get("ok") else 400, payload)
            return
        if path == "/api/ui/tool":
            name = body.get("tool", "")
            args = body.get("args") or {}
            self._json(200, {"ok": True, "result": execute(name, args, workspace_context(body))})
            return
        if path in ("/api/me/budget", "/api/me/apikeys") or re.match(r"^/api/me/apikeys/[^/]+$", path):
            self._cloud_proxy("POST" if path != "/api/me/apikeys" or self.command != "DELETE" else "DELETE")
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
        ctx = workspace_context(body)
        try:
            result = local_chat(messages, ctx, max_tokens, temperature, use_tools=bool(body.get("tools")))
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
        max_tokens = int(body.get("max_tokens") or 512)
        temperature = float(body.get("temperature", 0.7))
        token = str(body.get("token") or "")
        ctx = workspace_context(body)
        try:
            if provider == "local":
                result = local_chat(messages, ctx, max_tokens, temperature)
            elif provider == "ollama":
                base_url = str(body.get("ollamaUrl") or "http://127.0.0.1:11434/v1").rstrip("/")
                model = str(body.get("ollamaModel") or "xring-ai:0.8b")
                try:
                    result = openai_external(base_url, "ollama", model, messages, ctx, max_tokens, temperature, use_tools=True)
                except Exception:
                    result = openai_external(base_url, "ollama", model, messages, ctx, max_tokens, temperature, use_tools=False)
            elif provider == "cloud":
                cloud_body = {
                    "model": MODEL_ID, "messages": messages, "max_tokens": max_tokens,
                    "temperature": temperature, "stream": False,
                    "tools": CLOUD_TOOL_SPECS, "tool_choice": "auto",
                }
                if ctx.get("approved"):
                    cloud_body["approved"] = True
                cloud = call_cloud(messages, token, MODEL_ID, max_tokens, temperature, True)
                choice = (cloud.get("choices") or [{}])[0].get("message") or {}
                result = {"content": choice.get("content") or "", "tool_calls": choice.get("tool_calls") or [], "usage": cloud.get("usage") or {}, "billing": cloud.get("xai_billing")}
            else:
                result = openai_external(str(body.get("baseUrl") or ""), str(body.get("apiKey") or ""), str(body.get("model") or "gpt-4o-mini"), messages, ctx, max_tokens, temperature)
        except Exception as error:
            self._json(502, {"error": {"message": str(error)}})
            return
        if isinstance(result, dict) and isinstance(result.get("content"), str):
            result["content"] = humanize_json_reply(result["content"])
        self._json(200, {"ok": True, "provider": provider, "mode": ctx["mode"], "workspaces": ctx["workspaces"], "result": result})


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
