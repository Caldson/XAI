"""Built-in XAI tools: web-search, web-fetch, file-edit."""
from __future__ import annotations

import html
import json
import re
import urllib.parse
import urllib.request
from pathlib import Path

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
WORKSPACE = Path.home() / "XAI-Workspace"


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


def file_edit(path: str, content: str, mode: str = "write") -> str:
    target = Path(path)
    if not target.is_absolute():
        target = WORKSPACE / target
    target = target.resolve()
    WORKSPACE.mkdir(parents=True, exist_ok=True)
    if WORKSPACE.resolve() not in target.parents and target != WORKSPACE.resolve():
        return json.dumps({"error": "path outside workspace"}, ensure_ascii=False)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        if mode == "append":
            with target.open("a", encoding="utf-8") as fh:
                fh.write(str(content or ""))
        else:
            target.write_text(str(content or ""), encoding="utf-8")
        return json.dumps({"ok": True, "path": str(target), "bytes": target.stat().st_size}, ensure_ascii=False)
    except Exception as error:
        return json.dumps({"error": str(error)}, ensure_ascii=False)


TOOL_SPECS = [
    {"type": "function", "function": {"name": "web-search", "description": "搜索互联网（优先 Bing，备选百度）", "parameters": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}}},
    {"type": "function", "function": {"name": "web-fetch", "description": "获取网页正文", "parameters": {"type": "object", "properties": {"url": {"type": "string"}, "max_chars": {"type": "integer"}}, "required": ["url"]}}},
    {"type": "function", "function": {"name": "file-edit", "description": "在 XAI-Workspace 中写入或追加文件", "parameters": {"type": "object", "properties": {"path": {"type": "string"}, "content": {"type": "string"}, "mode": {"type": "string", "enum": ["write", "append"]}}, "required": ["path", "content"]}}},
]


def execute(name: str, arguments: dict) -> str:
    args = arguments or {}
    if name in ("web-search", "web_search", "websearch"):
        return web_search(args.get("query", ""), int(args.get("count", 6) or 6))
    if name in ("web-fetch", "web_fetch", "webfetch"):
        return web_fetch(args.get("url", ""), int(args.get("max_chars", 8000) or 8000))
    if name in ("file-edit", "file_edit", "fileedit"):
        return file_edit(args.get("path", ""), args.get("content", ""), args.get("mode", "write"))
    return json.dumps({"error": f"unknown tool: {name}"}, ensure_ascii=False)
