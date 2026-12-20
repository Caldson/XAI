"""XAI tools: web-search, web-fetch and workspace/file/shell tools.

Access modes:
  read-only              只读；可用搜索/获取网页/读文件，不可写、不可运行命令
  sandbox-workspace-access  安全读写；仅工作区读写，运行命令需确认
  workspace-access       读写（默认）；仅工作区读写，可运行命令
  sandbox-full-access    安全完全；任意路径读写，运行命令需确认
  full-access            完全；任意路径读写，可运行命令
"""
from __future__ import annotations

import html
import json
import os
import re
import subprocess
import urllib.parse
import urllib.request
from pathlib import Path

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
DEFAULT_WORKSPACE = Path(__file__).resolve().parent.parent / "workspace"
MODE_CONFIRM_COMMAND = {"sandbox-workspace-access", "sandbox-full-access"}
MODE_WORKSPACE_ONLY = {"read-only", "sandbox-workspace-access", "workspace-access"}
VALID_MODES = ["read-only", "sandbox-workspace-access", "workspace-access", "sandbox-full-access", "full-access"]


def _get(url: str, timeout: int = 20) -> str:
    request = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        raw = response.read(2_000_000)
        charset = response.headers.get_content_charset() or "utf-8"
        return raw.decode(charset, "replace")


def _strip_tags(value: str) -> str:
    value = re.sub(r"<script[\s\S]*?</script>|<style[\s\S]*?</style>", " ", value, flags=re.I)
    return html.unescape(re.sub(r"<[^>]+>", " ", value)).strip()


def web_search(query: str, count: int = 6) -> str:
    query = str(query or "").strip()
    if not query:
        return json.dumps({"error": "empty query"}, ensure_ascii=False)
    results = []
    try:
        url = "https://www.bing.com/search?q=" + urllib.parse.quote(query) + "&setlang=zh-Hans&count=" + str(max(1, min(10, count)))
        page = _get(url)
        for block in re.findall(r'<li class="b_algo"[\s\S]*?</li>', page)[:count]:
            title_match = re.search(r'<h2[^>]*>[\s\S]*?<a[^>]*href="([^"]+)"[^>]*>([\s\S]*?)</a>', block)
            snippet_match = re.search(r'<p[^>]*>([\s\S]*?)</p>', block)
            if title_match:
                results.append({"title": _strip_tags(title_match.group(2)), "url": html.unescape(title_match.group(1)), "snippet": _strip_tags(snippet_match.group(1)) if snippet_match else ""})
    except Exception:
        pass
    if not results:
        try:
            url = "https://www.baidu.com/s?wd=" + urllib.parse.quote(query)
            page = _get(url)
            for block in re.findall(r'<div[^>]*class="result[^"]*"[\s\S]*?</div>\s*</div>', page)[:count]:
                title_match = re.search(r'<h3[^>]*>[\s\S]*?<a[^>]*href="([^"]+)"[^>]*>([\s\S]*?)</a>', block)
                if title_match:
                    results.append({"title": _strip_tags(title_match.group(2)), "url": html.unescape(title_match.group(1)), "snippet": _strip_tags(block)[:300]})
        except Exception:
            pass
    return json.dumps({"query": query, "provider": "bing" if results else "none", "results": results}, ensure_ascii=False)


def web_fetch(url: str, max_chars: int = 8000) -> str:
    url = str(url or "").strip()
    if not re.match(r"^https?://", url, re.I):
        return json.dumps({"error": "url must start with http:// or https://"}, ensure_ascii=False)
    try:
        raw = _get(url)
        text = _strip_tags(raw)
        text = re.sub(r"\s+", " ", text)
        return json.dumps({"url": url, "text": text[:max(1, min(30000, int(max_chars or 8000)))]}, ensure_ascii=False)
    except Exception as error:
        return json.dumps({"url": url, "error": str(error)}, ensure_ascii=False)


# ───────────────────────── 工作区 / 权限 ─────────────────────────

def _ctx(arguments: dict | None, context: dict | None) -> dict:
    context = context or {}
    mode = str(context.get("mode") or "workspace-access")
    if mode not in VALID_MODES:
        mode = "workspace-access"
    workspaces = context.get("workspaces") or [str(DEFAULT_WORKSPACE)]
    roots: list[Path] = []
    for item in workspaces:
        try:
            roots.append(Path(item).expanduser().resolve())
        except Exception:
            pass
    if not roots:
        roots = [DEFAULT_WORKSPACE.resolve()]
    approved = bool(context.get("approved")) or bool((arguments or {}).get("approved"))
    return {"mode": mode, "roots": roots, "approved": approved, "cwd": roots[0]}


def _resolve(path: str, ctx: dict) -> Path:
    raw = str(path or "").strip()
    if not raw:
        return ctx["cwd"]
    target = Path(raw).expanduser()
    if not target.is_absolute():
        target = ctx["cwd"] / target
    return target.resolve()


def _inside_workspace(target: Path, ctx: dict) -> bool:
    for root in ctx["roots"]:
        if target == root or root in target.parents:
            return True
    return False


def _check_path(path: str, ctx: dict, write: bool) -> tuple[Path | None, str | None]:
    target = _resolve(path, ctx)
    if write and ctx["mode"] == "read-only":
        return None, "当前为只读模式，不能写入文件"
    if ctx["mode"] in MODE_WORKSPACE_ONLY and not _inside_workspace(target, ctx):
        return None, f"路径不在工作区中：{target}"
    return target, None


def file_read(path: str, max_chars: int = 20000, context: dict | None = None) -> str:
    ctx = _ctx({}, context)
    target, error = _check_path(path, ctx, write=False)
    if error:
        return json.dumps({"error": error}, ensure_ascii=False)
    try:
        if not target.exists():
            return json.dumps({"error": f"文件不存在：{target}"}, ensure_ascii=False)
        if target.is_dir():
            return json.dumps({"error": f"这是目录，请用 list-dir：{target}"}, ensure_ascii=False)
        text = target.read_text("utf-8", "replace")
        return json.dumps({"ok": True, "path": str(target), "content": text[:max(1, min(60000, int(max_chars or 20000)))], "truncated": len(text) > int(max_chars or 20000)}, ensure_ascii=False)
    except Exception as error:
        return json.dumps({"error": str(error), "path": str(target)}, ensure_ascii=False)


def list_dir(path: str = "", context: dict | None = None) -> str:
    ctx = _ctx({}, context)
    target, error = _check_path(path, ctx, write=False)
    if error:
        return json.dumps({"error": error}, ensure_ascii=False)
    try:
        entries = []
        for item in sorted(target.iterdir(), key=lambda p: (p.is_file(), p.name.lower()))[:300]:
            entries.append({"name": item.name, "type": "dir" if item.is_dir() else "file", "size": item.stat().st_size if item.is_file() else 0})
        return json.dumps({"ok": True, "path": str(target), "entries": entries}, ensure_ascii=False)
    except Exception as error:
        return json.dumps({"error": str(error), "path": str(target)}, ensure_ascii=False)


def file_write(path: str, content: str, mode: str = "write", context: dict | None = None) -> str:
    ctx = _ctx({}, context)
    target, error = _check_path(path, ctx, write=True)
    if error:
        return json.dumps({"error": error}, ensure_ascii=False)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        if mode == "append":
            with target.open("a", encoding="utf-8") as handle:
                handle.write(str(content or ""))
        else:
            target.write_text(str(content or ""), encoding="utf-8")
        return json.dumps({"ok": True, "path": str(target), "bytes": target.stat().st_size}, ensure_ascii=False)
    except Exception as error:
        return json.dumps({"error": str(error), "path": str(target)}, ensure_ascii=False)


def run_command(command: str, context: dict | None = None, timeout: int = 60) -> str:
    ctx = _ctx({}, context)
    command = str(command or "").strip()
    if not command:
        return json.dumps({"error": "empty command"}, ensure_ascii=False)
    if ctx["mode"] == "read-only":
        return json.dumps({"error": "当前为只读模式，不能运行命令"}, ensure_ascii=False)
    if ctx["mode"] in MODE_CONFIRM_COMMAND and not ctx["approved"]:
        return json.dumps({"approval_required": True, "tool": "run-command", "args": {"command": command}, "reason": "当前安全模式下运行命令需要你确认"}, ensure_ascii=False)
    try:
        completed = subprocess.run(command, shell=True, cwd=str(ctx["cwd"]), capture_output=True, text=True, timeout=timeout, encoding="utf-8", errors="replace")
        output = (completed.stdout or "") + (("\n[stderr]\n" + completed.stderr) if completed.stderr else "")
        return json.dumps({"ok": completed.returncode == 0, "returncode": completed.returncode, "output": output[-20000:]}, ensure_ascii=False)
    except subprocess.TimeoutExpired:
        return json.dumps({"ok": False, "error": f"命令超时（{timeout}s）"}, ensure_ascii=False)
    except Exception as error:
        return json.dumps({"error": str(error)}, ensure_ascii=False)


# ───────────────────────── 工具声明 ─────────────────────────

CLOUD_TOOL_SPECS = [
    {"type": "function", "function": {"name": "web-search", "description": "搜索互联网（优先 Bing，备选百度）", "parameters": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}}},
    {"type": "function", "function": {"name": "web-fetch", "description": "获取网页正文", "parameters": {"type": "object", "properties": {"url": {"type": "string"}, "max_chars": {"type": "integer"}}, "required": ["url"]}}},
]

LOCAL_TOOL_SPECS = [
    {"type": "function", "function": {"name": "web-search", "description": "搜索互联网（优先 Bing，备选百度）", "parameters": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}}},
    {"type": "function", "function": {"name": "web-fetch", "description": "获取网页正文", "parameters": {"type": "object", "properties": {"url": {"type": "string"}, "max_chars": {"type": "integer"}}, "required": ["url"]}}},
    {"type": "function", "function": {"name": "file-read", "description": "读取工作区文件", "parameters": {"type": "object", "properties": {"path": {"type": "string"}, "max_chars": {"type": "integer"}}, "required": ["path"]}}},
    {"type": "function", "function": {"name": "file-write", "description": "在工作区创建或覆盖文件", "parameters": {"type": "object", "properties": {"path": {"type": "string"}, "content": {"type": "string"}, "mode": {"type": "string", "enum": ["write", "append"]}}, "required": ["path", "content"]}}},
    {"type": "function", "function": {"name": "list-dir", "description": "列出工作区目录内容", "parameters": {"type": "object", "properties": {"path": {"type": "string"}}}}},
    {"type": "function", "function": {"name": "run-command", "description": "在工作区运行 shell 命令（只读模式不可用；安全模式需要确认）", "parameters": {"type": "object", "properties": {"command": {"type": "string"}}, "required": ["command"]}}},
]

# Worker 保留旧名称：云端只提供网络工具
TOOL_SPECS = CLOUD_TOOL_SPECS

ALLOWED_BY_MODE = {
    "read-only": {"web-search", "web-fetch", "file-read", "list-dir"},
    "sandbox-workspace-access": {"web-search", "web-fetch", "file-read", "file-write", "list-dir", "run-command"},
    "workspace-access": {"web-search", "web-fetch", "file-read", "file-write", "list-dir", "run-command"},
    "sandbox-full-access": {"web-search", "web-fetch", "file-read", "file-write", "list-dir", "run-command"},
    "full-access": {"web-search", "web-fetch", "file-read", "file-write", "list-dir", "run-command"},
}


def execute(name: str, arguments: dict, context: dict | None = None) -> str:
    args = arguments or {}
    context = context or {}
    mode = str(context.get("mode") or "workspace-access")
    normalized = {
        "web_search": "web-search", "websearch": "web-search",
        "web_fetch": "web-fetch", "webfetch": "web-fetch",
        "file_edit": "file-write", "fileedit": "file-write", "file_edit": "file-write",
        "file_read": "file-read", "fileread": "file-read",
        "file_write": "file-write", "filewrite": "file-write",
        "list_dir": "list-dir", "listdir": "list-dir",
        "run_command": "run-command", "runcommand": "run-command",
    }.get(name, name)
    if normalized not in ALLOWED_BY_MODE.get(mode, ALLOWED_BY_MODE["workspace-access"]):
        return json.dumps({"error": f"当前权限模式（{mode}）不允许使用工具：{name}"}, ensure_ascii=False)
    if normalized == "web-search":
        return web_search(args.get("query", ""), int(args.get("count", 6) or 6))
    if normalized == "web-fetch":
        return web_fetch(args.get("url", ""), int(args.get("max_chars", 8000) or 8000))
    if normalized == "file-read":
        return file_read(args.get("path", ""), int(args.get("max_chars", 20000) or 20000), ctx_merge(args, context))
    if normalized == "file-write":
        return file_write(args.get("path", ""), args.get("content", ""), args.get("mode", "write"), ctx_merge(args, context))
    if normalized == "list-dir":
        return list_dir(args.get("path", ""), ctx_merge(args, context))
    if normalized == "run-command":
        return run_command(args.get("command", ""), ctx_merge(args, context))
    return json.dumps({"error": f"unknown tool: {name}"}, ensure_ascii=False)


def ctx_merge(args: dict, context: dict) -> dict:
    merged = dict(context or {})
    if args.get("approved"):
        merged["approved"] = True
    return merged
