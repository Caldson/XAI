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
from tools import ALLOWED_BY_MODE, APPROVAL_TOOLS, DEFAULT_WORKSPACE, GIT_TOOLS, LOCAL_TOOL_SPECS, MODE_CONFIRM_COMMAND, VALID_MODES, execute, normalize_tool_name  # noqa: E402

XAI_CLOUD = os.environ.get("XAI_CLOUD_URL", "https://xai.caldson.us.ci")
VTX_API = os.environ.get("VTX_API", "https://xsmmc.caldson.us.ci/api")
MODEL_ID = "xring-ai1.0:0.8b"
CLOUD_MODEL_ID = os.environ.get("XAI_CLOUD_MODEL", "xring-ai2.0:0.5b")
ENGINE = LocalEngine()
PENDING: dict[str, dict] = {}
WORKSPACE_FILE = BASE_DIR / "workspace" / ".xai_workspaces.json"

IDENTITY_PROMPT = "你是 xring-ai1.0:0.8b（XAI），由 XRing 开发的 AI 助手。你的名字是 xring-ai1.0:0.8b；不要自称 Qwen、通义千问、阿里云或其他模型。请用简洁、准确的中文回答用户问题；不要重复同一句话；不确定时直接说明不知道。"

TOOL_PROMPT = """
你是 xring-ai1.0:0.8b（XAI），由 XRing 开发的 AI 助手。你的名字是 xring-ai1.0:0.8b，不是 Qwen、通义千问、阿里云或其他模型。工具默认全部启用。需要调用工具时，只输出一个 JSON 对象，不要输出其他文字：
{"tool":"web-search","args":{"query":"..."}}
{"tool":"web-fetch","args":{"url":"..."}}
{"tool":"file-read","args":{"path":"...","start_line":1,"end_line":50}}
{"tool":"file-write","args":{"description":"...","path":"...","content":"...","mode":"write"}}
{"tool":"list-dir","args":{"path":"..."}}
{"tool":"run-command","args":{"description":"...","command":"..."}}
{"tool":"git-commit","args":{"description":"...","message":"..."}}
{"tool":"git-push","args":{"description":"..."}}
{"tool":"git-fetch","args":{"description":"..."}}
{"tool":"git-pull","args":{"description":"..."}}
file-read 的 start_line/end_line 可选（1 开始；只给开始行则读到末尾，只给结束行则从第一行读起）。run-command 使用 PowerShell 执行；git 工具在当前工作区执行。收到工具结果后继续回答；不需要工具时直接回答用户。只有需要调用工具时才输出上述 JSON 调用；不要把文件列表、总结等最终回答写成 JSON，也不要把工具结果 JSON 直接当作回答，最终回答必须使用自然语言。当用户要求创建、修改、读取文件，运行命令或进行 git 操作时，必须先输出对应工具 JSON 并等待工具返回，不能只口头声称已完成。尤其当用户询问“某个文件是否存在”“列出目录”“读取文件内容”时，第一轮必须只输出 list-dir 或 file-read 的 JSON，不能凭记忆直接回答；收到工具结果后再回答。相对路径基于第一个工作区；写文件前先读取；运行命令只在允许的模式下可用。回答简洁，不要重复同一句话。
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


def call_cloud(messages: list[dict], token: str, model: str, max_tokens: int, temperature: float, tool_specs: list[dict] | None = None) -> dict:
    """Call XAI Cloud.

    When tool_specs is provided we ask the Worker to return tool calls without
    executing them (X-XAI-Client-Tools: 1), so XAI Desktop can run the user's
    file/command tools locally under its own permission and approval rules.
    """
    payload = {
        "model": model or MODEL_ID,
        "messages": messages,
        "max_tokens": max_tokens,
        "temperature": temperature,
        "stream": False,
    }
    if tool_specs:
        payload["tools"] = tool_specs
        payload["tool_choice"] = "auto"
    headers = {"Content-Type": "application/json", "X-XAI-Channel": "chat"}
    if tool_specs is not None:
        headers["X-XAI-Client-Tools"] = "1"
    if token:
        headers["Authorization"] = f"Bearer {token}"
    status, body = simple_web_fetch(XAI_CLOUD.rstrip("/") + "/v1/chat/completions", headers, json.dumps(payload).encode("utf-8"), "POST")
    if status >= 400:
        raise RuntimeError(body[:500])
    return json.loads(body)


KNOWN_TOOL_NAMES = {normalize_tool_name((tool.get("function") or {}).get("name", "")) for tool in LOCAL_TOOL_SPECS}
TOOL_REQUIRED = {
    normalize_tool_name((tool.get("function") or {}).get("name", "")): set(((tool.get("function") or {}).get("parameters") or {}).get("required") or [])
    for tool in LOCAL_TOOL_SPECS
}


def tool_call_from_dict(data) -> tuple[str, dict] | None:
    if not isinstance(data, dict):
        return None
    name = data.get("tool") or data.get("name")
    if not name and data.get("type") in KNOWN_TOOL_NAMES:
        name = data.get("type")
    if not name:
        return None
    args = data.get("args")
    if args is None:
        args = data.get("arguments")
    if args is None:
        args = data.get("parameters")
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except Exception:
            args = {}
    name = normalize_tool_name(str(name))
    if name not in KNOWN_TOOL_NAMES:
        return None
    return name, args if isinstance(args, dict) else {}


def tool_call_from_any(data):
    call = tool_call_from_dict(data)
    if call:
        return call
    if isinstance(data, (list, tuple)) and len(data) == 2 and isinstance(data[0], str) and isinstance(data[1], dict):
        name = normalize_tool_name(data[0])
        if name in KNOWN_TOOL_NAMES:
            return name, data[1]
    return None


LOOSE_TOOL_RE = re.compile(r'\[tool\s*=\s*["\']?([A-Za-z0-9_-]+)["\']?\]\s*(?:args\s*:\s*)?(\{[^{}]*\})', re.S)


def parse_loose_tool_call(text: str) -> tuple[str, dict] | None:
    match = LOOSE_TOOL_RE.search(text or "")
    if not match:
        return None
    name = normalize_tool_name(match.group(1))
    if name not in KNOWN_TOOL_NAMES:
        return None
    raw = match.group(2)
    args: dict = {}
    for key in ("path", "query", "url", "command", "description", "message", "content", "start_line", "end_line", "max_chars"):
        found = re.search(rf'{key}\s*:\s*"([^"]*)"', raw) or re.search(rf"{key}\s*:\s*'([^']*)'", raw)
        if not found:
            continue
        value = found.group(1)
        if key in ("start_line", "end_line", "max_chars"):
            try:
                value = int(value)
            except Exception:
                pass
        args[key] = value
    return name, args


def parse_fenced_tool_call(text: str) -> tuple[str, dict] | None:
    """Parse a fenced tool call even when the 0.8B model emits a Windows path with a trailing backslash (invalid JSON)."""
    for block in re.findall(r'```(?:json)?\s*([\s\S]*?)```', text or "", re.I):
        if '"tool"' not in block and '"type"' not in block and '"name"' not in block:
            continue
        name_match = re.search(r'"(?:tool|type|name)"\s*:\s*"([\w-]+)"', block)
        if not name_match:
            continue
        name = normalize_tool_name(name_match.group(1))
        if name not in KNOWN_TOOL_NAMES:
            continue
        args: dict = {}
        for key in ("path", "query", "url", "command", "description", "message", "content", "start_line", "end_line", "max_chars"):
            found = re.search(rf'"{key}"\s*:\s*"([^"]*)"', block)
            if not found:
                continue
            value = found.group(1)
            if key in ("start_line", "end_line", "max_chars"):
                try:
                    value = int(value)
                except Exception:
                    pass
            args[key] = value
        return name, args
    return None


def extract_tool_call(text: str) -> tuple[str, dict] | None:
    decoder = json.JSONDecoder()
    for index, char in enumerate(text or ""):
        if char not in "{[":
            continue
        try:
            data, _end = decoder.raw_decode(text[index:])
        except Exception:
            continue
        call = tool_call_from_any(data)
        if call:
            return call
    return parse_fenced_tool_call(text) or parse_loose_tool_call(text)


CLOUD_XML_BLOCK_RE = re.compile(r"<tool_call>\s*([\s\S]*?)\s*</tool_call>", re.I)
CLOUD_XML_FUNCTION_RE = re.compile(r"<function=([A-Za-z0-9_.-]+)>\s*([\s\S]*?)\s*</function>", re.I)
CLOUD_XML_PARAM_RE = re.compile(r"<parameter=([A-Za-z0-9_.-]+)>\s*([\s\S]*?)\s*</parameter>", re.I)


def strip_cloud_tool_markup(text: str) -> str:
    """Remove Qwen-style XML tool markers some cloud models repeat in content."""
    return CLOUD_XML_BLOCK_RE.sub("", str(text or "")).strip()


def parse_cloud_xml_tool_calls(text: str) -> list[tuple[str, dict]]:
    """Parse <tool_call><function=name><parameter=key>value ... blocks."""
    calls: list[tuple[str, dict]] = []
    for block in CLOUD_XML_BLOCK_RE.findall(str(text or "")):
        if block.lstrip().startswith(("{", "[")):
            extracted = extract_tool_call(block)
            if extracted:
                calls.append(extracted)
                continue
        for function in CLOUD_XML_FUNCTION_RE.finditer(block):
            name = normalize_tool_name(function.group(1))
            args: dict = {}
            for parameter in CLOUD_XML_PARAM_RE.finditer(function.group(2)):
                args[parameter.group(1)] = parameter.group(2).strip("\r\n")
            calls.append((name, args))
    return calls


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
    if isinstance(data, dict) and tool_call_from_any(data):
        return text
    if isinstance(data, list) and tool_call_from_any(data):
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


def _dedupe_segment(segment: str) -> str:
    """Cut off degenerate repetition loops produced by small models."""
    lines = segment.splitlines()
    seen: dict[str, int] = {}
    kept: list[str] = []
    for line in lines:
        key = re.sub(r"\s+", "", line)
        if len(key) >= 8:
            recent = [re.sub(r"\s+", "", item) for item in kept[-4:]]
            if key in recent or seen.get(key, 0) >= 2:
                break
        if key:
            seen[key] = seen.get(key, 0) + 1
        kept.append(line)
    text = "\n".join(kept)
    pieces = re.findall(r"[^。！？!?\n]+[。！？!?]?", text)
    out: list[str] = []
    seen_sentences: set[str] = set()
    for piece in pieces:
        key = re.sub(r"\s+", "", piece)
        if len(key) >= 12 and key in seen_sentences:
            break
        if key:
            seen_sentences.add(key)
        out.append(piece)
    return "".join(out)


def clean_degenerate_output(text: str) -> str:
    raw = str(text or "").strip()
    if not raw:
        return raw
    parts = re.split(r"(```[\s\S]*?```)", raw)
    cleaned = []
    for part in parts:
        if part.startswith("```"):
            cleaned.append(part)
        else:
            cleaned.append(_dedupe_segment(part))
    result = "".join(cleaned).strip()
    return result or raw


def strip_tool_call_blocks(text: str) -> str:
    """Remove tool-call JSON (raw or fenced) from a final answer."""
    raw = str(text or "")
    def fence(match):
        inner = (match.group(1) or "").strip()
        try:
            data = json.loads(inner)
        except Exception:
            data = None
        if tool_call_from_any(data) or parse_fenced_tool_call(match.group(0)):
            return ""
        return match.group(0)
    raw = re.sub(r"```(?:json)?\s*([\s\S]*?)```", fence, raw, flags=re.I)
    decoder = json.JSONDecoder()
    out: list[str] = []
    index = 0
    while index < len(raw):
        if raw[index] in "{[":
            try:
                data, end = decoder.raw_decode(raw[index:])
                if tool_call_from_any(data):
                    index += end
                    continue
            except Exception:
                pass
        out.append(raw[index])
        index += 1
    result = "".join(out).strip()
    result = LOOSE_TOOL_RE.sub("", result).strip()
    return result


def clean_output(text: str) -> str:
    raw = re.sub(r"<think>[\s\S]*?</think>", "", str(text or ""), flags=re.I)
    raw = strip_cloud_tool_markup(raw)
    raw = strip_tool_call_blocks(raw)
    return humanize_json_reply(clean_degenerate_output(raw))


def summarize_tool_events(events: list[dict]) -> str:
    """Last-resort readable answer built from tool results when the small model fails to summarize."""
    chunks: list[str] = []
    for event in events or []:
        tool = event.get("tool")
        if event.get("error") or event.get("status") == "error":
            chunks.append("工具错误：" + str(event.get("error") or "执行失败"))
            continue
        if tool == "file-read" and event.get("content"):
            chunks.append(str(event["content"]))
        elif tool == "run-command" and event.get("output"):
            chunks.append("命令输出：\n" + str(event["output"]))
        elif tool == "file-write":
            target = event.get("relative_path") or event.get("path") or ""
            diff = event.get("diff") or {}
            stat = "二进制" if diff.get("binary") else f"+{diff.get('added', 0)} -{diff.get('removed', 0)}"
            chunks.append(f"已写入 {target}（{stat}）")
        elif tool == "list-dir" and isinstance(event.get("entries"), list):
            names = [str(item.get("name", "")) for item in event["entries"] if isinstance(item, dict)]
            chunks.append("目录内容：\n" + "\n".join(f"- {name}" for name in names[:50]))
        elif tool in GIT_TOOLS and event.get("commits"):
            lines = [f"- {c.get('hash', '')[:7]} {c.get('subject', '')}" for c in event["commits"] if isinstance(c, dict)]
            chunks.append("\n".join(lines))
        elif tool == "web-search" and isinstance(event.get("results"), list):
            lines = [f"- {item.get('title', '')} {item.get('url', '')}" for item in event["results"][:6] if isinstance(item, dict)]
            chunks.append("搜索结果：\n" + "\n".join(lines))
    return "\n\n".join(chunk for chunk in chunks if chunk).strip()


TOOL_LABELS = {
    "run-command": "运行命令", "git-commit": "Git Commit", "git-push": "Git Push",
    "git-fetch": "Git Fetch", "git-pull": "Git Pull", "file-write": "写入文件",
    "file-read": "读取文件",
}


def _approval_summary(tool: str, args: dict) -> str:
    label = TOOL_LABELS.get(tool, tool)
    if tool == "run-command":
        detail = args.get("description") or args.get("command") or ""
    elif tool == "git-commit":
        detail = args.get("message") or args.get("description") or ""
    else:
        detail = args.get("description") or ""
    return label + ("：" + str(detail) if detail else "")


def make_tool_event(tool: str, args: dict, result, status: str = "ok") -> dict:
    name = normalize_tool_name(tool)
    args = args if isinstance(args, dict) else {}
    event: dict = {"tool": name, "status": status, "description": str(args.get("description") or ""), "args": args}
    data = None
    if isinstance(result, dict):
        data = result
    elif isinstance(result, str):
        try:
            data = json.loads(result)
        except Exception:
            data = None
    if isinstance(data, dict):
        if data.get("error"):
            event["error"] = str(data["error"])
            event["status"] = "error"
        if data.get("ok") is False and not event.get("error"):
            event["error"] = str(data.get("message") or data.get("output") or "工具执行失败")
            event["status"] = "error"
        if data.get("output"):
            event["output"] = str(data["output"])[:8000]
        for key in ("path", "relative_path", "command", "shell", "description", "query", "url", "branch", "remote", "returncode", "duration_ms"):
            if data.get(key) not in (None, "") and key not in event:
                event[key] = data[key]
        if data.get("results") is not None:
            event["results"] = data["results"][:10] if isinstance(data["results"], list) else data["results"]
        if data.get("entries") is not None:
            event["entries"] = data["entries"][:60] if isinstance(data["entries"], list) else data["entries"]
        if name == "web-fetch" and data.get("text"):
            event["content"] = str(data["text"])[:4000]
        if name == "file-write":
            event["diff"] = {"added": int(data.get("added") or 0), "removed": int(data.get("removed") or 0), "binary": bool(data.get("binary")), "created": bool(data.get("created"))}
        if name == "file-read":
            event["lines"] = {"start": int(data.get("start_line") or 0), "end": int(data.get("end_line") or 0), "total": int(data.get("total_lines") or 0), "has_start": bool(data.get("has_start")), "has_end": bool(data.get("has_end")), "binary": bool(data.get("binary"))}
            if data.get("binary"):
                event["binary"] = True
            if data.get("truncated"):
                event["truncated"] = True
            event["content"] = str(data.get("content") or "")[:2000]
        if name in GIT_TOOLS:
            event["commits"] = data.get("commits") or []
            if data.get("branch"):
                event["branch"] = str(data["branch"])
            if data.get("remote"):
                event["remote"] = str(data["remote"])
    elif isinstance(result, str) and result.strip():
        event["output"] = result[:8000]
    if not event.get("path") and args.get("path"):
        event["path"] = str(args["path"])
    if not event.get("command") and args.get("command"):
        event["command"] = str(args["command"])
    if name == "web-search" and not event.get("query"):
        event["query"] = str(args.get("query") or "")
    if name == "web-fetch" and not event.get("url"):
        event["url"] = str(args.get("url") or "")
    if name == "list-dir" and not event.get("path"):
        event["path"] = str(args.get("path") or ".")
    return event


def _tool_prompt(ctx: dict, model_id: str = "xring-ai1.0:0.8b") -> str:
    mode = ctx["mode"]
    allowed = sorted(ALLOWED_BY_MODE.get(mode, []))
    confirm = "；运行命令和 git 操作需要用户确认" if mode in MODE_CONFIRM_COMMAND else ""
    prompt = TOOL_PROMPT
    if model_id and model_id not in prompt:
        prompt = prompt.replace("xring-ai1.0:0.8b", model_id)
    return prompt + "\n当前权限模式：" + mode + "。可用工具：" + "、".join(allowed) + confirm + "。工作区：" + "；".join(ctx["workspaces"]) + "。只读模式下不要尝试写文件或运行命令。"


def _request_approval(state: dict, description: str) -> dict:
    approval_id = uuid.uuid4().hex
    PENDING[approval_id] = state
    if len(PENDING) > 20:
        for stale in list(PENDING.keys())[:-20]:
            PENDING.pop(stale, None)
    return {"approval_required": True, "approval_id": approval_id, "description": description}


def _ollama_chat_fn(base_url: str, model: str, think: bool = False):
    def chat(working: list[dict], max_tokens: int, temperature: float, on_delta=None) -> tuple[str, dict]:
        root = base_url.rstrip("/")
        if root.endswith("/v1"):
            root = root[:-3]
        payload = {
            "model": model,
            "messages": working,
            "stream": bool(on_delta),
            "think": bool(think),
            "options": {"num_predict": max_tokens, "temperature": temperature},
        }
        if on_delta is None:
            status, body = simple_web_fetch(root + "/api/chat", {"Content-Type": "application/json"}, json.dumps(payload).encode("utf-8"), "POST")
            if status >= 400:
                raise RuntimeError(body[:500])
            data = json.loads(body)
            message = data.get("message") or {}
            usage = {
                "prompt_tokens": int(data.get("prompt_eval_count") or 0),
                "completion_tokens": int(data.get("eval_count") or 0),
            }
            return message.get("content") or "", usage

        request = urllib.request.Request(
            root + "/api/chat",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            response = urllib.request.urlopen(request, timeout=600)
        except urllib.error.HTTPError as error:
            raise RuntimeError(error.read().decode("utf-8", "replace")[:500]) from error
        content_parts: list[str] = []
        thinking_parts: list[str] = []
        prompt_tokens = 0
        completion_tokens = 0
        with response:
            for raw_line in response:
                line = raw_line.decode("utf-8", "replace").strip()
                if not line:
                    continue
                try:
                    data = json.loads(line)
                except Exception:
                    continue
                message = data.get("message") or {}
                thinking = message.get("thinking")
                if thinking:
                    thinking_parts.append(str(thinking))
                    on_delta("thinking", str(thinking))
                content = message.get("content")
                if content:
                    content_parts.append(str(content))
                    on_delta("content", str(content))
                if data.get("done"):
                    prompt_tokens = int(data.get("prompt_eval_count") or prompt_tokens)
                    completion_tokens = int(data.get("eval_count") or completion_tokens)
                    break
        full = "".join(content_parts)
        if not completion_tokens:
            completion_tokens = len(full)
        return full, {"prompt_tokens": prompt_tokens, "completion_tokens": completion_tokens}
    return chat


def _local_step(working: list[dict], ctx: dict, max_tokens: int, temperature: float, start_round: int = 0, usage: dict | None = None, events: list[dict] | None = None, chat_fn=None, chat_meta: dict | None = None, on_delta=None, on_tool=None) -> dict:
    all_usage = usage or {"prompt_tokens": 0, "completion_tokens": 0}
    events = list(events or [])
    if chat_fn is None:
        def chat_fn(w, mt, tp, delta=None):
            if delta is None:
                return ENGINE.chat(w, max_tokens=mt, temperature=tp)
            return ENGINE.chat_stream(w, max_tokens=mt, temperature=tp, on_delta=delta)
    chat_meta = chat_meta or {"kind": "local"}
    last_signature = None
    for round_index in range(start_round, 5):
        turn = {"buffer": "", "emitted": False}

        def delta_cb(kind: str, chunk: str) -> None:
            if not on_delta or not chunk:
                return
            if kind == "thinking":
                on_delta("thinking", chunk)
                return
            if kind != "content":
                return
            turn["buffer"] += chunk
            if turn["emitted"]:
                on_delta("content", chunk)
                return
            stripped = turn["buffer"].lstrip()
            if not stripped or stripped.startswith("{"):
                return
            on_delta("content", turn["buffer"])
            turn["emitted"] = True

        try:
            text, step_usage = chat_fn(working, max_tokens, temperature, delta_cb if on_delta else None)
        except TypeError:
            text, step_usage = chat_fn(working, max_tokens, temperature)
        all_usage["prompt_tokens"] += step_usage["prompt_tokens"]
        all_usage["completion_tokens"] += step_usage["completion_tokens"]
        call = extract_tool_call(text) if round_index < 4 else None
        if not call:
            content = clean_output(text)
            if not content and events:
                content = summarize_tool_events(events)
            return {"content": content, "tool_calls": [], "usage": all_usage, "tool_log": working if round_index else [], "tool_events": events}
        name, args = call
        name = normalize_tool_name(name)
        signature = json.dumps([name, args], ensure_ascii=False, sort_keys=True, default=str)
        if signature == last_signature:
            fallback = summarize_tool_events(events)
            return {"content": fallback or clean_output(text) or "工具已执行，请查看上方结果。", "tool_calls": [], "usage": all_usage, "tool_log": working, "tool_events": events}
        last_signature = signature
        if on_delta and turn["emitted"]:
            on_delta("reset", "")
        if name in APPROVAL_TOOLS and ctx["mode"] in MODE_CONFIRM_COMMAND and not ctx.get("approved"):
            pending_event = make_tool_event(name, args, None, "pending")
            if on_tool:
                on_tool(pending_event)
            state = {"kind": "local", "working": working + [{"role": "assistant", "content": text}], "pending": {"name": name, "args": args, "text": text}, "round": round_index + 1, "usage": all_usage, "max_tokens": max_tokens, "temperature": temperature, "ctx": ctx, "events": events, "chat": chat_meta}
            approval = _request_approval(state, _approval_summary(name, args))
            return {"content": "", "tool_calls": [], "usage": all_usage, "approval_required": approval, "tool_log": working, "tool_events": events + [pending_event]}
        result = execute(name, args, ctx)
        event = make_tool_event(name, args, result)
        events.append(event)
        if on_tool:
            on_tool(event)
        working.append({"role": "assistant", "content": text})
        working.append({"role": "user", "content": f"[工具 {name} 返回]\n{result}\n请基于以上结果回答用户。"})
    fallback = summarize_tool_events(events)
    return {"content": fallback or "", "tool_calls": [], "usage": all_usage, "tool_events": events}


def _with_system_prompt(messages: list[dict], system_prompt: str) -> list[dict]:
    """Build one leading system message and merge any caller-supplied system text into it."""
    merged = system_prompt
    rest = []
    for message in messages or []:
        item = dict(message)
        if item.get("role") == "system":
            content = item.get("content")
            if isinstance(content, str) and content.strip():
                merged = merged + "\n\n" + content
            continue
        rest.append(item)
    return [{"role": "system", "content": merged}] + rest


def local_chat(messages: list[dict], ctx: dict, max_tokens: int, temperature: float, use_tools: bool = True, on_delta=None, on_tool=None, think_prefix: str = "") -> dict:
    prompt = _tool_prompt(ctx) if use_tools else IDENTITY_PROMPT
    if think_prefix:
        prompt = prompt + "\n\n你刚才的思考（仅供参考，不要输出这段思考）:\n" + think_prefix
    if on_delta is None:
        return _local_step(_with_system_prompt(messages, prompt), ctx, max_tokens, temperature)
    def chat_fn(w, mt, tp, delta=None):
        return ENGINE.chat_stream(w, max_tokens=mt, temperature=tp, on_delta=delta)
    return _local_step(_with_system_prompt(messages, prompt), ctx, max_tokens, temperature, chat_fn=chat_fn, on_delta=on_delta, on_tool=on_tool)


def local_think(messages: list[dict], ctx: dict, on_delta=None, max_tokens: int = 64, temperature: float = 0.7) -> tuple[str, dict]:
    """Generate a short visible thinking pass for the local model before answering."""
    prompt = "你是 xring-ai1.0:0.8b（XAI）。本地服务可以访问用户工作区；可用工具包括 list-dir、file-read、file-write、run-command 等。请用简洁的中文先分析用户的问题、需要使用的工具和回答思路，控制在 60 字以内；只输出思考过程，不要给出最终答案。"
    return ENGINE.chat_stream(_with_system_prompt(messages, prompt), max_tokens=max_tokens, temperature=temperature, on_delta=on_delta, enable_thinking=True, delta_kind="thinking")


def ollama_chat(base_url: str, model: str, messages: list[dict], ctx: dict, max_tokens: int, temperature: float, think: bool = False, on_delta=None, on_tool=None) -> dict:
    working = _with_system_prompt(messages, _tool_prompt(ctx))
    meta = {"kind": "ollama", "base_url": base_url, "model": model, "think": bool(think)}
    return _local_step(working, ctx, max_tokens, temperature, chat_fn=_ollama_chat_fn(base_url, model, think=think), chat_meta=meta, on_delta=on_delta, on_tool=on_tool)


def _external_step(working: list[dict], ctx: dict, base_url: str, api_key: str, model: str, max_tokens: int, temperature: float, start_round: int = 0, usage: dict | None = None, use_tools: bool = True, events: list[dict] | None = None) -> dict:
    all_usage = usage or {"prompt_tokens": 0, "completion_tokens": 0}
    events = list(events or [])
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
            content = clean_output(message.get("content") or "")
            if not content and events:
                content = summarize_tool_events(events)
            return {"content": content, "tool_calls": calls, "usage": all_usage, "tool_events": events}
        parsed_calls = []
        for call in calls:
            fn = call.get("function") or {}
            try:
                args = json.loads(fn.get("arguments") or "{}")
            except Exception:
                args = {}
            parsed_calls.append((call, normalize_tool_name(fn.get("name", "")), args))
        needs_approval = any(name in APPROVAL_TOOLS for _call, name, _args in parsed_calls)
        if needs_approval and ctx["mode"] in MODE_CONFIRM_COMMAND and not ctx.get("approved"):
            pending_events = [make_tool_event(name, args, None, "pending") for _call, name, args in parsed_calls]
            descriptions = [_approval_summary(name, args) for _call, name, args in parsed_calls if name in APPROVAL_TOOLS]
            state = {"kind": "external", "working": working + [message], "calls": calls, "round": round_index + 1, "usage": all_usage, "max_tokens": max_tokens, "temperature": temperature, "ctx": ctx, "base_url": base_url, "api_key": api_key, "model": model, "use_tools": use_tools, "events": events}
            approval = _request_approval(state, "；".join(descriptions))
            approval["approval_required"] = True
            return {"content": message.get("content") or "", "tool_calls": calls, "usage": all_usage, "approval_required": approval, "tool_events": events + pending_events}
        working.append(message)
        for call, name, args in parsed_calls:
            result = execute(name, args, ctx)
            events.append(make_tool_event(name, args, result))
            working.append({"role": "tool", "tool_call_id": call.get("id", ""), "content": result})
    return {"content": summarize_tool_events(events) or "", "tool_calls": [], "usage": all_usage, "tool_events": events}


def openai_external(base_url: str, api_key: str, model: str, messages: list[dict], ctx: dict, max_tokens: int, temperature: float, use_tools: bool = True) -> dict:
    return _external_step([dict(m) for m in messages], ctx, base_url, api_key, model, max_tokens, temperature, use_tools=use_tools)


def resume_pending(approval_id: str, allow: bool) -> dict:
    state = PENDING.pop(str(approval_id or ""), None)
    if not state:
        raise RuntimeError("审批请求已过期或不存在")
    kind = state["kind"]
    ctx = state["ctx"]
    events = list(state.get("events") or [])
    denied_result = json.dumps({"denied": True, "message": "用户拒绝运行该命令"}, ensure_ascii=False)
    if kind == "local":
        pending = state["pending"]
        name = normalize_tool_name(pending["name"])
        if allow:
            result = execute(name, pending["args"], {**ctx, "approved": True})
            event = make_tool_event(name, pending["args"], result)
        else:
            result = denied_result
            event = make_tool_event(name, pending["args"], None, "denied")
            event["error"] = "用户拒绝执行"
        events.append(event)
        working = state["working"] + [{"role": "user", "content": f"[工具 {name} 返回]\n{result}\n请基于以上结果回答用户。"}]
        chat_meta = state.get("chat") or {"kind": "local"}
        chat_fn = _ollama_chat_fn(chat_meta["base_url"], chat_meta["model"]) if chat_meta.get("kind") == "ollama" else None
        return _local_step(working, ctx, state["max_tokens"], state["temperature"], state["round"], state["usage"], events, chat_fn=chat_fn, chat_meta=chat_meta)
    if kind == "cloud":
        working = list(state["working"])
        for call in state.get("calls") or []:
            name = normalize_tool_name(call.get("name", ""))
            args = call.get("args") if isinstance(call.get("args"), dict) else {}
            if allow:
                result = execute(name, args, {**ctx, "approved": True})
                event = make_tool_event(name, args, result)
            else:
                result = denied_result
                event = make_tool_event(name, args, None, "denied")
                event["error"] = "用户拒绝执行"
            events.append(event)
            working.append({"role": "tool", "tool_call_id": call.get("id", ""), "content": result})
        return _cloud_step(working, ctx, state.get("token") or "", state["max_tokens"], state["temperature"], state.get("round", 0), state["usage"], events, billing=state.get("billing"))
    working = state["working"]
    for call in state["calls"]:
        fn = call.get("function") or {}
        try:
            args = json.loads(fn.get("arguments") or "{}")
        except Exception:
            args = {}
        name = normalize_tool_name(fn.get("name", ""))
        if allow:
            result = execute(name, args, {**ctx, "approved": True})
            event = make_tool_event(name, args, result)
        else:
            result = denied_result
            event = make_tool_event(name, args, None, "denied")
            event["error"] = "用户拒绝执行"
        events.append(event)
        working.append({"role": "tool", "tool_call_id": call.get("id", ""), "content": result})
    return _external_step(working, ctx, state["base_url"], state["api_key"], state["model"], state["max_tokens"], state["temperature"], state["round"], state["usage"], state.get("use_tools", True), events)


CLOUD_MAX_TOOL_ROUNDS = 4


def _merge_cloud_billing(acc: dict | None, item) -> dict | None:
    if not isinstance(item, dict) or not item:
        return acc
    if acc is None:
        merged = dict(item)
        merged["rounds"] = 1
        return merged
    merged = dict(acc)
    merged["rounds"] = int(acc.get("rounds") or 1) + 1
    for key in ("input_cost", "output_cost", "total"):
        merged[key] = round(float(acc.get(key) or 0) + float(item.get(key) or 0), 6)
    merged["charge_cents"] = int(acc.get("charge_cents") or 0) + int(item.get("charge_cents") or 0)
    merged["charge"] = f"{merged['charge_cents'] / 100:.2f}"
    merged["free"] = bool(acc.get("free")) and bool(item.get("free"))
    merged["billed"] = bool(acc.get("billed")) or bool(item.get("billed"))
    merged["skipped"] = bool(acc.get("skipped")) and bool(item.get("skipped"))
    if item.get("error") and not merged.get("error"):
        merged["error"] = item["error"]
    if item.get("description"):
        merged["description"] = item["description"]
    return merged


def _cloud_tool_invalid_reason(name: str, args: dict) -> str:
    missing = [key for key in sorted(TOOL_REQUIRED.get(name, set())) if key not in args]
    if missing:
        return "缺少必填参数：" + "、".join(missing)
    return ""


def _cloud_normalize_calls(message: dict, round_index: int) -> list[dict]:
    """Collect tool calls from native tool_calls, XML markers, or JSON fallback."""
    calls: list[dict] = []
    raw_calls = message.get("tool_calls")
    if isinstance(raw_calls, list):
        for index, call in enumerate(raw_calls):
            if not isinstance(call, dict):
                continue
            function = call.get("function") or {}
            name = normalize_tool_name(str(function.get("name") or ""))
            if not name:
                continue
            raw_args = function.get("arguments")
            args: object = raw_args
            invalid = ""
            if isinstance(raw_args, str):
                if raw_args.strip():
                    try:
                        args = json.loads(raw_args)
                    except Exception:
                        args = {}
                        invalid = "参数 JSON 不完整（可能是输出被截断）"
                else:
                    args = {}
            elif isinstance(raw_args, dict):
                args = raw_args
            elif raw_args is None:
                args = {}
            else:
                args = {}
                invalid = "参数格式不可用"
            if not isinstance(args, dict):
                args = {}
                invalid = invalid or "参数不是 JSON 对象"
            if not invalid:
                invalid = _cloud_tool_invalid_reason(name, args)
            entry = {"id": str(call.get("id") or f"cloud_{round_index}_{index}"), "name": name, "args": args}
            if invalid:
                entry["invalid"] = invalid
            calls.append(entry)
    if calls:
        return calls

    content = message.get("content") or ""
    for name, args in parse_cloud_xml_tool_calls(content):
        normalized = normalize_tool_name(name)
        call_args = args if isinstance(args, dict) else {}
        entry = {"id": f"cloud_{round_index}_{len(calls)}", "name": normalized, "args": call_args}
        invalid = _cloud_tool_invalid_reason(normalized, call_args)
        if invalid:
            entry["invalid"] = invalid
        calls.append(entry)
    if calls:
        return calls

    extracted = extract_tool_call(content)
    if extracted:
        name, args = extracted
        normalized = normalize_tool_name(name)
        call_args = args if isinstance(args, dict) else {}
        entry = {"id": f"cloud_{round_index}_0", "name": normalized, "args": call_args}
        invalid = _cloud_tool_invalid_reason(normalized, call_args)
        if invalid:
            entry["invalid"] = invalid
        calls.append(entry)
    return calls


def _cloud_failure_note(events: list[dict]) -> str:
    errors: list[str] = []
    for event in events or []:
        if event.get("status") == "error" or event.get("error"):
            text = str(event.get("error") or "工具执行失败")
            if text not in errors:
                errors.append(text)
    if not errors:
        return ""
    return "⚠️ 工具执行失败：" + "；".join(error[:180] for error in errors[-2:])


def _cloud_assistant_message(content: str, calls: list[dict]) -> dict:
    return {
        "role": "assistant",
        "content": content,
        "tool_calls": [
            {
                "id": call["id"],
                "type": "function",
                "function": {"name": call["name"], "arguments": json.dumps(call.get("args") or {}, ensure_ascii=False)},
            }
            for call in calls
        ],
    }


def _cloud_step(working: list[dict], ctx: dict, token: str, max_tokens: int, temperature: float, start_round: int = 0, usage: dict | None = None, events: list[dict] | None = None, on_tool=None, billing: dict | None = None) -> dict:
    """Run the cloud model with local tools.

    The XAI Worker returns tool_calls (X-XAI-Client-Tools) and this server
    executes them with the same permission modes, approvals and workspace
    restrictions as local/Ollama modes, then sends the results back.
    """
    all_usage = usage or {"prompt_tokens": 0, "completion_tokens": 0}
    events = list(events or [])
    billing_acc = billing
    last_signature = None

    for round_index in range(start_round, CLOUD_MAX_TOOL_ROUNDS + 1):
        cloud = call_cloud(working, token, CLOUD_MODEL_ID, max_tokens, temperature, LOCAL_TOOL_SPECS)
        choice = (cloud.get("choices") or [{}])[0]
        message = choice.get("message") or {}
        step_usage = cloud.get("usage") or {}
        all_usage["prompt_tokens"] += int(step_usage.get("prompt_tokens") or 0)
        all_usage["completion_tokens"] += int(step_usage.get("completion_tokens") or 0)
        billing_acc = _merge_cloud_billing(billing_acc, cloud.get("xai_billing"))

        raw_content = message.get("content") or ""
        content = clean_output(raw_content)
        calls = _cloud_normalize_calls(message, round_index)
        if not calls or round_index >= CLOUD_MAX_TOOL_ROUNDS:
            if not content and events:
                content = summarize_tool_events(events)
            note = _cloud_failure_note(events)
            if note and note not in content:
                content = (content + "\n\n" if content else "") + note
            return {"content": content, "tool_calls": [], "usage": all_usage, "tool_events": events, "billing": billing_acc, "model": CLOUD_MODEL_ID}

        signature = json.dumps([[call["name"], call["args"]] for call in calls], ensure_ascii=False, sort_keys=True, default=str)
        if signature == last_signature:
            fallback = summarize_tool_events(events)
            return {"content": fallback or content or "工具已执行，请查看上方结果。", "tool_calls": [], "usage": all_usage, "tool_events": events, "billing": billing_acc, "model": CLOUD_MODEL_ID}
        last_signature = signature

        assistant_message = _cloud_assistant_message(content, calls)
        if any(call.get("invalid") for call in calls):
            working = working + [assistant_message]
            for call in calls:
                reason = call.get("invalid") or "同一轮里有工具调用参数不可用，本轮未执行任何工具"
                if call.get("invalid"):
                    message = reason + "。请修正后重试；写大文件请分多次用 file-write 的 append 模式写入。"
                else:
                    message = "同一轮里有工具调用参数不可用，本轮未执行任何工具，请修正后重试。"
                result = json.dumps({"error": message, "ok": False}, ensure_ascii=False)
                event = make_tool_event(call["name"], call["args"], result)
                events.append(event)
                if on_tool:
                    on_tool(event)
                working.append({"role": "tool", "tool_call_id": call["id"], "content": result})
            continue

        needs_approval = any(call["name"] in APPROVAL_TOOLS for call in calls)
        if needs_approval and ctx["mode"] in MODE_CONFIRM_COMMAND and not ctx.get("approved"):
            pending = [make_tool_event(call["name"], call["args"], None, "pending") for call in calls]
            if on_tool:
                for event in pending:
                    on_tool(event)
            descriptions = [_approval_summary(call["name"], call["args"]) for call in calls if call["name"] in APPROVAL_TOOLS]
            state = {
                "kind": "cloud",
                "working": working + [assistant_message],
                "calls": calls,
                "round": round_index + 1,
                "usage": all_usage,
                "max_tokens": max_tokens,
                "temperature": temperature,
                "ctx": ctx,
                "token": token,
                "events": events,
                "billing": billing_acc,
            }
            approval = _request_approval(state, "；".join(descriptions))
            return {"content": "", "tool_calls": [], "usage": all_usage, "approval_required": approval, "tool_events": events + pending, "billing": billing_acc, "model": CLOUD_MODEL_ID}

        working = working + [assistant_message]
        for call in calls:
            result = execute(call["name"], call["args"], ctx)
            event = make_tool_event(call["name"], call["args"], result)
            events.append(event)
            if on_tool:
                on_tool(event)
            working.append({"role": "tool", "tool_call_id": call["id"], "content": result})

    fallback = summarize_tool_events(events)
    return {"content": fallback, "tool_calls": [], "usage": all_usage, "tool_events": events, "billing": billing_acc, "model": CLOUD_MODEL_ID}


def _pseudo_stream(emit, text: str, chunk_size: int = 8, delay: float = 0.012) -> None:
    """Progressively reveal already-computed text for providers without token streaming."""
    value = str(text or "")
    for index in range(0, len(value), chunk_size):
        emit({"type": "content", "delta": value[index:index + chunk_size]})
        time.sleep(delay)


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
        if body.get("stream"):
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "close")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            chunk_id = "chatcmpl-" + uuid.uuid4().hex
            created = int(time.time())
            usage_chunk = {"prompt_tokens": prompt_tokens, "completion_tokens": completion_tokens, "total_tokens": prompt_tokens + completion_tokens}
            first = {
                "id": chunk_id, "object": "chat.completion.chunk", "created": created, "model": model,
                "choices": [{"index": 0, "delta": {"role": "assistant", "content": content}, "finish_reason": None}],
            }
            last = {
                "id": chunk_id, "object": "chat.completion.chunk", "created": created, "model": model,
                "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}], "usage": usage_chunk,
            }
            self.wfile.write(("data: " + json.dumps(first, ensure_ascii=False) + "\n\n").encode("utf-8"))
            self.wfile.write(("data: " + json.dumps(last, ensure_ascii=False) + "\n\n").encode("utf-8"))
            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()
            self.close_connection = True
            return
        self._json(200, {
            "id": "chatcmpl-" + uuid.uuid4().hex, "object": "chat.completion", "created": int(time.time()), "model": model,
            "choices": [{"index": 0, "message": {"role": "assistant", "content": content}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": prompt_tokens, "completion_tokens": completion_tokens, "total_tokens": prompt_tokens + completion_tokens},
        })

    def _ui_provider_result(self, provider: str, body: dict, messages: list[dict], ctx: dict, max_tokens: int, temperature: float, on_delta=None, on_tool=None) -> dict:
        token = str(body.get("token") or "")
        if provider == "local":
            return local_chat(messages, ctx, max_tokens, temperature, on_delta=on_delta, on_tool=on_tool)
        if provider == "ollama":
            base_url = str(body.get("ollamaUrl") or "http://127.0.0.1:11434/v1").rstrip("/")
            model = str(body.get("ollamaModel") or "xring-ai1.0:0.8b")
            return ollama_chat(base_url, model, messages, ctx, max_tokens, temperature, think=bool(body.get("think")), on_delta=on_delta, on_tool=on_tool)
        if provider == "cloud":
            system_messages = _with_system_prompt(messages, _tool_prompt(ctx, CLOUD_MODEL_ID))
            return _cloud_step(system_messages, ctx, token, max_tokens, temperature, on_tool=on_tool)
        return openai_external(str(body.get("baseUrl") or ""), str(body.get("apiKey") or ""), str(body.get("model") or "gpt-4o-mini"), messages, ctx, max_tokens, temperature)

    def _ui_chat(self, body: dict):
        if body.get("stream"):
            self._ui_chat_stream(body)
            return
        provider = str(body.get("provider") or "local")
        messages = body.get("messages") or []
        max_tokens = int(body.get("max_tokens") or 512)
        temperature = float(body.get("temperature", 0.7))
        ctx = workspace_context(body)
        try:
            result = self._ui_provider_result(provider, body, messages, ctx, max_tokens, temperature)
        except Exception as error:
            self._json(502, {"error": {"message": str(error)}})
            return
        if isinstance(result, dict) and isinstance(result.get("content"), str):
            result["content"] = clean_output(result["content"])
        self._json(200, {"ok": True, "provider": provider, "mode": ctx["mode"], "workspaces": ctx["workspaces"], "result": result})

    def _ui_chat_stream(self, body: dict):
        provider = str(body.get("provider") or "local")
        messages = body.get("messages") or []
        max_tokens = int(body.get("max_tokens") or 512)
        temperature = float(body.get("temperature", 0.7))
        ctx = workspace_context(body)
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "close")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        closed = False

        def emit(event: dict) -> None:
            nonlocal closed
            if closed:
                return
            try:
                self.wfile.write(("data: " + json.dumps(event, ensure_ascii=False) + "\n\n").encode("utf-8"))
                self.wfile.flush()
            except Exception:
                closed = True

        thinking_parts: list[str] = []

        def on_delta(kind: str, delta: str) -> None:
            if not delta:
                return
            if kind == "thinking":
                thinking_parts.append(str(delta))
                emit({"type": "thinking", "delta": str(delta)})
            elif kind == "content":
                emit({"type": "content", "delta": str(delta)})
            elif kind == "reset":
                emit({"type": "reset"})

        def on_tool(event: dict) -> None:
            emit({"type": "tool", "event": event})

        try:
            emit({"type": "start", "provider": provider, "mode": ctx["mode"], "workspaces": ctx["workspaces"]})
            think_prefix = ""
            think_usage = None
            if provider == "local" and body.get("think"):
                try:
                    think_prefix, think_usage = local_think(messages, ctx, on_delta=on_delta, max_tokens=64, temperature=temperature)
                    if think_prefix and not think_prefix.rstrip().endswith(("。", "！", "？", ".", "!", "?")):
                        on_delta("thinking", "…")
                except Exception as think_error:
                    emit({"type": "thinking", "delta": "（思考阶段未完成：" + str(think_error)[:80] + "）"})
            if provider == "local":
                result = local_chat(messages, ctx, max_tokens, temperature, on_delta=on_delta, on_tool=on_tool, think_prefix="")
                if think_usage and isinstance(result.get("usage"), dict):
                    result["usage"]["prompt_tokens"] = int(result["usage"].get("prompt_tokens") or 0) + int(think_usage.get("prompt_tokens") or 0)
                    result["usage"]["completion_tokens"] = int(result["usage"].get("completion_tokens") or 0) + int(think_usage.get("completion_tokens") or 0)
            else:
                result = self._ui_provider_result(provider, body, messages, ctx, max_tokens, temperature, on_delta=on_delta, on_tool=on_tool)
            if isinstance(result, dict) and isinstance(result.get("content"), str):
                result["content"] = clean_output(result["content"])
            if provider in ("cloud", "external"):
                tried = str(result.get("thinking") or "")
                if tried and not thinking_parts:
                    thinking_parts.append(tried)
                    for index in range(0, len(tried), 8):
                        emit({"type": "thinking", "delta": tried[index:index + 8]})
                        time.sleep(0.01)
                if result.get("content"):
                    _pseudo_stream(emit, str(result["content"]))
            if provider == "external":
                # Cloud emits tool events live through on_tool; external tools
                # are still executed in a single batch before streaming.
                for event in result.get("tool_events") or []:
                    emit({"type": "tool", "event": event})
            if result.get("approval_required"):
                emit({"type": "approval", "approval": result["approval_required"]})
            if thinking_parts:
                result["thinking"] = "".join(thinking_parts)
            emit({"type": "replace", "content": result.get("content", "")})
            emit({"type": "done", "result": result})
        except Exception as error:
            emit({"type": "error", "message": str(error)})
        emit({"type": "end"})
        try:
            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()
        except Exception:
            pass
        self.close_connection = True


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
