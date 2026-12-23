#!/usr/bin/env python
"""Build tiered, multilingual programming tutorial datasets for XRing 2.0.

Outputs (under model/xring2/data/):
  xring2-basic.jsonl   0.5b tier: short/basic tutorials + simple code tasks
  xring2-medium.jsonl  0.8b tier: basic + medium
  xring2-most.jsonl    1b tier:   basic + medium + advanced
  xring2-coder.jsonl   coder tier: everything, including Magicoder OSS-instruct
  manifest.json        sources, licenses, hashes, counts

Design:
- Tutorials: Python docs (en/zh/ja), MDN JavaScript/HTML/CSS guides (en/zh/ja).
  Each h2 section becomes one "write a tutorial explaining ..." example whose
  answer is the (converted) Markdown of that section.
- Code instructions: CodeAlpaca-20k (en), Magicoder OSS-Instruct (en, coder
  only), Amenokaku-Code-Instruct (ja, permissive-license rows only), and the
  existing alpaca-zh file (zh general).
- Tiers are cumulative. `difficulty` is length-driven (plus page/source floors
  so advanced topics do not leak into the basic tier). Magicoder rows are
  coder-only by design.

Usage:
  .venv\\Scripts\\python.exe model\\xring2\\build_dataset.py
  .venv\\Scripts\\python.exe model\\xring2\\build_dataset.py --offline  # cache only
  .venv\\Scripts\\python.exe model\\xring2\\build_dataset.py --full-coder
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import random
import re
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urljoin

from bs4 import BeautifulSoup, Comment, NavigableString, Tag

ROOT = Path(__file__).resolve().parents[2]
X2 = Path(__file__).resolve().parent
DATA_DIR = X2 / "data"
RAW_DIR = DATA_DIR / "raw"
DOCS_RAW = RAW_DIR / "docs"
OUT_DIR = DATA_DIR

USER_AGENT = "XRing2DatasetBuilder/1.0 (+https://github.com/; research dataset build)"
SEED = 42

# ---------------------------------------------------------------------------
# Source definitions (licenses verified against HF dataset cards 2026-12-23)
# ---------------------------------------------------------------------------
SOURCES = {
    "codealpaca": {
        "repo": "sahil2801/CodeAlpaca-20k",
        "file": "code_alpaca_20k.json",
        "url": "https://huggingface.co/datasets/sahil2801/CodeAlpaca-20k/resolve/main/code_alpaca_20k.json",
        "fallback_url": "https://hf-mirror.com/datasets/sahil2801/CodeAlpaca-20k/resolve/main/code_alpaca_20k.json",
        "license": "CC-BY-4.0",
        "license_url": "https://creativecommons.org/licenses/by/4.0/",
        "page": "https://huggingface.co/datasets/sahil2801/CodeAlpaca-20k",
        "cap": 20000,
        "note": "20k English code instructions (self-instruct style).",
    },
    "magicoder": {
        "repo": "ise-uiuc/Magicoder-OSS-Instruct-75K",
        "file": "magicoder_oss_instruct.jsonl",
        "url": "https://huggingface.co/datasets/ise-uiuc/Magicoder-OSS-Instruct-75K/resolve/main/data-oss_instruct-decontaminated.jsonl",
        "fallback_url": "https://hf-mirror.com/datasets/ise-uiuc/Magicoder-OSS-Instruct-75K/resolve/main/data-oss_instruct-decontaminated.jsonl",
        "license": "MIT",
        "license_url": "https://opensource.org/license/mit",
        "page": "https://huggingface.co/datasets/ise-uiuc/Magicoder-OSS-Instruct-75K",
        "cap": 8000,
        "note": "75k OSS-grounded code instructions across languages. Coder tier only; deterministically reservoir-sampled to cap (use --full-coder for all).",
    },
    "amenokaku": {
        "repo": "kunishou/amenokaku-code-instruct",
        "file": "amenokaku_code_instruct.json",
        "url": "https://huggingface.co/datasets/kunishou/amenokaku-code-instruct/resolve/main/amenokaku_code_instruct.json",
        "fallback_url": "https://hf-mirror.com/datasets/kunishou/amenokaku-code-instruct/resolve/main/amenokaku_code_instruct.json",
        "license": "MIT / Apache-2.0 / Unlicense (per-row liscence field); custom-licensed rows excluded",
        "license_url": "https://huggingface.co/datasets/kunishou/amenokaku-code-instruct",
        "page": "https://huggingface.co/datasets/kunishou/amenokaku-code-instruct",
        "cap": 4000,
        "note": "5,376 Japanese code instructions (code generation/fix/behaviour). Mixed-license dataset; only rows labelled MIT, Apache-2.0 or The Unliscence are kept.",
    },
    "alpaca_zh": {
        "repo": "shibing624/alpaca-zh",
        "file": None,
        "local": ROOT / "data" / "alpaca_gpt4_data_zh.json",
        "url": "https://huggingface.co/datasets/shibing624/alpaca-zh",
        "license": "CC-BY-4.0",
        "license_url": "https://creativecommons.org/licenses/by/4.0/",
        "page": "https://huggingface.co/datasets/shibing624/alpaca-zh",
        "cap": 4000,
        "note": "Existing 48,818-row Chinese general instruction file used by xring-ai1.0; sampled to cap.",
    },
}

# ---------------------------------------------------------------------------
# Documentation / tutorial definitions
# ---------------------------------------------------------------------------
# rank 0 = basic, 1 = medium, 2 = advanced (topic floor; length can raise it).
MDN_LOCALES = {"en": "en-US", "zh": "zh-CN", "ja": "ja"}
MDN_SECTIONS = {
    "javascript": {
        "path": "Web/JavaScript/Guide",
        "license": "CC-BY-SA-2.5",
        "pages": [
            ("Introduction", 0), ("Grammar_and_types", 0), ("Control_flow_and_error_handling", 1),
            ("Loops_and_iteration", 1), ("Functions", 1), ("Expressions_and_operators", 1),
            ("Numbers_and_strings", 1), ("Indexed_collections", 1), ("Keyed_collections", 1),
            ("Working_with_objects", 1), ("Using_classes", 2), ("Using_promises", 2),
            ("Regular_expressions", 2), ("Modules", 2), ("Typed_arrays", 2),
            ("Iterators_and_generators", 2),
        ],
    },
    "html": {
        "path": "Learn_web_development/Core/Structuring_content",
        "license": "CC-BY-SA-2.5",
        "pages": [
            ("Basic_HTML_syntax", 0), ("Webpage_metadata", 0), ("Headings_and_paragraphs", 0),
            ("Emphasis_and_importance", 0), ("Lists", 0), ("Creating_links", 1),
            ("Structuring_documents", 1), ("HTML_images", 1), ("HTML_forms", 1),
            ("HTML_table_basics", 1), ("Advanced_text_features", 2), ("Debugging_HTML", 2),
        ],
    },
    "css": {
        "path": "Learn_web_development/Core/Styling_basics",
        "license": "CC-BY-SA-2.5",
        "pages": [
            ("What_is_CSS", 0), ("Getting_started", 0), ("Basic_selectors", 0),
            ("Box_model", 1), ("Values_and_units", 1), ("Sizing", 1),
            ("Backgrounds_and_borders", 1), ("Handling_conflicts", 2),
            ("Debugging_CSS", 2), ("Advanced_styling_effects", 2),
        ],
    },
}
MDN_BASE = "https://developer.mozilla.org/{locale}/docs/{path}/{slug}"

PYTHON_PAGES = [
    ("appetite", 0), ("interpreter", 0), ("introduction", 0), ("controlflow", 1),
    ("datastructures", 1), ("modules", 1), ("inputoutput", 1), ("errors", 1),
    ("classes", 2), ("stdlib", 2), ("stdlib2", 2), ("venv", 2),
]
PYTHON_BASE = {
    "en": "https://docs.python.org/3/tutorial/{slug}.html",
    "zh": "https://docs.python.org/zh-cn/3/tutorial/{slug}.html",
    "ja": "https://docs.python.org/ja/3/tutorial/{slug}.html",
}
PYTHON_LICENSE = "PSF-2.0"
TOPIC_NAMES = {
    "python": {"zh": "Python", "en": "Python", "ja": "Python"},
    "javascript": {"zh": "JavaScript", "en": "JavaScript", "ja": "JavaScript"},
    "html": {"zh": "HTML", "en": "HTML", "ja": "HTML"},
    "css": {"zh": "CSS", "en": "CSS", "ja": "CSS"},
    "sql": {"zh": "SQL", "en": "SQL", "ja": "SQL"},
    "other": {"zh": "编程", "en": "programming", "ja": "プログラミング"},
    "general": {"zh": "通用", "en": "general", "ja": "一般"},
}

DIFFICULTY_RANK = {"basic": 0, "medium": 1, "advanced": 2, "expert": 3}
TIERS = [("basic", 0), ("medium", 1), ("most", 2), ("coder", 3)]
SKIP_SECTION_TITLES = {"see also", "references", "external links", "further reading", "next steps"}


# ---------------------------------------------------------------------------
# Network / cache helpers
# ---------------------------------------------------------------------------
def http_get(url: str, timeout: int = 60) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read()


def fetch_cached(url: str, dest: Path, timeout: int = 60) -> bytes | None:
    if dest.exists() and dest.stat().st_size > 0:
        return dest.read_bytes()
    dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        data = http_get(url, timeout=timeout)
    except Exception as error:  # noqa: BLE001
        print(f"[warn] download failed: {url} ({error})", flush=True)
        return None
    dest.write_bytes(data)
    return data


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


# ---------------------------------------------------------------------------
# HTML -> Markdown
# ---------------------------------------------------------------------------
SKIP_TAGS = {
    "script", "style", "nav", "aside", "footer", "header", "button", "form", "noscript",
    "svg", "iframe", "template", "dialog", "menu",
}
SKIP_CLASS_PARTS = (
    "sphinxsidebar", "related", "headerlink", "reference-toc", "prev-next", "metadata",
    "contributors", "article-footer", "breadcrumbs", "layout__header", "visually-hidden",
    "sidebar", "toc", "footer", "admonition-title", "example-header", "language-name",
)
BLOCK_TAGS = {
    "p", "div", "section", "article", "main", "ul", "ol", "dl", "dt", "dd", "figure",
    "figcaption", "details", "summary", "center", "blockquote", "table",
}
INLINE_TAGS = {"span", "strong", "em", "b", "i", "u", "sup", "sub", "kbd", "small", "mark", "abbr", "time"}
LANG_CLASS_RE = re.compile(r"(?:brush:\s*|language-)([a-zA-Z0-9+#._-]+)")
LANG_NAME_MAP = {
    "js": "javascript", "javascript": "javascript", "py": "python", "python": "python",
    "html": "html", "css": "css", "sql": "sql", "sh": "bash", "shell": "bash", "bash": "bash",
    "json": "json", "text": "text", "plain": "text", "xml": "xml", "cpp": "cpp", "java": "java",
    "c": "c", "ts": "typescript", "typescript": "typescript", "bash": "bash",
}


class MarkdownConverter:
    def __init__(self, base_url: str):
        self.base_url = base_url

    def convert(self, node: Tag) -> str:
        return normalize_markdown(self._walk(node))

    def _walk(self, node) -> str:
        if isinstance(node, Comment):
            return ""
        if isinstance(node, NavigableString):
            return re.sub(r"\s+", " ", str(node))
        if not isinstance(node, Tag):
            return ""
        name = node.name.lower()
        if name in SKIP_TAGS or self._skip_class(node):
            return ""
        if name == "pre":
            code = node.get_text()
            language = ""
            classes = " ".join(node.get("class") or [])
            match = LANG_CLASS_RE.search(classes)
            if match:
                language = LANG_NAME_MAP.get(match.group(1).lower(), match.group(1).lower())
            code = code.strip("\n")
            return f"\n\n```{language}\n{code}\n```\n\n"
        if name == "code":
            text = node.get_text(" ", strip=True)
            return f"`{text}`" if text else ""
        if re.fullmatch(r"h[1-6]", name):
            level = int(name[1])
            text = node.get_text(" ", strip=True)
            return f"\n\n{'#' * level} {text}\n\n"
        if name == "a":
            text = self._inline(node).strip()
            href = node.get("href", "")
            if href and not href.startswith(("http://", "https://", "mailto:", "#")):
                href = urljoin(self.base_url, href)
            if href.startswith("https://developer.mozilla.org/en-US/docs/") and "/" + self.base_url.split("/")[3] + "/" in self.base_url:
                href = href
            return f"[{text}]({href})" if text and href else text
        if name == "img":
            alt = node.get("alt", "").strip()
            src = node.get("src", "")
            if src and not src.startswith(("http://", "https://", "data:")):
                src = urljoin(self.base_url, src)
            return f"![{alt}]({src})" if alt else ""
        if name == "table":
            rows = []
            for tr in node.find_all("tr"):
                cells = [re.sub(r"\s+", " ", cell.get_text(" ", strip=True)) for cell in tr.find_all(["th", "td"])]
                if cells:
                    rows.append("| " + " | ".join(cells) + " |")
            return "\n\n" + "\n".join(rows) + "\n\n"
        if name == "li":
            inner = self._walk_children(node).strip()
            return f"\n- {inner}\n"
        if name == "br":
            return "  \n"
        if name == "hr":
            return "\n\n---\n\n"
        inner = self._walk_children(node)
        if name in BLOCK_TAGS and name not in INLINE_TAGS:
            return "\n\n" + inner.strip() + "\n\n"
        return inner

    def _walk_children(self, node: Tag) -> str:
        return "".join(self._walk(child) for child in node.children)

    def _inline(self, node: Tag) -> str:
        parts = []
        for child in node.children:
            if isinstance(child, NavigableString):
                parts.append(re.sub(r"\s+", " ", str(child)))
            elif isinstance(child, Tag) and child.name.lower() not in SKIP_TAGS:
                if child.name.lower() in ("code",):
                    parts.append(self._walk(child))
                else:
                    parts.append(self._inline(child) if child.name.lower() in INLINE_TAGS or child.name.lower() == "a" else self._walk(child))
        return "".join(parts)

    @staticmethod
    def _skip_class(node: Tag) -> bool:
        classes = " ".join(node.get("class") or []).lower()
        if not classes:
            return False
        return any(part in classes for part in SKIP_CLASS_PARTS)


def normalize_markdown(text: str) -> str:
    lines = text.split("\n")
    output: list[str] = []
    in_code = False
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("```"):
            in_code = not in_code
            output.append(stripped)
            continue
        if in_code:
            output.append(line.rstrip())
        else:
            line = re.sub(r"[ \t]+", " ", line).rstrip()
            output.append(line)
    text = "\n".join(output)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def extract_mdn(html: str, url: str) -> tuple[str, str]:
    soup = BeautifulSoup(html, "html.parser")
    root = soup.find("main")
    if not root:
        raise ValueError("no <main>")
    h1 = root.find("h1") or soup.find("h1")
    title = h1.get_text(" ", strip=True) if h1 else (soup.title.string.strip() if soup.title else "MDN")
    body = root.find("div", class_="layout__body") or root
    return title, MarkdownConverter(url).convert(body)


def extract_python_docs(html: str, url: str) -> tuple[str, str]:
    soup = BeautifulSoup(html, "html.parser")
    root = soup.select_one("div.body") or soup.find("article") or soup.find("main")
    if not root:
        raise ValueError("no docs body")
    h1 = root.find("h1")
    title = h1.get_text(" ", strip=True) if h1 else (soup.title.string.strip() if soup.title else "Python docs")
    return title, MarkdownConverter(url).convert(root)


def split_sections(markdown: str, page_title: str) -> list[tuple[str, str]]:
    """Split serialized Markdown at top-level ``## `` headings (fence aware)."""
    sections: list[tuple[str, str]] = []
    current_title: str | None = None
    current_lines: list[str] = []
    in_fence = False

    def flush() -> None:
        nonlocal current_title, current_lines
        body = "\n".join(current_lines).strip()
        title = current_title if current_title is not None else page_title
        if body:
            sections.append((title, body))
        current_title, current_lines = None, []

    for line in markdown.split("\n"):
        if line.strip().startswith("```"):
            in_fence = not in_fence
        if not in_fence and line.startswith("## "):
            flush()
            current_title = clean_inline_markdown(line[3:].strip())
            current_lines = [line]
        else:
            current_lines.append(line)
    flush()
    return sections


def clean_inline_markdown(text: str) -> str:
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    text = re.sub(r"[`*_]", "", text)
    return re.sub(r"\s+", " ", text).strip()


def tutorial_instruction(topic: str, page_title: str, section_title: str, lang: str) -> str:
    name = TOPIC_NAMES.get(topic, TOPIC_NAMES["other"]).get(lang, topic)
    page_title = re.sub(r"\s*¶\s*", "", page_title).strip()
    section_title = re.sub(r"\s*¶\s*", "", section_title).strip()
    if lang == "zh":
        return f"请写一篇面向初学者的 {name} 教程，讲解《{page_title}》中的“{section_title}”，并附上示例代码。"
    if lang == "ja":
        return f"「{page_title}」の「{section_title}」について、初心者向けの {name} チュートリアルをコード例付きで書いてください。"
    return f"Write a beginner-friendly {name} tutorial explaining \"{section_title}\" from \"{page_title}\". Include example code where useful."


# ---------------------------------------------------------------------------
# Difficulty helpers
# ---------------------------------------------------------------------------
def doc_length_rank(output: str) -> int:
    total = len(output)
    if total <= 2200:
        return 0
    if total <= 4500:
        return 1
    if total <= 8000:
        return 2
    return 3


def code_rank(source: str, total: int) -> int:
    """Difficulty proxy for code instructions, calibrated per source."""
    if source == "codealpaca":
        cuts = (350, 800, 1600)
    elif source == "amenokaku":
        cuts = (500, 1000, 2500)
    else:  # general Chinese instructions
        cuts = (400, 800, 1500)
    if total <= cuts[0]:
        return 0
    if total <= cuts[1]:
        return 1
    if total <= cuts[2]:
        return 2
    return 3


# Caps applied per source for basic/medium/most tiers (tutorials are never
# capped); coder takes everything. This keeps the lower tiers small enough for
# tiny models while keeping the coder tier "complete/all".
TIER_CAPS = {
    "basic": {"codealpaca": 1500, "amenokaku": 600, "alpaca_zh": 1000},
    "medium": {"codealpaca": 5000, "amenokaku": 1200, "alpaca_zh": 1500},
    "most": {"codealpaca": 15000, "amenokaku": 3000, "alpaca_zh": 3000},
    "coder": None,
}


def rank_to_difficulty(rank: int) -> str:
    return ["basic", "medium", "advanced", "expert"][max(0, min(3, rank))]


def detect_topic(instruction: str, output: str) -> str:
    text = instruction + "\n" + output
    lower = instruction.lower()
    if re.search(r"<\s*(!doctype|html|head|body|div|p|h[1-6]|ul|ol|li|a|img|table|form|section|article|span|script)\b", text, re.I):
        return "html"
    if re.search(r"\b(select|insert\s+into|update\s+\w+\s+set|delete\s+from|create\s+table|alter\s+table|group\s+by|order\s+by)\b", text, re.I) and re.search(r"\b(from|where|table)\b", text, re.I):
        return "sql"
    if re.search(r"(^|[^a-zA-Z])(def |class \w+\(|import |from \w+ import|print\(|self\.|lambda |elif |__name__)", text):
        return "python"
    if re.search(r"\b(function\s*\w*\s*\(|const |let |var |=>|console\.log|document\.|window\.|addEventListener)\b", text):
        return "javascript"
    if re.search(r"(^|\n)\s*(body|html|\.\w+|#\w+|\w+)\s*\{[^}]*:[^}]*\}", text) or "css" in lower:
        return "css"
    if "python" in lower or "pandas" in lower or "numpy" in lower:
        return "python"
    if "javascript" in lower or "node.js" in lower or "react" in lower:
        return "javascript"
    if "html" in lower:
        return "html"
    if "sql" in lower:
        return "sql"
    if "css" in lower:
        return "css"
    return "other"


# ---------------------------------------------------------------------------
# Source loaders
# ---------------------------------------------------------------------------
def load_codealpaca(path: Path) -> list[dict]:
    rows = json.loads(path.read_text(encoding="utf-8"))
    return [row for row in rows if (row.get("instruction") or "").strip() and (row.get("output") or "").strip()]


def load_magicoder(path: Path, cap: int, full: bool, seed: int) -> tuple[list[dict], int]:
    """Stream JSONL with deterministic reservoir sampling."""
    rng = random.Random(seed)
    sample: list[dict] = []
    total = 0
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            problem = (row.get("problem") or "").strip()
            solution = (row.get("solution") or "").strip()
            if not problem or not solution:
                continue
            item = {
                "instruction": problem,
                "input": "",
                "output": solution,
                "code_lang": row.get("lang") or "",
            }
            if full or len(sample) < cap:
                sample.append(item)
            else:
                index = rng.randrange(total + 1)
                if index < cap:
                    sample[index] = item
            total += 1
    return sample, total


def load_amenokaku(path: Path) -> tuple[list[dict], int]:
    rows = json.loads(path.read_text(encoding="utf-8"))
    allowed = {"mit", "apache-2.0", "the unliscence", "unlicense"}
    kept = []
    for row in rows:
        license_name = (row.get("liscence") or "").strip().lower()
        if license_name not in allowed:
            continue
        if not (row.get("instruction") or "").strip() or not (row.get("output") or "").strip():
            continue
        kept.append(row)
    return kept, len(rows)


# ---------------------------------------------------------------------------
# Dataset building
# ---------------------------------------------------------------------------
def build_docs(offline: bool) -> tuple[list[dict], list[dict], list[dict]]:
    jobs: list[dict] = []
    # MDN JS/HTML/CSS
    for topic, config in MDN_SECTIONS.items():
        for lang in ("en", "zh", "ja"):
            for slug, page_rank in config["pages"]:
                url = MDN_BASE.format(locale=MDN_LOCALES[lang], path=config["path"], slug=slug)
                cache = DOCS_RAW / "mdn" / lang / topic / f"{slug}.html"
                jobs.append({"source": "mdn", "topic": topic, "lang": lang, "slug": slug, "url": url,
                             "cache": cache, "page_rank": page_rank, "license": config["license"],
                             "extractor": "mdn"})
    # Python docs
    for lang in ("en", "zh", "ja"):
        for slug, page_rank in PYTHON_PAGES:
            url = PYTHON_BASE[lang].format(slug=slug)
            cache = DOCS_RAW / "python" / lang / f"{slug}.html"
            jobs.append({"source": "python-docs", "topic": "python", "lang": lang, "slug": slug, "url": url,
                         "cache": cache, "page_rank": page_rank, "license": PYTHON_LICENSE,
                         "extractor": "python"})

    def download(job: dict) -> None:
        if offline and not job["cache"].exists():
            return
        fetch_cached(job["url"], job["cache"])

    if not offline:
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(download, jobs))

    rows: list[dict] = []
    page_report: list[dict] = []
    for job in jobs:
        if not job["cache"].exists():
            page_report.append({"url": job["url"], "topic": job["topic"], "lang": job["lang"],
                                "status": "missing", "sections": 0})
            continue
        try:
            html = job["cache"].read_text(encoding="utf-8", errors="replace")
            if job["extractor"] == "mdn":
                page_title, markdown = extract_mdn(html, job["url"])
            else:
                page_title, markdown = extract_python_docs(html, job["url"])
        except Exception as error:  # noqa: BLE001
            page_report.append({"url": job["url"], "topic": job["topic"], "lang": job["lang"],
                                "status": f"extract-error: {error}", "sections": 0})
            continue
        section_count = 0
        for section_index, (section_title, section_body) in enumerate(split_sections(markdown, page_title)):
            if section_title.strip().lower() in SKIP_SECTION_TITLES:
                continue
            if len(section_body) < 260:
                continue
            instruction = tutorial_instruction(job["topic"], page_title, section_title, job["lang"])
            rank = max(job["page_rank"], doc_length_rank(section_body))
            rows.append({
                "id": f"tutorial:{job['source']}:{job['topic']}:{job['lang']}:{job['slug']}:{section_index}",
                "source": job["source"],
                "source_url": job["url"],
                "license": job["license"],
                "lang": job["lang"],
                "topic": job["topic"],
                "category": "tutorial",
                "instruction": instruction,
                "input": "",
                "output": section_body,
                "difficulty": rank_to_difficulty(rank),
                "rank": rank,
                "page_title": page_title,
                "section_title": section_title,
            })
            section_count += 1
        page_report.append({"url": job["url"], "topic": job["topic"], "lang": job["lang"],
                            "status": "ok", "sections": section_count, "title": page_title})
    return rows, page_report, []


def make_code_row(source: str, index: int, instruction: str, inp: str, output: str, lang: str,
                  topic: str, rank: int, license_name: str, url: str, **extra) -> dict:
    row = {
        "id": f"code:{source}:{index}",
        "source": source,
        "source_url": url,
        "license": license_name,
        "lang": lang,
        "topic": topic,
        "category": "code_instruction",
        "instruction": instruction.strip(),
        "input": (inp or "").strip(),
        "output": output.strip(),
        "difficulty": rank_to_difficulty(rank),
        "rank": rank,
    }
    row.update(extra)
    return row


def build_sources(args) -> tuple[list[dict], dict]:
    rows: list[dict] = []
    stats: dict = {}

    # ---- CodeAlpaca ----
    config = SOURCES["codealpaca"]
    path = RAW_DIR / config["file"]
    if args.offline and not path.exists():
        print("[warn] CodeAlpaca missing (offline)", flush=True)
    else:
        data = fetch_cached(config["url"], path)
        if data is None:
            data = None
        if path.exists() and path.stat().st_size > 0:
            records = load_codealpaca(path)
            rng = random.Random(SEED + 1)
            selected = records if len(records) <= config["cap"] else rng.sample(records, config["cap"])
            for index, record in enumerate(selected):
                topic = detect_topic(record.get("instruction", ""), record.get("output", ""))
                row_chars = len(record.get("instruction", "")) + len(record.get("input", "")) + len(record.get("output", ""))
                rank = code_rank("codealpaca", row_chars)
                rows.append(make_code_row("codealpaca", index, record.get("instruction", ""), record.get("input", ""),
                                          record.get("output", ""), "en", topic, rank, config["license"],
                                          config["page"]))
            stats["codealpaca"] = {"available": len(records), "used": len(selected)}
    # ---- Magicoder (coder only) ----
    config = SOURCES["magicoder"]
    path = RAW_DIR / config["file"]
    if getattr(args, "no_magicoder", False):
        print("[warn] Magicoder skipped (--no-magicoder)", flush=True)
    elif not path.exists() and not args.full_coder:
        print("[warn] Magicoder not cached; skipped (place data/raw/magicoder_oss_instruct.jsonl or pass --full-coder to download). "
              "Coder tier remains complete over all other sources.", flush=True)
    elif args.offline and not path.exists():
        print("[warn] Magicoder missing (offline)", flush=True)
    elif path.exists() or not args.offline:
        if not args.offline:
            fetch_cached(config["url"], path, timeout=600)
        if path.exists() and path.stat().st_size > 0:
            records, total = load_magicoder(path, config["cap"], args.full_coder, SEED + 2)
            for index, record in enumerate(records):
                lang_code = record.get("code_lang", "")
                topic = detect_topic(record["instruction"], record["output"])
                rank = 3  # Magicoder is coder-tier only
                rows.append(make_code_row("magicoder", index, record["instruction"], "", record["output"],
                                          "en", topic, rank, config["license"], config["page"],
                                          code_lang=lang_code))
            stats["magicoder"] = {"available": total, "used": len(records)}
    # ---- Amenokaku (ja) ----
    config = SOURCES["amenokaku"]
    path = RAW_DIR / config["file"]
    if args.offline and not path.exists():
        print("[warn] Amenokaku missing (offline)", flush=True)
    else:
        if not args.offline:
            fetch_cached(config["url"], path, timeout=180)
        if path.exists() and path.stat().st_size > 0:
            records, total = load_amenokaku(path)
            rng = random.Random(SEED + 3)
            selected = records if len(records) <= config["cap"] else rng.sample(records, config["cap"])
            for index, record in enumerate(selected):
                topic = detect_topic(record.get("instruction", ""), record.get("output", ""))
                if topic == "other":
                    source_hint = (record.get("source") or "").lower()
                    topic = "sql" if "sql" in source_hint else ("python" if any(k in source_hint for k in ("python", "pandas", "numpy", "polars", "jax", "julia", "nlp", "gasyori", "tidyverse")) else "other")
                row_chars = len(record.get("instruction", "")) + len(record.get("input", "")) + len(record.get("output", ""))
                rank = code_rank("amenokaku", row_chars)
                rows.append(make_code_row("amenokaku", index, record.get("instruction", ""), record.get("input", ""),
                                          record.get("output", ""), "ja", topic, rank,
                                          f"per-row: {record.get('liscence', '')} / dataset: mixed (MIT+Apache-2.0+Unlicense rows only)",
                                          config["page"], ja_source=record.get("source"), ja_task=record.get("task")))
            stats["amenokaku"] = {"available_input_rows": total, "permissive_available": len(records), "used": len(selected)}
    # ---- Existing alpaca-zh ----
    config = SOURCES["alpaca_zh"]
    path = config["local"]
    if path.exists():
        records = json.loads(path.read_text(encoding="utf-8"))
        records = [r for r in records if (r.get("instruction") or "").strip() and (r.get("output") or "").strip()]
        rng = random.Random(SEED + 4)
        selected = records if len(records) <= config["cap"] else rng.sample(records, config["cap"])
        for index, record in enumerate(selected):
            row_chars = len(record.get("instruction", "")) + len(record.get("input", "")) + len(record.get("output", ""))
            rank = code_rank("alpaca_zh", row_chars)
            row = make_code_row("alpaca_zh", index, record.get("instruction", ""), record.get("input", ""),
                                record.get("output", ""), "zh", "general", rank, config["license"],
                                config["page"])
            row["category"] = "general"
            rows.append(row)
        stats["alpaca_zh"] = {"available": len(records), "used": len(selected)}
    else:
        print(f"[warn] missing local {path}", flush=True)
    return rows, stats


def write_jsonl(path: Path, rows: list[dict]) -> dict:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    return {"file": path.name, "bytes": path.stat().st_size, "rows": len(rows), "sha256": sha256_file(path)}


def count_by(rows: list[dict], key: str) -> dict:
    counts: dict[str, int] = {}
    for row in rows:
        value = str(row.get(key, ""))
        counts[value] = counts.get(value, 0) + 1
    return dict(sorted(counts.items(), key=lambda item: (-item[1], item[0])))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offline", action="store_true", help="use cached HTML / raw files only; do not download")
    parser.add_argument("--full-coder", action="store_true", help="include all 75k Magicoder rows instead of the 8k sample")
    parser.add_argument("--skip-docs", action="store_true")
    parser.add_argument("--skip-sources", action="store_true")
    parser.add_argument("--no-magicoder", action="store_true", help="skip Magicoder (coder tier then lacks the 75k OSS-instruct source)")
    parser.add_argument("--out-dir", default=str(OUT_DIR))
    args = parser.parse_args()
    started = time.time()
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    doc_rows: list[dict] = []
    page_report: list[dict] = []
    if not args.skip_docs:
        print("[docs] fetching/caching Python docs + MDN tutorials (en/zh/ja)...", flush=True)
        doc_rows, page_report, _ = build_docs(args.offline)
        print(f"[docs] {len(doc_rows)} tutorial sections from {sum(1 for p in page_report if p['status'] == 'ok')}/{len(page_report)} pages", flush=True)

    source_rows: list[dict] = []
    source_stats: dict = {}
    if not args.skip_sources:
        print("[sources] loading code instruction datasets...", flush=True)
        source_rows, source_stats = build_sources(args)
        print(f"[sources] {len(source_rows)} rows; {source_stats}", flush=True)

    rows = doc_rows + source_rows
    # Deduplicate identical instruction+output pairs.
    seen: set[str] = set()
    unique: list[dict] = []
    for row in rows:
        key = hashlib.sha1((row["instruction"] + "\x00" + row["output"]).encode("utf-8")).hexdigest()
        if key in seen:
            continue
        seen.add(key)
        unique.append(row)
    rows = unique
    print(f"[build] {len(rows)} unique rows", flush=True)

    # Tier outputs (cumulative)
    rng = random.Random(SEED)
    tier_reports: dict = {}
    for tier_name, tier_rank in TIERS:
        eligible = [row for row in rows if row["rank"] <= tier_rank]
        caps = TIER_CAPS.get(tier_name)
        if caps:
            selected = []
            for source_name in sorted({row["source"] for row in eligible}):
                group = [row for row in eligible if row["source"] == source_name]
                cap = caps.get(source_name)
                if cap is not None and len(group) > cap:
                    group = random.Random(SEED + 200 + tier_rank).sample(group, cap)
                selected.extend(group)
        else:
            selected = eligible
        random.Random(SEED + 100).shuffle(selected)
        report = write_jsonl(out_dir / f"xring2-{tier_name}.jsonl", selected)
        report["by_language"] = count_by(selected, "lang")
        report["by_topic"] = count_by(selected, "topic")
        report["by_difficulty"] = count_by(selected, "difficulty")
        report["by_source"] = count_by(selected, "source")
        report["by_category"] = count_by(selected, "category")
        report["mean_chars"] = round(sum(len(r["instruction"]) + len(r["output"]) for r in selected) / max(1, len(selected)), 1)
        tier_reports[tier_name] = report
        print(f"[tier] {tier_name}: {len(selected)} rows -> {report['file']} ({report['bytes']/1e6:.1f} MB)", flush=True)

    manifest = {
        "name": "xring2",
        "built_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "builder": "model/xring2/build_dataset.py",
        "seed": SEED,
        "full_coder": args.full_coder,
        "tier_semantics": {
            "basic": "0.5b: page_rank 0 tutorial sections <=2200 chars, very short code/general rows (sampled caps: CodeAlpaca 1.5k, Amenokaku 0.6k, alpaca-zh 1k)",
            "medium": "0.8b: rank<=1 (adds medium tutorial pages/sections), caps CodeAlpaca 5k, Amenokaku 1.2k, alpaca-zh 1.5k",
            "most": "1b: rank<=2 (all tutorial pages, longer sections up to 8k), caps CodeAlpaca 15k, Amenokaku 3k, alpaca-zh 3k; no Magicoder/expert rows",
            "coder": "complete/all: rank<=3, every selected row (all tutorials incl. >8k-char sections, all CodeAlpaca, all permissive Amenokaku, all sampled alpaca-zh, Magicoder if present)",
            "note": "Tiers are eligibility+cap filters over the same pooled corpus, not strict row supersets; every higher tier includes the same kinds of lower-tier rows.",
        },
        "docs": {
            "pages": page_report,
            "pages_ok": sum(1 for p in page_report if p["status"] == "ok"),
            "pages_missing": sum(1 for p in page_report if p["status"] != "ok"),
            "sources": {
                "python-docs": {"url": "https://docs.python.org/3/tutorial/", "license": PYTHON_LICENSE,
                                "languages": ["en", "zh", "ja"]},
                "mdn": {"url": "https://developer.mozilla.org/en-US/docs/", "license": "CC-BY-SA-2.5",
                        "languages": ["en", "zh", "ja"], "pages": ["JavaScript Guide", "Structuring content with HTML", "CSS styling basics"]},
            },
        },
        "sources": {},
        "tiers": tier_reports,
        "notes": [
            "Tutorial answers are converted Markdown of the referenced documentation sections; they are not model-generated.",
            "Magicoder rows are coder-tier only and reservoir-sampled to 8,000 by default (--full-coder includes all).",
            "Amenokaku rows are restricted to rows whose per-row 'liscence' is MIT, Apache-2.0, or The Unliscence; custom-licensed rows excluded.",
            "CC-BY-4.0 / CC-BY-SA-2.5 sources require attribution (and share-alike for MDN-derived material) if the dataset is redistributed.",
            "Caps: CodeAlpaca 20k (all), Magicoder 8k (or all with --full-coder), Amenokaku 4k, alpaca-zh 4k. Docs are not capped.",
        ],
        "elapsed_seconds": round(time.time() - started, 1),
    }
    for name, config in SOURCES.items():
        entry = {"repo": config.get("repo"), "page": config["page"], "license": config["license"],
                 "license_url": config["license_url"], "note": config["note"]}
        if config.get("file"):
            raw_path = RAW_DIR / config["file"]
            if raw_path.exists():
                entry["raw_file"] = config["file"]
                entry["raw_bytes"] = raw_path.stat().st_size
                entry["raw_sha256"] = sha256_file(raw_path)
        elif config.get("local"):
            entry["local_file"] = "data/alpaca_gpt4_data_zh.json"
        entry["stats"] = source_stats.get(name, {})
        manifest["sources"][name] = entry
    (out_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[done] manifest -> {out_dir / 'manifest.json'} ({manifest['elapsed_seconds']}s)", flush=True)
    print(json.dumps({tier: {"rows": tier_reports[tier]["rows"], "by_language": tier_reports[tier]["by_language"], "by_topic": tier_reports[tier]["by_topic"]} for tier, _ in TIERS}, ensure_ascii=False, indent=1), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
