"""XAI tools: web-search, web-fetch and workspace/file/shell/git tools.

Access modes:
  read-only              只读；可用搜索/获取网页/读文件，不可写、不可运行命令
  sandbox-workspace-access  安全读写；仅工作区读写，运行命令需确认
  workspace-access       读写（默认）；仅工作区读写，可运行命令
  sandbox-full-access    安全完全；任意路径读写，运行命令需确认
  full-access            完全；任意路径读写，可运行命令
"""
from __future__ import annotations

import difflib
import html
import json
import os
import re
import shutil
import subprocess
import time
import urllib.parse
import urllib.request
from pathlib import Path

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
DEFAULT_WORKSPACE = Path(__file__).resolve().parent.parent / "workspace"
MODE_CONFIRM_COMMAND = {"sandbox-workspace-access", "sandbox-full-access"}
MODE_WORKSPACE_ONLY = {"read-only", "sandbox-workspace-access", "workspace-access"}
VALID_MODES = ["read-only", "sandbox-workspace-access", "workspace-access", "sandbox-full-access", "full-access"]
APPROVAL_TOOLS = {"run-command", "git-commit", "git-push", "git-fetch", "git-pull"}
GIT_TOOLS = {"git-commit", "git-push", "git-fetch", "git-pull"}

BINARY_EXTENSIONS = {
    ".exe", ".dll", ".so", ".dylib", ".bin", ".dat", ".com", ".msi", ".sys",
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".ico", ".tif", ".tiff",
    ".pdf", ".zip", ".gz", ".bz2", ".xz", ".7z", ".rar", ".tar", ".jar", ".war",
    ".mp3", ".mp4", ".wav", ".avi", ".mov", ".mkv", ".flac", ".ogg", ".webm",
    ".woff", ".woff2", ".ttf", ".otf", ".eot", ".class", ".pyc", ".pyo",
    ".gguf", ".safetensors", ".pt", ".pth", ".onnx", ".db", ".sqlite",
}

TOOL_ALIASES = {
    "web_search": "web-search", "websearch": "web-search",
    "web_fetch": "web-fetch", "webfetch": "web-fetch",
    "file_edit": "file-write", "fileedit": "file-write", "file_write": "file-write", "filewrite": "file-write",
    "file_read": "file-read", "fileread": "file-read",
    "list_dir": "list-dir", "listdir": "list-dir",
    "run_command": "run-command", "runcommand": "run-command",
    "git_commit": "git-commit", "gitcommit": "git-commit",
    "git_push": "git-push", "gitpush": "git-push",
    "git_fetch": "git-fetch", "gitfetch": "git-fetch",
    "git_pull": "git-pull", "gitpull": "git-pull",
}


def normalize_tool_name(name: str) -> str:
    return TOOL_ALIASES.get(str(name or ""), str(name or ""))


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


def _relative_path(target: Path, ctx: dict) -> str:
    try:
        return target.relative_to(ctx["cwd"]).as_posix()
    except Exception:
        return str(target)


def _int_or_none(value) -> int | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        return int(text)
    except Exception:
        try:
            return int(float(text))
        except Exception:
            return None


def _looks_binary_bytes(target: Path, raw: bytes) -> bool:
    if target.suffix.lower() in BINARY_EXTENSIONS:
        return True
    return b"\x00" in raw[:8192]


def _looks_binary_text(target: Path, text: str) -> bool:
    if target.suffix.lower() in BINARY_EXTENSIONS:
        return True
    return "\x00" in text[:8192]


def _diff_stats(old_text: str, new_text: str) -> tuple[int, int]:
    old_lines = old_text.splitlines()
    new_lines = new_text.splitlines()
    added = removed = 0
    matcher = difflib.SequenceMatcher(None, old_lines, new_lines, autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag in ("replace", "delete"):
            removed += i2 - i1
        if tag in ("replace", "insert"):
            added += j2 - j1
    return added, removed


def file_read(path: str, start_line=None, end_line=None, max_chars: int = 20000, context: dict | None = None) -> str:
    ctx = _ctx({}, context)
    target, error = _check_path(path, ctx, write=False)
    if error:
        return json.dumps({"error": error}, ensure_ascii=False)
    has_start = _int_or_none(start_line) is not None
    has_end = _int_or_none(end_line) is not None
    try:
        if not target.exists():
            return json.dumps({"error": f"文件不存在：{target}"}, ensure_ascii=False)
        if target.is_dir():
            return json.dumps({"error": f"这是目录，请用 list-dir：{target}"}, ensure_ascii=False)
        raw = target.read_bytes()
        if _looks_binary_bytes(target, raw):
            return json.dumps({"ok": True, "path": str(target), "relative_path": _relative_path(target, ctx), "binary": True, "content": "", "start_line": 0, "end_line": 0, "total_lines": 0, "has_start": has_start, "has_end": has_end, "truncated": False}, ensure_ascii=False)
        text = raw.decode("utf-8", "replace")
        lines = text.splitlines()
        total = len(lines)
        start = 1
        end = total
        if has_start:
            start = max(1, _int_or_none(start_line) or 1)
        if has_end:
            end = max(1, _int_or_none(end_line) or total)
        start = min(start, max(total, 1))
        end = min(end, total)
        if end < start:
            end = start
        selected = "\n".join(lines[start - 1:end]) if total else ""
        limit = max(1, min(60000, int(max_chars or 20000)))
        truncated = len(selected) > limit
        return json.dumps({
            "ok": True, "path": str(target), "relative_path": _relative_path(target, ctx),
            "binary": False, "content": selected[:limit], "truncated": truncated,
            "start_line": start, "end_line": end, "total_lines": total,
            "has_start": has_start, "has_end": has_end,
        }, ensure_ascii=False)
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
        return json.dumps({"ok": True, "path": str(target), "relative_path": _relative_path(target, ctx), "entries": entries}, ensure_ascii=False)
    except Exception as error:
        return json.dumps({"error": str(error), "path": str(target)}, ensure_ascii=False)


def file_write(path: str, content: str, mode: str = "write", description: str = "", context: dict | None = None) -> str:
    ctx = _ctx({}, context)
    target, error = _check_path(path, ctx, write=True)
    if error:
        return json.dumps({"error": error}, ensure_ascii=False)
    try:
        content = str(content or "")
        existed = target.exists() and target.is_file()
        old_text = ""
        binary = _looks_binary_text(target, content)
        if existed:
            try:
                old_raw = target.read_bytes()
                if _looks_binary_bytes(target, old_raw):
                    binary = True
                elif not binary:
                    old_text = old_raw.decode("utf-8", "replace")
            except Exception:
                binary = True
        if binary:
            added = removed = 0
        else:
            new_text = (old_text + content) if mode == "append" else content
            added, removed = _diff_stats(old_text, new_text)
        target.parent.mkdir(parents=True, exist_ok=True)
        if mode == "append":
            with target.open("a", encoding="utf-8") as handle:
                handle.write(content)
        else:
            target.write_text(content, encoding="utf-8")
        return json.dumps({
            "ok": True, "path": str(target), "relative_path": _relative_path(target, ctx),
            "bytes": target.stat().st_size, "added": added, "removed": removed,
            "binary": binary, "created": not existed, "description": str(description or ""),
        }, ensure_ascii=False)
    except Exception as error:
        return json.dumps({"error": str(error), "path": str(target)}, ensure_ascii=False)


def _run_shell(command: str, cwd: str, timeout: int = 60) -> tuple[int, str, str, str]:
    if os.name == "nt":
        exe = shutil.which("pwsh") or shutil.which("powershell") or "powershell"
        script = "[Console]::OutputEncoding=[System.Text.Encoding]::UTF8; $OutputEncoding=[System.Text.Encoding]::UTF8; " + command
        completed = subprocess.run([exe, "-NoProfile", "-NonInteractive", "-Command", script], cwd=cwd, capture_output=True, text=True, timeout=timeout, encoding="utf-8", errors="replace")
        return completed.returncode, completed.stdout or "", completed.stderr or "", "powershell"
    completed = subprocess.run(["bash", "-lc", command], cwd=cwd, capture_output=True, text=True, timeout=timeout, encoding="utf-8", errors="replace")
    return completed.returncode, completed.stdout or "", completed.stderr or "", "bash"


def run_command(command: str, description: str = "", context: dict | None = None, timeout: int = 60) -> str:
    ctx = _ctx({}, context)
    command = str(command or "").strip()
    description = str(description or "").strip()
    if not command:
        return json.dumps({"error": "empty command"}, ensure_ascii=False)
    if ctx["mode"] == "read-only":
        return json.dumps({"error": "当前为只读模式，不能运行命令"}, ensure_ascii=False)
    if ctx["mode"] in MODE_CONFIRM_COMMAND and not ctx["approved"]:
        return json.dumps({"approval_required": True, "tool": "run-command", "args": {"description": description, "command": command}, "reason": "当前安全模式下运行命令需要你确认"}, ensure_ascii=False)
    started = time.time()
    try:
        returncode, stdout, stderr, shell = _run_shell(command, str(ctx["cwd"]), timeout=max(1, min(600, int(timeout or 60))))
        output = stdout + (("\n[stderr]\n" + stderr) if stderr.strip() else "")
        return json.dumps({"ok": returncode == 0, "returncode": returncode, "output": output[-20000:], "command": command, "description": description, "shell": shell, "duration_ms": int((time.time() - started) * 1000)}, ensure_ascii=False)
    except subprocess.TimeoutExpired:
        return json.dumps({"ok": False, "error": f"命令超时（{timeout}s）", "command": command, "description": description}, ensure_ascii=False)
    except Exception as error:
        return json.dumps({"error": str(error), "command": command, "description": description}, ensure_ascii=False)


# ───────────────────────── Git ─────────────────────────

def _git(args: list[str], cwd: Path, timeout: int = 120) -> tuple[int, str, str]:
    try:
        completed = subprocess.run(["git", *args], cwd=str(cwd), capture_output=True, text=True, timeout=timeout, encoding="utf-8", errors="replace")
        return completed.returncode, completed.stdout or "", completed.stderr or ""
    except subprocess.TimeoutExpired:
        return 124, "", f"git 命令超时（{timeout}s）"
    except FileNotFoundError:
        return 127, "", "找不到 git，请先安装 Git 并确保它在 PATH 中"
    except Exception as error:
        return 1, "", str(error)


def _git_repo(ctx: dict) -> tuple[bool, str]:
    code, out, err = _git(["rev-parse", "--is-inside-work-tree"], ctx["cwd"], 20)
    if code != 0 or out.strip() != "true":
        return False, (err or out or "当前工作区不是 Git 仓库").strip()
    return True, ""


def _parse_commits(text: str, limit: int = 50) -> list[dict]:
    commits = []
    for chunk in str(text or "").split("\x1e"):
        chunk = chunk.strip("\r\n")
        if not chunk.strip():
            continue
        parts = chunk.split("\x1f")
        hash_ = parts[0].strip()
        subject = parts[1].strip() if len(parts) > 1 else ""
        body = parts[2].strip() if len(parts) > 2 else ""
        if hash_:
            commits.append({"hash": hash_, "subject": subject, "body": body})
        if len(commits) >= limit:
            break
    return commits


def _git_log(rev_args: list[str], cwd: Path, limit: int = 50) -> list[dict]:
    code, out, _err = _git(["log", "--format=%H%x1f%s%x1f%b%x1e", "-n", str(limit), *rev_args], cwd, 30)
    if code != 0:
        return []
    return _parse_commits(out, limit)


def _git_branch(cwd: Path) -> str:
    code, out, _err = _git(["rev-parse", "--abbrev-ref", "HEAD"], cwd, 15)
    return out.strip() if code == 0 else ""


def _approval_payload(tool: str, args: dict, ctx: dict) -> str | None:
    if ctx["mode"] in MODE_CONFIRM_COMMAND and not ctx["approved"]:
        reason = "当前安全模式下运行命令需要你确认"
        return json.dumps({"approval_required": True, "tool": tool, "args": args, "reason": reason}, ensure_ascii=False)
    return None


def git_commit(message: str = "", description: str = "", files=None, add_all: bool = True, context: dict | None = None) -> str:
    ctx = _ctx({}, context)
    if ctx["mode"] == "read-only":
        return json.dumps({"error": "当前为只读模式，不能提交 Git"}, ensure_ascii=False)
    blocked = _approval_payload("git-commit", {"description": description, "message": message, "files": files, "add_all": add_all}, ctx)
    if blocked:
        return blocked
    ok, reason = _git_repo(ctx)
    if not ok:
        return json.dumps({"ok": False, "error": reason}, ensure_ascii=False)
    msg = str(message or description or "").strip()
    if not msg:
        return json.dumps({"ok": False, "error": "commit message 不能为空"}, ensure_ascii=False)
    cwd = ctx["cwd"]
    if files:
        code, out, err = _git(["add", "--", *[str(item) for item in files]], cwd, 60)
    elif add_all:
        code, out, err = _git(["add", "-A"], cwd, 60)
    else:
        code, out, err = 0, "", ""
    if code != 0:
        return json.dumps({"ok": False, "error": (err or out or "git add 失败").strip()[:2000], "description": description}, ensure_ascii=False)
    staged = _git(["diff", "--cached", "--quiet"], cwd, 30)[0]
    if staged == 0:
        return json.dumps({"ok": False, "error": "没有可提交的更改", "description": description}, ensure_ascii=False)
    code, out, err = _git(["commit", "-m", msg], cwd, 120)
    if code != 0:
        return json.dumps({"ok": False, "error": (err or out or "git commit 失败").strip()[:4000], "description": description}, ensure_ascii=False)
    show = _git(["show", "-s", "--format=%H%x1f%s%x1f%b%x1e", "HEAD"], cwd, 20)
    commits = _parse_commits(show[1], 1) if show[0] == 0 else []
    return json.dumps({"ok": True, "tool": "git-commit", "commits": commits, "output": (out + ("\n" + err if err.strip() else "")).strip()[-4000:], "description": description, "branch": _git_branch(cwd)}, ensure_ascii=False)


def git_push(description: str = "", remote: str = "", branch: str = "", context: dict | None = None) -> str:
    ctx = _ctx({}, context)
    if ctx["mode"] == "read-only":
        return json.dumps({"error": "当前为只读模式，不能 push"}, ensure_ascii=False)
    blocked = _approval_payload("git-push", {"description": description, "remote": remote, "branch": branch}, ctx)
    if blocked:
        return blocked
    ok, reason = _git_repo(ctx)
    if not ok:
        return json.dumps({"ok": False, "error": reason}, ensure_ascii=False)
    cwd = ctx["cwd"]
    branch_name = str(branch or "").strip() or _git_branch(cwd)
    remote_name = str(remote or "").strip()
    code, upstream, _err = _git(["rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}"], cwd, 20)
    upstream = upstream.strip() if code == 0 else ""
    commits = _git_log([upstream + "..HEAD"], cwd) if upstream else _git_log(["HEAD", "--not", "--remotes"], cwd)
    if remote_name or branch:
        args = ["push", remote_name or "origin"] + ([branch_name] if branch_name else [])
    elif upstream:
        args = ["push"]
    else:
        args = ["push", "-u", "origin", branch_name] if branch_name else ["push"]
    code, out, err = _git(args, cwd, 240)
    output = (out + ("\n" + err if err.strip() else "")).strip()
    if code != 0:
        return json.dumps({"ok": False, "error": (output or "git push 失败")[:4000], "commits": commits, "description": description, "branch": branch_name, "remote": remote_name or "origin"}, ensure_ascii=False)
    return json.dumps({"ok": True, "tool": "git-push", "commits": commits, "output": output[-4000:], "description": description, "branch": branch_name, "remote": remote_name or (upstream.split("/", 1)[0] if upstream else "origin")}, ensure_ascii=False)


def git_fetch(description: str = "", remote: str = "", context: dict | None = None) -> str:
    ctx = _ctx({}, context)
    if ctx["mode"] == "read-only":
        return json.dumps({"error": "当前为只读模式，不能 fetch"}, ensure_ascii=False)
    blocked = _approval_payload("git-fetch", {"description": description, "remote": remote}, ctx)
    if blocked:
        return blocked
    ok, reason = _git_repo(ctx)
    if not ok:
        return json.dumps({"ok": False, "error": reason}, ensure_ascii=False)
    cwd = ctx["cwd"]
    remote_name = str(remote or "").strip()
    code, out, err = _git(["fetch", remote_name] if remote_name else ["fetch"], cwd, 240)
    output = (out + ("\n" + err if err.strip() else "")).strip()
    if code != 0:
        return json.dumps({"ok": False, "error": (output or "git fetch 失败")[:4000], "description": description, "remote": remote_name or "origin"}, ensure_ascii=False)
    commits = _git_log(["HEAD..FETCH_HEAD"], cwd)
    return json.dumps({"ok": True, "tool": "git-fetch", "commits": commits, "output": output[-4000:], "description": description, "remote": remote_name or "origin"}, ensure_ascii=False)


def git_pull(description: str = "", remote: str = "", branch: str = "", context: dict | None = None) -> str:
    ctx = _ctx({}, context)
    if ctx["mode"] == "read-only":
        return json.dumps({"error": "当前为只读模式，不能 pull"}, ensure_ascii=False)
    blocked = _approval_payload("git-pull", {"description": description, "remote": remote, "branch": branch}, ctx)
    if blocked:
        return blocked
    ok, reason = _git_repo(ctx)
    if not ok:
        return json.dumps({"ok": False, "error": reason}, ensure_ascii=False)
    cwd = ctx["cwd"]
    before = _git(["rev-parse", "HEAD"], cwd, 15)[1].strip()
    args = ["pull"]
    if remote:
        args.append(str(remote).strip())
    if branch:
        args.append(str(branch).strip())
    code, out, err = _git(args, cwd, 240)
    output = (out + ("\n" + err if err.strip() else "")).strip()
    after = _git(["rev-parse", "HEAD"], cwd, 15)[1].strip()
    commits = _git_log([before + ".." + after], cwd) if before and after and before != after else []
    if code != 0:
        return json.dumps({"ok": False, "error": (output or "git pull 失败")[:4000], "commits": commits, "description": description, "branch": _git_branch(cwd), "remote": str(remote or "origin")}, ensure_ascii=False)
    return json.dumps({"ok": True, "tool": "git-pull", "commits": commits, "output": output[-4000:], "description": description, "branch": _git_branch(cwd), "remote": str(remote or "origin")}, ensure_ascii=False)


# ───────────────────────── 工具声明 ─────────────────────────

CLOUD_TOOL_SPECS = [
    {"type": "function", "function": {"name": "web-search", "description": "搜索互联网（优先 Bing，备选百度）", "parameters": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}}},
    {"type": "function", "function": {"name": "web-fetch", "description": "获取网页正文", "parameters": {"type": "object", "properties": {"url": {"type": "string"}, "max_chars": {"type": "integer"}}, "required": ["url"]}}},
]

LOCAL_TOOL_SPECS = [
    {"type": "function", "function": {"name": "web-search", "description": "搜索互联网（优先 Bing，备选百度）", "parameters": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}}},
    {"type": "function", "function": {"name": "web-fetch", "description": "获取网页正文", "parameters": {"type": "object", "properties": {"url": {"type": "string"}, "max_chars": {"type": "integer"}}, "required": ["url"]}}},
    {"type": "function", "function": {"name": "file-read", "description": "读取工作区文件，可指定开始行和结束行（1 开始）", "parameters": {"type": "object", "properties": {"path": {"type": "string"}, "start_line": {"type": "integer"}, "end_line": {"type": "integer"}, "max_chars": {"type": "integer"}}, "required": ["path"]}}},
    {"type": "function", "function": {"name": "file-write", "description": "在工作区创建、覆盖或追加文件，返回增删行数", "parameters": {"type": "object", "properties": {"description": {"type": "string"}, "path": {"type": "string"}, "content": {"type": "string"}, "mode": {"type": "string", "enum": ["write", "append"]}}, "required": ["description", "path", "content"]}}},
    {"type": "function", "function": {"name": "list-dir", "description": "列出工作区目录内容", "parameters": {"type": "object", "properties": {"path": {"type": "string"}}}}},
    {"type": "function", "function": {"name": "run-command", "description": "在 PowerShell 中运行命令（只读模式不可用；安全模式需要确认）", "parameters": {"type": "object", "properties": {"description": {"type": "string"}, "command": {"type": "string"}, "timeout": {"type": "integer"}}, "required": ["description", "command"]}}},
    {"type": "function", "function": {"name": "git-commit", "description": "提交当前工作区的更改", "parameters": {"type": "object", "properties": {"description": {"type": "string"}, "message": {"type": "string"}, "files": {"type": "array", "items": {"type": "string"}}, "add_all": {"type": "boolean"}}, "required": ["description", "message"]}}},
    {"type": "function", "function": {"name": "git-push", "description": "推送当前分支到远程仓库", "parameters": {"type": "object", "properties": {"description": {"type": "string"}, "remote": {"type": "string"}, "branch": {"type": "string"}}, "required": ["description"]}}},
    {"type": "function", "function": {"name": "git-fetch", "description": "从远程获取最新提交", "parameters": {"type": "object", "properties": {"description": {"type": "string"}, "remote": {"type": "string"}}, "required": ["description"]}}},
    {"type": "function", "function": {"name": "git-pull", "description": "拉取并合并远程提交", "parameters": {"type": "object", "properties": {"description": {"type": "string"}, "remote": {"type": "string"}, "branch": {"type": "string"}}, "required": ["description"]}}},
]

# Worker 保留旧名称：云端只提供网络工具
TOOL_SPECS = CLOUD_TOOL_SPECS

ALLOWED_BY_MODE = {
    "read-only": {"web-search", "web-fetch", "file-read", "list-dir"},
    "sandbox-workspace-access": {"web-search", "web-fetch", "file-read", "file-write", "list-dir", "run-command", "git-commit", "git-push", "git-fetch", "git-pull"},
    "workspace-access": {"web-search", "web-fetch", "file-read", "file-write", "list-dir", "run-command", "git-commit", "git-push", "git-fetch", "git-pull"},
    "sandbox-full-access": {"web-search", "web-fetch", "file-read", "file-write", "list-dir", "run-command", "git-commit", "git-push", "git-fetch", "git-pull"},
    "full-access": {"web-search", "web-fetch", "file-read", "file-write", "list-dir", "run-command", "git-commit", "git-push", "git-fetch", "git-pull"},
}


def execute(name: str, arguments: dict, context: dict | None = None) -> str:
    args = arguments or {}
    context = context or {}
    mode = str(context.get("mode") or "workspace-access")
    normalized = normalize_tool_name(name)
    if normalized not in ALLOWED_BY_MODE.get(mode, ALLOWED_BY_MODE["workspace-access"]):
        return json.dumps({"error": f"当前权限模式（{mode}）不允许使用工具：{name}"}, ensure_ascii=False)
    if normalized == "web-search":
        return web_search(args.get("query", ""), int(args.get("count", 6) or 6))
    if normalized == "web-fetch":
        return web_fetch(args.get("url", ""), int(args.get("max_chars", 8000) or 8000))
    if normalized == "file-read":
        return file_read(args.get("path", ""), args.get("start_line"), args.get("end_line"), int(args.get("max_chars", 20000) or 20000), ctx_merge(args, context))
    if normalized == "file-write":
        return file_write(args.get("path", ""), args.get("content", ""), args.get("mode", "write"), args.get("description", ""), ctx_merge(args, context))
    if normalized == "list-dir":
        return list_dir(args.get("path", ""), ctx_merge(args, context))
    if normalized == "run-command":
        return run_command(args.get("command", ""), args.get("description", ""), ctx_merge(args, context), int(args.get("timeout", 60) or 60))
    if normalized == "git-commit":
        return git_commit(args.get("message", ""), args.get("description", ""), args.get("files"), args.get("add_all", True), ctx_merge(args, context))
    if normalized == "git-push":
        return git_push(args.get("description", ""), args.get("remote", ""), args.get("branch", ""), ctx_merge(args, context))
    if normalized == "git-fetch":
        return git_fetch(args.get("description", ""), args.get("remote", ""), ctx_merge(args, context))
    if normalized == "git-pull":
        return git_pull(args.get("description", ""), args.get("remote", ""), args.get("branch", ""), ctx_merge(args, context))
    return json.dumps({"error": f"unknown tool: {name}"}, ensure_ascii=False)


def ctx_merge(args: dict, context: dict) -> dict:
    merged = dict(context or {})
    if args.get("approved"):
        merged["approved"] = True
    return merged
