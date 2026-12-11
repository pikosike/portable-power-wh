"""書き出したサイトの検査: 壊れた内部リンク、見出し・タイトル、XML・構造化データの書式。"""

from __future__ import annotations

import json
import posixpath
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit


class _PageParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.urls: list[str] = []
        self.h1 = 0
        self.titles = 0
        self.ld: list[str] = []
        self._in_ld = False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in ("a", "link") and a.get("href"):
            self.urls.append(a["href"])
        if tag in ("script", "img") and a.get("src"):
            self.urls.append(a["src"])
        if tag == "h1":
            self.h1 += 1
        if tag == "title":
            self.titles += 1
        if tag == "script" and a.get("type") == "application/ld+json":
            self._in_ld = True
            self.ld.append("")

    def handle_endtag(self, tag):
        if tag == "script":
            self._in_ld = False

    def handle_data(self, data):
        if self._in_ld:
            self.ld[-1] += data


def _target_exists(root: Path, page: Path, url: str) -> bool:
    parts = urlsplit(url)
    if parts.scheme or parts.netloc or url.startswith("#"):
        return True
    path = unquote(parts.path)
    if not path:
        return True
    base = page.parent.relative_to(root).as_posix()
    joined = posixpath.normpath(posixpath.join(base, path))
    if joined.startswith(".."):
        return False
    target = root / joined
    if path.endswith("/") or target.is_dir():
        target = target / "index.html"
    return target.is_file()


def check_site(root: Path) -> list[str]:
    root = Path(root)
    problems: list[str] = []
    html_files = sorted(root.rglob("*.html"))
    if not html_files:
        return [f"{root} にHTMLがありません"]
    for page in html_files:
        rel = page.relative_to(root).as_posix()
        p = _PageParser()
        p.feed(page.read_text(encoding="utf-8"))
        if p.titles != 1:
            problems.append(f"{rel}: <title> が{p.titles}個あります")
        if p.h1 != 1:
            problems.append(f"{rel}: <h1> が{p.h1}個あります")
        for url in p.urls:
            if not _target_exists(root, page, url):
                problems.append(f"{rel}: リンク切れ {url}")
        for block in p.ld:
            try:
                json.loads(block.replace("<\\/", "</"))
            except json.JSONDecodeError as e:
                problems.append(f"{rel}: 構造化データ(JSON-LD)の書式エラー {e}")
    for name in ("sitemap.xml", "feed.xml"):
        path = root / name
        if not path.is_file():
            problems.append(f"{name} がありません")
            continue
        try:
            ET.parse(path)
        except ET.ParseError as e:
            problems.append(f"{name}: XMLの書式エラー {e}")
    return problems
