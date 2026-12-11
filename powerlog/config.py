"""設定の読み込み（config.toml + 環境変数 / .env）。"""

from __future__ import annotations

import os
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from .specs import KIND_LABELS, Brand

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG = ROOT / "config.toml"
DEFAULT_DATA = ROOT / "data"

_SLUG = re.compile(r"^[a-z0-9][a-z0-9-]*$")
_OVERRIDE_KEYS = {"name": str, "capacity_wh": int, "output_w": int, "lfp": bool, "kind": str, "brand": str, "exclude": bool}


class ConfigError(Exception):
    pass


@dataclass(frozen=True)
class Discovery:
    queries: tuple[str, ...] = ()
    price_from: int | None = None
    price_to: int | None = None
    exclude_words: tuple[str, ...] = ()
    genre_category_id: str | None = None


@dataclass(frozen=True)
class Segment:
    """ランキングの絞り込み（容量帯・電池の種類・出力）。"""

    slug: str
    name: str
    nav: str = ""
    description: str = ""
    min_wh: int | None = None
    max_wh: int | None = None
    lfp: bool | None = None
    min_output_w: int | None = None

    def contains(self, spec: dict) -> bool:
        wh = spec.get("capacity_wh")
        if not wh:
            return False
        if self.min_wh is not None and wh < self.min_wh:
            return False
        if self.max_wh is not None and wh > self.max_wh:
            return False
        if self.lfp is not None and bool(spec.get("lfp")) != self.lfp:
            return False
        if self.min_output_w is not None and (spec.get("output_w") or 0) < self.min_output_w:
            return False
        return True


@dataclass
class Settings:
    site_name: str
    tagline: str
    site_url: str
    operator: str
    contact_url: str
    discovery: Discovery
    segments: list[Segment] = field(default_factory=list)
    brands: list[Brand] = field(default_factory=list)
    overrides: dict[str, dict] = field(default_factory=dict)
    max_products: int = 400
    new_products_per_run: int = 60
    request_interval: float = 1.1
    offers_per_query: int = 30
    discover_results: int = 50
    index_min_days: int = 7
    retire_after_missing_days: int = 30
    # ここから下は秘密の値（環境変数から読む）
    yahoo_app_id: str = ""
    vc_sid: str = ""
    vc_pid: str = ""
    rakuten_affiliate_id: str = ""
    amazon_tag: str = ""
    google_site_verification: str = ""
    extra_head_html: str = ""

    def segment(self, slug: str) -> Segment | None:
        return next((s for s in self.segments if s.slug == slug), None)

    def brand(self, slug: str) -> Brand | None:
        return next((b for b in self.brands if b.slug == slug), None)

    def excluded(self, jan: str) -> bool:
        return bool(self.overrides.get(jan, {}).get("exclude"))


def read_dotenv(path: Path) -> dict[str, str]:
    """KEY=VALUE 形式の .env を読む（ローカル実行用）。"""
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    for raw in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        values[key.strip()] = value
    return values


def normalize_site_url(url: str) -> str:
    url = (url or "").strip()
    if not url:
        return "http://localhost:8000/"
    if not re.match(r"^https?://", url):
        raise ConfigError(f"サイトURLは http:// か https:// で始めてください: {url}")
    return url if url.endswith("/") else url + "/"


def _int_or_none(value, where: str) -> int | None:
    if value is None or value == "":
        return None
    if not isinstance(value, int) or isinstance(value, bool):
        raise ConfigError(f"{where} には数字を書いてください（{value!r} は使えません）")
    return value


def _slug(value, label: str, seen: set[str]) -> str:
    slug = str(value or "")
    if not _SLUG.match(slug):
        raise ConfigError(f"{label}の slug は半角英小文字・数字・ハイフンで書いてください: {slug!r}")
    if slug in seen:
        raise ConfigError(f"{label}の slug が重複しています: {slug}")
    seen.add(slug)
    return slug


def _segments(raw: list) -> list[Segment]:
    out, seen = [], set()
    for s in raw:
        slug = _slug(s.get("slug"), "ランキング（[[segments]]）", seen)
        where = f"[[segments]] {slug}"
        lfp = s.get("lfp")
        if lfp is not None and not isinstance(lfp, bool):
            raise ConfigError(f"{where}: lfp は true か false で書いてください")
        seg = Segment(
            slug=slug,
            name=str(s.get("name") or slug),
            nav=str(s.get("nav") or ""),
            description=str(s.get("description", "")),
            min_wh=_int_or_none(s.get("min_wh"), f"{where} の min_wh"),
            max_wh=_int_or_none(s.get("max_wh"), f"{where} の max_wh"),
            lfp=lfp,
            min_output_w=_int_or_none(s.get("min_output_w"), f"{where} の min_output_w"),
        )
        if seg.min_wh is not None and seg.max_wh is not None and seg.min_wh > seg.max_wh:
            raise ConfigError(f"{where}: min_wh が max_wh より大きくなっています")
        out.append(seg)
    return out


def _brands(raw: list) -> list[Brand]:
    out, seen = [], set()
    for b in raw:
        slug = _slug(b.get("slug"), "メーカー（[[brands]]）", seen)
        name = str(b.get("name") or slug)
        aliases = tuple(str(a) for a in b.get("aliases", []) if str(a).strip()) or (name,)
        out.append(Brand(slug=slug, name=name, aliases=aliases))
    return out


def _overrides(raw: dict, brands: list[Brand]) -> dict[str, dict]:
    out = {}
    brand_slugs = {b.slug for b in brands}
    for jan, values in raw.items():
        where = f'[products."{jan}"]'
        if not (str(jan).isdigit() and len(str(jan)) in (8, 13)):
            raise ConfigError(f"{where}: JANコード（8桁か13桁の数字）を書いてください")
        if not isinstance(values, dict):
            raise ConfigError(f"{where}: 項目 = 値 の形で書いてください")
        clean = {}
        for key, value in values.items():
            kind = _OVERRIDE_KEYS.get(key)
            if kind is None:
                raise ConfigError(f"{where}: 使える項目は {', '.join(_OVERRIDE_KEYS)} です（{key} は使えません）")
            if kind is int and (not isinstance(value, int) or isinstance(value, bool)):
                raise ConfigError(f"{where}: {key} には数字を書いてください")
            if kind is bool and not isinstance(value, bool):
                raise ConfigError(f"{where}: {key} は true か false で書いてください")
            if kind is str and not isinstance(value, str):
                raise ConfigError(f"{where}: {key} は \"文字\" で書いてください")
            if key == "kind" and value not in ("", *KIND_LABELS):
                raise ConfigError(f"{where}: kind は \"\"（単品）か {', '.join(KIND_LABELS)} のどれかです")
            if key == "brand" and value and value not in brand_slugs:
                raise ConfigError(f"{where}: brand の {value!r} は [[brands]] にありません")
            clean[key] = value
        out[str(jan)] = clean
    return out


def load_settings(config_path: Path | None = None, env: dict[str, str] | None = None) -> Settings:
    config_path = config_path or DEFAULT_CONFIG
    if env is None:
        env = {**read_dotenv(ROOT / ".env"), **os.environ}
    try:
        raw = tomllib.loads(config_path.read_text(encoding="utf-8"))
    except FileNotFoundError as e:
        raise ConfigError(f"設定ファイルが見つかりません: {config_path}") from e
    except tomllib.TOMLDecodeError as e:
        raise ConfigError(f"設定ファイルの書き方に誤りがあります: {e}") from e

    site = raw.get("site", {})
    tracking = raw.get("tracking", {})
    disc = raw.get("discovery", {})
    genre = disc.get("genre_category_id")
    discovery = Discovery(
        queries=tuple(str(q) for q in disc.get("queries", [])),
        price_from=_int_or_none(disc.get("price_from"), "[discovery] の price_from"),
        price_to=_int_or_none(disc.get("price_to"), "[discovery] の price_to"),
        exclude_words=tuple(str(w) for w in disc.get("exclude_words", [])),
        genre_category_id=str(genre) if genre not in (None, "") else None,
    )
    if not discovery.queries:
        raise ConfigError("[discovery] の queries（商品を探す検索語）を1つ以上書いてください")
    brands = _brands(raw.get("brands", []))

    return Settings(
        site_name=str(site.get("name", "ポータブル電源 Wh単価ログ")),
        tagline=str(site.get("tagline", "")),
        site_url=normalize_site_url(env.get("SITE_URL") or site.get("url", "")),
        operator=str(site.get("operator", "")),
        contact_url=str(site.get("contact_url", "")),
        discovery=discovery,
        segments=_segments(raw.get("segments", [])),
        brands=brands,
        overrides=_overrides(raw.get("products", {}), brands),
        max_products=int(tracking.get("max_products", 400)),
        new_products_per_run=int(tracking.get("new_products_per_run", 60)),
        request_interval=float(tracking.get("request_interval_sec", 1.1)),
        offers_per_query=int(tracking.get("offers_per_query", 30)),
        discover_results=int(tracking.get("discover_results", 50)),
        index_min_days=int(tracking.get("index_min_days", 7)),
        retire_after_missing_days=int(tracking.get("retire_after_missing_days", 30)),
        yahoo_app_id=env.get("YAHOO_APP_ID", "").strip(),
        vc_sid=env.get("VC_SID", "").strip(),
        vc_pid=env.get("VC_PID", "").strip(),
        rakuten_affiliate_id=env.get("RAKUTEN_AFFILIATE_ID", "").strip(),
        amazon_tag=env.get("AMAZON_TAG", "").strip(),
        google_site_verification=env.get("GOOGLE_SITE_VERIFICATION", "").strip(),
        extra_head_html=env.get("EXTRA_HEAD_HTML", ""),
    )
