"""各ページのHTMLを組み立てる。"""

from __future__ import annotations

import json
import posixpath
from dataclasses import dataclass
from datetime import date, datetime
from html import escape as esc

from ..affiliate import amazon_search, rakuten_search, yahoo_item
from ..config import Segment, Settings
from ..ranking import Entry, Market, Ranking, wh_price, wh_price_text
from ..specs import KIND_LABELS, watt_text, wh_text
from ..stats import DROP_MIN_PCT, DROP_MIN_YEN, Stats, summary_sentences
from ..textutil import jp_date, pct_signed, search_keyword, yen
from ..yahoo import SHIPPING_CONDITIONAL, SHIPPING_FREE
from .chart import price_chart, sparkline

# Yahoo!デベロッパーネットワークのクレジット表示（改変禁止・ページ下部に置く）
# https://developer.yahoo.co.jp/attribution/
YAHOO_CREDIT = (
    "<!-- Begin Yahoo! JAPAN Web Services Attribution Snippet -->\n"
    '<span style="margin:15px 15px 15px 15px"><a href="https://developer.yahoo.co.jp/sitemap/">'
    "Web Services by Yahoo! JAPAN</a></span>\n"
    "<!-- End Yahoo! JAPAN Web Services Attribution Snippet -->"
)

SPONSORED = 'target="_blank" rel="sponsored noopener"'
RANK_LIMIT_ALL = 100
RANK_LIMIT_SEGMENT = 50
PRICE_NOTE = "価格はYahoo!ショッピングで見つかった最安値（税込・新品）で、送料・ポイント・クーポンは含みません。ほかの通販サイトのほうが安いこともあります。"


class Linker:
    """ページの場所からの相対リンクを作る（どの公開URL・ローカルでも壊れない）。"""

    def __init__(self, page: str, *, site_url: str, pretty: bool = True, absolute: bool = False):
        self.page = page
        self.dir = page.rstrip("/") if page.endswith("/") or page == "" else posixpath.dirname(page)
        self.site_url = site_url
        self.pretty = pretty
        self.absolute = absolute

    def __call__(self, target: str) -> str:
        if self.absolute:
            return self.abs(target)
        is_dir = target == "" or target.endswith("/")
        rel = posixpath.relpath(target.rstrip("/") or ".", self.dir or ".")
        if is_dir:
            tail = "" if self.pretty else "index.html"
            return ("./" if self.pretty else "index.html") if rel == "." else f"{rel}/{tail}"
        return rel

    def abs(self, target: str) -> str:
        return self.site_url + target


@dataclass
class Site:
    settings: Settings
    products: dict[str, dict]
    stats: dict[str, Stats]
    offers: dict[str, list[dict]]
    latest: date | None
    updated_at: datetime
    pretty: bool
    demo: bool
    css_version: str
    market: Market

    @property
    def specs(self) -> dict[str, dict]:
        return self.market.specs

    def linker(self, page: str, absolute: bool = False) -> Linker:
        return Linker(page, site_url=self.settings.site_url, pretty=self.pretty, absolute=absolute)

    def drops(self, jans=None) -> list[str]:
        pool = self.stats if jans is None else jans
        found = [j for j in pool if self.stats[j].is_drop(self.latest)]
        return sorted(found, key=lambda j: (self.stats[j].change_pct, j))

    def new_lows(self) -> list[str]:
        jans = [j for j, s in self.stats.items() if s.new_low and s.is_fresh(self.latest)]
        return sorted(jans, key=lambda j: (self.stats[j].change_pct or 0, j))

    def indexable(self, jan: str) -> bool:
        return not self.demo and self.stats[jan].days >= self.settings.index_min_days

    def ranking_indexable(self, r: Ranking) -> bool:
        return not self.demo and bool(r.entries) and r.stats.days >= self.settings.index_min_days

    def brand_jans(self, slug: str) -> list[str]:
        jans = [j for j in self.stats if self.specs.get(j, {}).get("brand") == slug]
        return sorted(jans, key=lambda j: (not self.stats[j].is_fresh(self.latest), self.wh_value(j) or 1e9, j))

    def brands_in_use(self) -> list[tuple]:
        return [(b, self.brand_jans(b.slug)) for b in self.settings.brands if self.brand_jans(b.slug)]

    def brand_indexable(self, slug: str) -> bool:
        return not self.demo and any(self.indexable(j) for j in self.brand_jans(slug))

    def wh_value(self, jan: str) -> float | None:
        """最新の最安値でのWh単価（容量が分からない・在庫なしなら None）。"""
        spec, s = self.specs.get(jan, {}), self.stats[jan]
        if not spec.get("capacity_wh") or s.current is None:
            return None
        return wh_price(s.current, spec["capacity_wh"])


# ---------------------------------------------------------------------------
# 部品
# ---------------------------------------------------------------------------

def updated_text(site: Site) -> str:
    t = site.updated_at
    return f"{jp_date(t.date(), weekday=True)} {t.hour}:{t.minute:02d}"


def seg_label(seg: Segment) -> str:
    return seg.nav or seg.name


def badge(s: Stats) -> str:
    cls = {"good": " badge-good", "warn": " badge-warn"}.get(s.signal_role, "")
    return f'<span class="badge{cls}"><span aria-hidden="true">{s.signal_icon}</span>{esc(s.signal_label)}</span>'


def delta(s: Stats, prefix: str = "") -> str:
    if s.change is None or s.change_pct is None or not s.available:
        return ""
    if s.change < 0:
        cls, icon = "down", "▼"
    elif s.change > 0:
        cls, icon = "up", "▲"
    else:
        return f'<span class="delta flat">{prefix}変化なし</span>'
    return f'<span class="delta {cls}">{prefix}{icon}{yen(abs(s.change))}（{pct_signed(s.change_pct)}）</span>'


def spec_line(site: Site, jan: str, *, with_value: bool = True) -> str:
    """「1,024Wh・定格1,500W・リン酸鉄・51.2円/Wh」のような短い説明。"""
    spec = site.specs.get(jan, {})
    bits = []
    if spec.get("capacity_wh"):
        bits.append(wh_text(spec["capacity_wh"]))
    if spec.get("output_w"):
        bits.append(f"定格{watt_text(spec['output_w'])}")
    if spec.get("lfp"):
        bits.append("リン酸鉄")
    if spec.get("kind"):
        bits.append(KIND_LABELS[spec["kind"]])
    if with_value and site.stats[jan].available and site.wh_value(jan) is not None:
        bits.append(wh_price_text(site.wh_value(jan)))
    return "・".join(bits)


def product_image(p: dict, size: int) -> str:
    if not p.get("image"):
        return '<span class="noimg"></span>'
    return (
        f'<img src="{esc(p["image"])}" alt="" width="{size}" height="{size}" loading="lazy" '
        f'decoding="async" referrerpolicy="no-referrer">'
    )


def card(site: Site, L: Linker, jan: str, mode: str = "normal") -> str:
    p, s = site.products[jan], site.stats[jan]
    if not s.available:
        price = '<span class="price">在庫なし</span>'
    elif mode == "drop" and s.prev is not None:
        price = f'<span class="price">{yen(s.current)}</span><span class="was">{yen(s.prev)}</span>{delta(s)}'
    else:
        price = f'<span class="price">{yen(s.current)}</span>{delta(s)}'
    spark = sparkline([v for _, v in s.observed[-30:]])
    return (
        f'<li class="card"><a href="{L(f"p/{jan}/")}">{product_image(p, 64)}'
        f'<span class="card-name">{esc(p["name"])}</span>'
        f'<span class="card-spec">{esc(spec_line(site, jan))}</span>'
        f'<span class="card-price">{price}</span>'
        f'<span class="card-foot">{badge(s)}{spark}</span></a></li>'
    )


def cards(site: Site, L: Linker, jans: list[str], mode: str = "normal") -> str:
    return '<ul class="cards">' + "".join(card(site, L, j, mode) for j in jans) + "</ul>"


def crumbs(L: Linker, trail: list[tuple[str, str | None]]) -> str:
    parts = []
    for label, target in trail:
        parts.append(f'<a href="{L(target)}">{esc(label)}</a>' if target is not None else esc(label))
    return '<nav class="crumbs" aria-label="パンくずリスト">' + " › ".join(parts) + "</nav>"


def breadcrumb_ld(L: Linker, trail: list[tuple[str, str]]) -> dict:
    return {
        "@context": "https://schema.org",
        "@type": "BreadcrumbList",
        "itemListElement": [
            {"@type": "ListItem", "position": i + 1, "name": label, "item": L.abs(target)}
            for i, (label, target) in enumerate(trail)
        ],
    }


def _ld_script(obj: dict) -> str:
    text = json.dumps(obj, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    return f'<script type="application/ld+json">{text}</script>'


def _offer_link(site: Site, jan: str, text: str = "ショップで見る") -> str:
    offers = site.offers.get(jan) or []
    if not offers or not site.stats[jan].is_fresh(site.latest):
        return ""
    return f'<a href="{esc(yahoo_item(offers[0]["url"], site.settings))}" {SPONSORED}>{text}</a>'


def stats_list(items: list[tuple[str, str, str]]) -> str:
    return '<dl class="stats">' + "".join(
        f"<div><dt>{esc(k)}</dt><dd>{esc(v)}{f'<small>{esc(sub)}</small>' if sub else ''}</dd></div>"
        for k, v, sub in items
    ) + "</dl>"


def layout(site: Site, L: Linker, *, title: str, description: str, body: str, noindex: bool = False,
           jsonld: list[dict] = (), og_image: str = "", chart: bool = False, current: str | None = None,
           full_title: bool = False) -> str:
    st = site.settings
    page_title = title if full_title else f"{title}｜{st.site_name}"
    head = [
        '<meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width,initial-scale=1">',
        f"<title>{esc(page_title)}</title>",
        f'<meta name="description" content="{esc(description)}">',
        f'<link rel="canonical" href="{esc(L.abs(L.page))}">',
        f'<meta property="og:title" content="{esc(page_title)}">',
        f'<meta property="og:description" content="{esc(description)}">',
        f'<meta property="og:url" content="{esc(L.abs(L.page))}">',
        f'<meta property="og:site_name" content="{esc(st.site_name)}">',
        '<meta property="og:type" content="website">',
        '<meta name="twitter:card" content="summary">',
        '<meta name="color-scheme" content="light dark">',
        f'<link rel="icon" href="{L("assets/favicon.svg")}" type="image/svg+xml">',
        f'<link rel="stylesheet" href="{L("assets/style.css")}?v={site.css_version}">',
        f'<link rel="alternate" type="application/atom+xml" title="{esc(st.site_name)} 値下がり速報" href="{L("feed.xml")}">',
    ]
    if og_image:
        head.append(f'<meta property="og:image" content="{esc(og_image)}">')
    if noindex or site.demo:
        head.append('<meta name="robots" content="noindex,follow">')
    if st.google_site_verification and not site.demo:
        head.append(f'<meta name="google-site-verification" content="{esc(st.google_site_verification)}">')
    head.extend(_ld_script(o) for o in jsonld)
    if st.extra_head_html and not site.demo:
        head.append(st.extra_head_html)

    def nav_link(target: str, label: str, key: str, cls: str = "") -> str:
        mark = ' aria-current="page"' if key == current else ""
        klass = f' class="{cls}"' if cls else ""
        return f'<a{klass} href="{L(target)}"{mark}>{esc(label)}</a>'

    nav = [nav_link("ranking/", "Wh単価ランキング", "ranking", "nav-key")]
    nav += [nav_link(f"ranking/{seg.slug}/", seg_label(seg), f"ranking/{seg.slug}") for seg in st.segments]
    if st.brands:
        nav.append(nav_link("brand/", "メーカー別", "brand"))
    nav.append(nav_link("drops/", "値下がり", "drops"))
    demo = (
        '<p class="demo-banner">これはデモ表示です。価格・ショップ・在庫・型番はすべて架空のデータです（メーカー名が実在でも、その製品や価格は架空です）。</p>'
        if site.demo else ""
    )
    amazon_note = (
        "<p class=\"small muted\">Amazonのアソシエイトとして、当サイトは適格販売により収入を得ています。</p>"
        if st.amazon_tag else ""
    )
    contact = f' <a href="{esc(st.contact_url)}">お問い合わせ</a>' if st.contact_url else ""
    script = f'<script src="{L("assets/chart.js")}?v={site.css_version}" defer></script>' if chart else ""
    year = site.updated_at.year
    return f"""<!doctype html>
<html lang="ja">
<head>
{chr(10).join(head)}
</head>
<body>
{demo}<p class="pr">【PR】当サイトの商品リンクには広告（アフィリエイトリンク）が含まれます。価格は取得時点のもので、変わっていることがあります。</p>
<header class="site-header"><div class="wrap">
<a class="brand" href="{L('')}">{esc(st.site_name)}</a>
<nav class="cats" aria-label="メニュー">{"".join(nav)}</nav>
</div></header>
<main class="wrap">
{body}
</main>
<footer class="site-footer"><div class="wrap">
<nav aria-label="サイト情報"><a href="{L('ranking/')}">Wh単価ランキング</a><a href="{L('drops/')}">値下がりランキング</a><a href="{L('about/')}">このサイトについて</a><a href="{L('privacy/')}">プライバシーポリシー・広告について</a><a href="{L('feed.xml')}">値下がり速報（RSS）</a>{contact}</nav>
<p class="small muted">最終更新：{updated_text(site)}。価格は各ショップの販売価格（税込）を自動で取得したもので、送料・ポイント・クーポンは含みません。容量・出力などは商品名から自動で読み取っています。購入前に必ずリンク先でご確認ください。</p>
{amazon_note}<p>{YAHOO_CREDIT}</p>
<p class="small muted">© {year} {esc(st.operator or st.site_name)}</p>
</div></footer>
{script}
</body>
</html>
"""


# ---------------------------------------------------------------------------
# ランキングの表
# ---------------------------------------------------------------------------

def ranking_table(site: Site, L: Linker, entries: list[Entry], limit: int, *, ranks: bool = True) -> str:
    rows = []
    for i, e in enumerate(entries[:limit], start=1):
        p, s = site.products[e.jan], site.stats[e.jan]
        brand = site.settings.brand(site.specs[e.jan].get("brand", ""))
        sub = f"<small>{esc(brand.name)}</small>" if brand else ""
        rows.append(
            (f'<tr><td class="r">{i}</td>' if ranks else "<tr>")
            + f'<td class="name"><a href="{L(f"p/{e.jan}/")}">{esc(p["name"])}</a>{sub}</td>'
            f'<td class="r"><strong>{wh_price_text(e.value, unit=False)}</strong></td>'
            f'<td class="r">{wh_text(e.capacity_wh)}</td><td class="r">{watt_text(e.output_w)}</td>'
            f'<td>{"リン酸鉄" if e.lfp else ""}</td>'
            f'<td class="r">{yen(e.price)}</td><td>{badge(s)}</td>'
            f"<td>{_offer_link(site, e.jan)}</td></tr>"
        )
    head = '<th class="r">順位</th>' if ranks else ""
    return (
        f'<div class="table-wrap"><table class="rank"><thead><tr>{head}<th>商品</th>'
        '<th class="r">1Whあたり</th><th class="r">容量</th><th class="r">定格出力</th><th>電池</th>'
        '<th class="r">最安値</th><th>買い時の目安</th><th><span class="sr">リンク</span></th></tr></thead>'
        f"<tbody>{''.join(rows)}</tbody></table></div>"
    )


TABLE_NOTE = (
    "1Whあたり＝その日の最安値÷容量。容量・定格出力は商品名から自動で読み取った値です。"
    "「リン酸鉄」は商品名にリン酸鉄（LiFePO4）と書かれている機種で、空欄は三元系などのほか、書かれていない機種も含みます。"
)


def segment_summary_table(site: Site, L: Linker) -> str:
    """容量帯・種類ごとの、今日いちばんWh単価が安い機種。"""
    rows = []
    for r in site.market.segments:
        e = r.best
        if e is None:
            continue
        p = site.products[e.jan]
        rows.append(
            f'<tr><td><a href="{L(f"ranking/{r.slug}/")}">{esc(r.segment.name)}</a></td>'
            f'<td class="r"><strong>{wh_price_text(e.value)}</strong></td>'
            f'<td class="name"><a href="{L(f"p/{e.jan}/")}">{esc(p["name"])}</a>'
            f"<small>{esc(wh_text(e.capacity_wh))}・{yen(e.price)}</small></td>"
            f'<td class="r">{len(r.entries)}機種</td></tr>'
        )
    if not rows:
        return ""
    return (
        '<div class="table-wrap"><table><thead><tr><th>絞り込み</th><th class="r">最安のWh単価</th><th>その機種</th>'
        f'<th class="r">比べた機種</th></tr></thead><tbody>{"".join(rows)}</tbody></table></div>'
    )


def ranking_sentences(site: Site, r: Ranking) -> list[str]:
    e = r.best
    if e is None:
        return ["今日は条件に合う機種で、在庫のあるものが見つかりませんでした。"]
    p = site.products[e.jan]
    out = [
        f"{jp_date(site.latest)}時点でWh単価がいちばん安いのは「{p['name']}」で、"
        f"1Whあたり{wh_price_text(e.value, unit=False)}（{wh_text(e.capacity_wh)}・{yen(e.price)}）です。"
    ]
    base = r.change(30)
    if base:
        bd, bv = base
        diff = (r.stats.current - bv) / bv * 100 if bv else 0
        if abs(diff) < 0.5:
            out.append(f"{jp_date(bd)}の最安Wh単価（{wh_price_text(bv)}）とほぼ同じ水準です。")
        else:
            word = "高く" if diff > 0 else "安く"
            out.append(f"{jp_date(bd)}の最安Wh単価（{wh_price_text(bv)}）より{abs(diff):.1f}%{word}なっています。")
    if len(r.entries) >= 3:
        values = sorted(x.value for x in r.entries)
        mid = values[len(values) // 2]
        out.append(f"比べた{len(r.entries)}機種のWh単価の中央値は{wh_price_text(mid)}です。")
    return out


def index_sentences(site: Site) -> list[str]:
    s = site.market.index_stats
    if not s or s.days < 2:
        return []
    out = []
    for days in (7, 30):
        c = site.market.index_change(days)
        if c and (s.current_date - c[0]).days >= min(days, 2):
            word = "上がって" if c[2] > 0.05 else "下がって" if c[2] < -0.05 else "変わらず"
            if word == "変わらず":
                out.append(f"{jp_date(c[0])}と比べて、ポータブル電源の価格はほぼ変わっていません。")
            else:
                out.append(f"{jp_date(c[0])}と比べて、ポータブル電源の価格は平均で{abs(c[2]):.1f}%{word}います。")
    return out[-1:] if out else []


# ---------------------------------------------------------------------------
# ページ
# ---------------------------------------------------------------------------

def render_home(site: Site) -> str:
    st = site.settings
    L = site.linker("")
    m = site.market
    tracked = len(site.stats)
    parts = [
        '<section class="hero">',
        f"<h1>{esc(st.site_name)}</h1>",
        f"<p>{esc(st.tagline)}</p>",
        f'<p class="small muted">最終更新：{updated_text(site)} ・ {tracked:,}機種の価格を記録中</p>',
        "</section>",
    ]
    if not site.stats:
        parts.append('<p class="notice">まだ価格データがありません。毎朝の自動更新でデータがたまると、ここにWh単価のランキングが並びます。</p>')
    if m.overall.entries:
        parts.append(
            '<div class="section-head"><h2>Wh単価ランキング（全機種・上位10）</h2>'
            f'<a href="{L("ranking/")}">{len(m.overall.entries)}機種のランキングを見る →</a></div>'
        )
        parts.append('<p class="small muted">その日の最安値を容量（Wh）で割った「1Whあたりの価格」が安い順です。容量が大きいほど安くなりやすいので、容量帯ごとの比較もご覧ください。</p>')
        parts.append(ranking_table(site, L, m.overall.entries, 10))
    seg_table = segment_summary_table(site, L)
    if seg_table:
        parts.append("<h2>容量帯・種類ごとのいちばん安いWh単価（今日）</h2>")
        parts.append(seg_table)
    sentences = index_sentences(site)
    if sentences:
        parts.append(
            '<div class="section-head"><h2>ポータブル電源の相場</h2>'
            f'<a href="{L("ranking/")}#market">相場の推移グラフを見る →</a></div>'
            f'<div class="summary"><p>{esc(sentences[0])}</p></div>'
        )
    drops = site.drops()
    if drops:
        parts.append(
            f'<div class="section-head"><h2>今日の値下がり（{len(drops)}件）</h2>'
            f'<a href="{L("drops/")}">すべて見る →</a></div>'
        )
        parts.append(cards(site, L, drops[:12], "drop"))
    elif site.stats:
        parts.append('<h2>今日の値下がり</h2><p class="muted">前回の記録から大きく値下がりした機種はありませんでした。</p>')
    shown = set(drops[:12])
    lows = site.new_lows()
    lows_rest = [j for j in lows if j not in shown]
    if lows_rest:
        parts.append(f"<h2>記録開始以来の最安値を更新（{len(lows)}件）</h2>")
        parts.append(cards(site, L, lows_rest[:12]))
    brands = site.brands_in_use()
    if brands:
        tiles = []
        for b, jans in brands:
            best = min((v for v in (site.wh_value(j) for j in jans if site.stats[j].is_fresh(site.latest)) if v), default=None)
            extra = f"・最安 {wh_price_text(best)}" if best else ""
            tiles.append(
                f'<li><a href="{L(f"brand/{b.slug}/")}"><strong>{esc(b.name)}</strong>'
                f'<span class="small muted">{len(jans)}機種{extra}</span></a></li>'
            )
        parts.append('<h2>メーカーから探す</h2><ul class="cat-tiles">' + "".join(tiles) + "</ul>")
    parts.append(
        "<h2>このサイトについて</h2><p>ポータブル電源は、容量（Wh）が大きいほど値段も上がります。そこで、通販の最安値を毎朝自動で調べ、"
        "容量で割った「1Whあたりの価格（Wh単価）」で全機種を並べています。セールで安くなった機種や、同じ容量帯で割安な機種を見つける材料にしてください。"
        f'<a href="{L("about/")}">データの集め方とランキングの決め方</a></p>'
    )
    description = f"{st.tagline} {tracked:,}機種の最安値を毎日更新。"
    return layout(
        site, L, title=f"{st.site_name}｜ポータブル電源のWh単価ランキングと価格推移", full_title=True,
        description=description[:160], body="\n".join(parts),
        jsonld=[{"@context": "https://schema.org", "@type": "WebSite", "name": st.site_name, "url": L.abs("")}],
    )


def render_ranking(site: Site, r: Ranking) -> str:
    st = site.settings
    seg = r.segment
    page = f"ranking/{seg.slug}/" if seg else "ranking/"
    L = site.linker(page)
    if seg:
        title = f"{seg.name}のポータブル電源 Wh単価ランキング"
        trail = [("ホーム", ""), ("Wh単価ランキング", "ranking/"), (seg.name, page)]
    else:
        title = "ポータブル電源のWh単価ランキング（1Whあたりの価格が安い順）"
        trail = [("ホーム", ""), ("Wh単価ランキング", page)]
    limit = RANK_LIMIT_SEGMENT if seg else RANK_LIMIT_ALL
    parts = [
        crumbs(L, [(label, target) for label, target in trail[:-1]] + [(trail[-1][0], None)]),
        f"<h1>{esc(title)}</h1>",
        f"<p>{esc(seg.description)}</p>" if seg and seg.description else "",
        "<p>通販の最安値を容量（Wh）で割った「1Whあたりの価格」が安い順に並べています。毎朝自動で更新しています。"
        f'<span class="muted small">（{updated_text(site)}更新・{len(r.entries)}機種）</span></p>',
    ]
    if not r.entries and not r.stats.observed:
        parts.append('<p class="notice">まだ条件に合う機種の価格がありません。毎朝の更新でデータがたまると、ここにランキングが並びます。</p>')
    else:
        parts.append('<div class="summary">' + "".join(f"<p>{esc(x)}</p>" for x in ranking_sentences(site, r)) + "</div>")
    if r.entries:
        shown = min(limit, len(r.entries))
        parts.append(f"<h2>今日のランキング（上位{shown}機種）</h2>")
        parts.append(ranking_table(site, L, r.entries, limit))
        parts.append(f'<p class="small muted">{TABLE_NOTE}{PRICE_NOTE}</p>')
    chart = price_chart(
        r.rows[-365:], label="いちばん安いWh単価の推移グラフ", unit="円/Wh",
        caption="毎日、条件に合う機種の中でいちばん安かった「1Whあたりの価格」です。",
    )
    if chart:
        parts.append(f"<h2>いちばん安いWh単価の推移</h2>{chart}")
    s = r.stats
    if s.low is not None:
        items = [
            ("記録開始以来の最安Wh単価", wh_price_text(s.low), jp_date(s.low_date)),
            ("記録開始以来の最高", wh_price_text(s.high), jp_date(s.high_date)),
        ]
        if s.avg30 is not None:
            items.append(("直近30日の平均", wh_price_text(round(s.avg30, 1)), ""))
        items.append(("記録した日数", f"{s.days}日", f"{jp_date(s.first_date)}から" if s.first_date else ""))
        parts.append("<h2>Wh単価のまとめ</h2>" + stats_list(items))

    has_index = False
    if not seg:
        seg_table = segment_summary_table(site, L)
        if seg_table:
            parts.append("<h2>容量帯・種類ごとのランキング</h2>" + seg_table)
        m = site.market
        index_chart = price_chart(
            m.index_rows[-365:], label="ポータブル電源の価格指数の推移グラフ", unit="", low_word="最低",
            caption="記録を始めた日を100とした指数です。前日と両方の価格がある機種だけで価格の変化率を平均し、積み上げています。",
        ) if len(m.index_rows) >= 2 else ""
        if index_chart:
            has_index = True
            text = "".join(f"<p>{esc(x)}</p>" for x in index_sentences(site))
            parts.append(
                f'<h2 id="market">ポータブル電源の相場（価格指数）</h2><div class="summary">{text}</div>{index_chart}'
                '<p class="small muted">新しく追加した機種や在庫切れの機種に左右されないよう、前日と今日の両方に価格がある機種だけで計算しています。'
                "セール時期などに、市場全体の価格が上がっているのか下がっているのかを見る目安です。</p>"
            )
    others = [x for x in site.market.segments if x is not r]
    if others:
        links = "".join(f'<li><a href="{L(f"ranking/{x.slug}/")}">{esc(x.segment.name)}</a>（{len(x.entries)}機種）</li>' for x in others)
        if seg:
            links = f'<li><a href="{L("ranking/")}">全機種</a>（{len(site.market.overall.entries)}機種）</li>' + links
        parts.append(f"<h2>ほかの絞り込み</h2><ul>{links}</ul>")

    best = r.best
    if best:
        desc = (
            f"{(seg.name + 'の') if seg else ''}ポータブル電源{len(r.entries)}機種を1Whあたりの価格で比較。"
            f"今日の1位は1Whあたり{wh_price_text(best.value, unit=False)}。通販最安値とWh単価の推移を毎日更新しています。"
        )
    else:
        desc = f"{(seg.name + 'の') if seg else ''}ポータブル電源を1Whあたりの価格で比べたランキング。毎日更新しています。"
    return layout(
        site, L, title=title, description=desc[:160], body="\n".join(parts),
        noindex=not site.ranking_indexable(r), chart=bool(chart) or has_index,
        current=f"ranking/{seg.slug}" if seg else "ranking", jsonld=[breadcrumb_ld(L, trail)],
    )


def render_brand_index(site: Site) -> str:
    L = site.linker("brand/")
    rows = []
    for b, jans in site.brands_in_use():
        fresh = [j for j in jans if site.stats[j].is_fresh(site.latest) and site.wh_value(j)]
        best = min(fresh, key=lambda j: site.wh_value(j), default=None)
        best_cell = (
            f'<td class="r">{wh_price_text(site.wh_value(best))}</td>'
            f'<td class="name"><a href="{L(f"p/{best}/")}">{esc(site.products[best]["name"])}</a></td>'
            if best else '<td class="r">—</td><td></td>'
        )
        rows.append(
            f'<tr><td><a href="{L(f"brand/{b.slug}/")}">{esc(b.name)}</a></td><td class="r">{len(jans)}機種</td>{best_cell}</tr>'
        )
    parts = [
        crumbs(L, [("ホーム", ""), ("メーカー別", None)]),
        "<h1>メーカー別のポータブル電源一覧</h1>",
        "<p>記録しているポータブル電源を、メーカーごとにまとめています。メーカー名は商品名から自動で判定しています。</p>",
    ]
    if rows:
        parts.append(
            '<div class="table-wrap"><table><thead><tr><th>メーカー</th><th class="r">機種数</th>'
            '<th class="r">いちばん安いWh単価</th><th>その機種</th></tr></thead>'
            f"<tbody>{''.join(rows)}</tbody></table></div>"
        )
    else:
        parts.append('<p class="notice">まだメーカーを判定できた機種がありません。</p>')
    return layout(
        site, L, title="メーカー別のポータブル電源 最安値とWh単価",
        description="EcoFlow・Jackery・Anker・BLUETTIなど、メーカーごとのポータブル電源の通販最安値と1Whあたりの価格を毎日更新しています。",
        body="\n".join(parts), current="brand", noindex=not any(site.brand_indexable(b.slug) for b, _ in site.brands_in_use()),
        jsonld=[breadcrumb_ld(L, [("ホーム", ""), ("メーカー別", "brand/")])],
    )


def render_brand(site: Site, brand, jans: list[str]) -> str:
    L = site.linker(f"brand/{brand.slug}/")
    fresh = [j for j in jans if site.stats[j].is_fresh(site.latest)]
    entries = [e for e in site.market.overall.entries if e.jan in set(fresh)]
    others = [j for j in jans if j not in {e.jan for e in entries}]
    drops = site.drops(jans)
    trail = [("ホーム", ""), ("メーカー別", "brand/"), (brand.name, f"brand/{brand.slug}/")]
    parts = [
        crumbs(L, [("ホーム", ""), ("メーカー別", "brand/"), (brand.name, None)]),
        f"<h1>{esc(brand.name)}のポータブル電源 最安値とWh単価</h1>",
        f"<p>{esc(brand.name)}のポータブル電源{len(jans)}機種の通販最安値を毎日記録しています。"
        f'<span class="muted small">（{updated_text(site)}更新）</span></p>',
    ]
    if entries:
        parts.append(f"<h2>Wh単価の安い順（{len(entries)}機種）</h2>")
        parts.append(ranking_table(site, L, entries, 100, ranks=False))
        overall = site.market.overall
        best = entries[0]
        rank = overall.rank_of(best.jan)
        if rank:
            parts.append(
                f'<p class="small muted">{esc(brand.name)}でWh単価がいちばん安い機種は、全{len(overall.entries)}機種中{rank}位です。'
                f'<a href="{L("ranking/")}">全メーカーのランキングを見る</a></p>'
            )
    if drops:
        parts.append(f"<h2>今日値下がりした機種（{len(drops)}件）</h2>" + cards(site, L, drops, "drop"))
    if others:
        parts.append("<h2>在庫なし・ランキング対象外の機種</h2>" + cards(site, L, others))
    return layout(
        site, L, title=f"{brand.name}のポータブル電源 最安値とWh単価一覧",
        description=f"{brand.name}のポータブル電源{len(jans)}機種の通販最安値・1Whあたりの価格・価格推移を毎日更新しています。"[:160],
        body="\n".join(parts), current="brand", noindex=not site.brand_indexable(brand.slug),
        jsonld=[breadcrumb_ld(L, trail)],
    )


def _shipping(code: int) -> str:
    return {SHIPPING_FREE: "送料無料", SHIPPING_CONDITIONAL: "条件付き送料無料"}.get(code, "送料別")


def render_product(site: Site, jan: str) -> str:
    st = site.settings
    p, s = site.products[jan], site.stats[jan]
    spec = site.specs.get(jan, {})
    brand = st.brand(spec.get("brand", ""))
    L = site.linker(f"p/{jan}/")
    name = p["name"]
    offers = site.offers.get(jan, []) if s.available else []
    keyword = search_keyword(name, brand.name if brand else p.get("brand", ""))
    m = site.market
    entry = m.entry(jan)

    buttons = []
    if offers:
        best = offers[0]
        buttons.append(
            f'<a class="btn btn-primary" href="{esc(yahoo_item(best["url"], st))}" {SPONSORED}>'
            f'最安値のショップで見る<small>（{esc(best.get("shop") or "Yahoo!ショッピング")}）</small></a>'
        )
    r = rakuten_search(keyword, st)
    if r:
        buttons.append(f'<a class="btn" href="{esc(r)}" {SPONSORED}>楽天市場で探す</a>')
    a = amazon_search(keyword, st)
    if a:
        buttons.append(f'<a class="btn" href="{esc(a)}" {SPONSORED}>Amazonで探す</a>')

    value = site.wh_value(jan)
    if s.available:
        whp = f'<span class="whp">1Whあたり <strong>{wh_price_text(value)}</strong></span>' if value else ""
        price_box = (
            f'<div class="price-label">通販最安値（{jp_date(s.current_date)}時点・税込）</div>'
            f'<div class="price-hero">{s.current:,}<small>円</small></div>'
            f'<div class="price-sub">{whp}{badge(s)}{delta(s, "前回比 ")}</div>'
        )
    else:
        last = f"最後に確認できた最安値：{yen(s.current)}（{jp_date(s.current_date)}）" if s.current else ""
        price_box = (
            '<div class="price-label">通販最安値</div><div class="price-hero">在庫なし</div>'
            f'<div class="price-sub">{badge(s)}<span class="small muted">{last}</span></div>'
        )

    meta = []
    if brand:
        meta.append(f'メーカー：<a href="{L(f"brand/{brand.slug}/")}">{esc(brand.name)}</a>')
    elif p.get("brand"):
        meta.append(f"メーカー：{esc(p['brand'])}")
    meta.append(f"JAN：{esc(jan)}")

    image_box = f'<div class="product-image">{product_image(p, 220)}</div>' if p.get("image") else ""
    head = (
        f'<div class="product-head{"" if image_box else " no-image"}">{image_box}'
        f'<div><h1>{esc(name)}</h1><p class="meta">{" ・ ".join(meta)}</p>'
        f'<div class="price-box">{price_box}</div>'
        f'<div class="cta">{"".join(buttons)}</div></div></div>'
    )

    # 仕様とランキングでの位置
    spec_rows = [
        ("容量", wh_text(spec.get("capacity_wh")) if spec.get("capacity_wh") else "読み取れませんでした"),
        ("定格出力", watt_text(spec.get("output_w")) if spec.get("output_w") else "商品名に書かれていません"),
        ("電池", "リン酸鉄リチウム（LiFePO4）" if spec.get("lfp") else "商品名にリン酸鉄の記載なし"),
    ]
    if spec.get("kind"):
        spec_rows.append(("種類", KIND_LABELS[spec["kind"]] + "（Wh単価のランキングには入れていません）"))
    ranks = []
    if entry:
        ranks.append(f'<a href="{L("ranking/")}">全機種</a>で{len(m.overall.entries)}機種中<strong>{m.overall.rank_of(jan)}位</strong>')
        for rk in m.segments:
            pos = rk.rank_of(jan)
            if pos:
                ranks.append(f'<a href="{L(f"ranking/{rk.slug}/")}">{esc(rk.segment.name)}</a>で{len(rk.entries)}機種中<strong>{pos}位</strong>')
    rank_html = (
        "<h2>Wh単価のランキングでの順位（今日）</h2><ul>" + "".join(f"<li>{x}</li>" for x in ranks) + "</ul>" if ranks else ""
    )
    spec_html = (
        '<dl class="conds">' + "".join(f"<div><dt>{esc(k)}</dt><dd>{esc(v)}</dd></div>" for k, v in spec_rows) + "</dl>"
        '<p class="small muted">商品名から自動で読み取った値です。正確な仕様はメーカーの公式情報でご確認ください。</p>'
    )

    summary = "".join(f"<p>{esc(t)}</p>" for t in summary_sentences(name, s))
    chart = price_chart(s.rows[-365:], caption="1日1回、その日の最安値を記録しています。線が途切れている日は在庫のあるショップが見つからなかった日です。")

    stats_items = []
    if s.low is not None:
        stats_items.append(("記録開始以来の最安値", yen(s.low), jp_date(s.low_date)))
        stats_items.append(("記録開始以来の最高値", yen(s.high), jp_date(s.high_date)))
    if s.avg30 is not None:
        stats_items.append(("直近30日の平均", yen(s.avg30), ""))
    if spec.get("capacity_wh") and s.low is not None:
        stats_items.append(("最安値のときのWh単価", wh_price_text(wh_price(s.low, spec["capacity_wh"])), jp_date(s.low_date)))
    stats_items.append(("記録した日数", f"{s.days}日", f"{jp_date(s.first_date)}から" if s.first_date else ""))
    if s.available:
        stats_items.append(("在庫のあるショップ", f"{s.offers}店", "新品・JANコード一致"))

    parts = [
        crumbs(L, [("ホーム", ""), ("Wh単価ランキング", "ranking/"), (name, None)]),
        f"<article>{head}",
        f"<h2>仕様</h2>{spec_html}",
        rank_html,
        f'<h2>価格推移</h2>{chart}<div class="summary">{summary}</div>',
        f"<h2>価格のまとめ</h2>{stats_list(stats_items)}",
    ]

    if offers:
        rows = []
        for o in offers:
            rate = f"★{o['shop_rate']:.2f}（{o['shop_reviews']:,}件）" if o.get("shop_reviews") else "—"
            rows.append(
                f'<tr><td class="name">{esc(o.get("shop") or "ショップ")}</td><td class="r">{yen(o["price"])}</td>'
                f"<td>{_shipping(o.get('shipping', 1))}</td><td class=\"r\">{rate}</td>"
                f'<td><a href="{esc(yahoo_item(o["url"], st))}" {SPONSORED}>ショップで見る</a></td></tr>'
            )
        parts.append(
            "<h2>ショップ別の価格（安い順）</h2>"
            '<div class="table-wrap"><table><thead><tr><th>ショップ（Yahoo!ショッピング）</th><th class="r">価格</th>'
            '<th>送料</th><th class="r">ショップ評価</th><th><span class="sr">リンク</span></th></tr></thead>'
            f"<tbody>{''.join(rows)}</tbody></table></div>"
            f'<p class="small muted">{jp_date(s.current_date)}時点の上位{len(offers)}店。ポイント・クーポンによる値引きは含みません。</p>'
        )

    # 日別の表（グラフの数値をそのまま読める表）
    chron, prev = [], None
    for row in s.rows[-15:]:
        diff = None if row.min is None or prev is None else row.min - prev
        chron.append((row, diff))
        if row.min is not None:
            prev = row.min
    day_rows = []
    for row, diff in reversed(chron[-14:]):
        d = date.fromisoformat(row.date)
        if row.min is None:
            day_rows.append(f'<tr><td>{jp_date(d, weekday=True, year=False)}</td><td class="r">在庫なし</td><td class="r">—</td><td class="r">0</td></tr>')
            continue
        dtxt = "—" if diff is None else ("±0" if diff == 0 else (f"−{abs(diff):,}" if diff < 0 else f"+{diff:,}"))
        day_rows.append(
            f'<tr><td>{jp_date(d, weekday=True, year=False)}</td><td class="r">{yen(row.min)}</td>'
            f'<td class="r">{dtxt}</td><td class="r">{row.offers}</td></tr>'
        )
    parts.append(
        "<h2>日ごとの最安値（直近14日）</h2>"
        '<div class="table-wrap"><table><thead><tr><th>日付</th><th class="r">最安値</th><th class="r">前回比（円）</th>'
        f'<th class="r">ショップ数</th></tr></thead><tbody>{"".join(day_rows)}</tbody></table></div>'
    )

    wh = spec.get("capacity_wh")
    if wh:
        near = [e for e in m.overall.entries if e.jan != jan and abs(e.capacity_wh - wh) <= wh * 0.25]
        if near:
            parts.append(f"<h2>容量が近い機種（{wh_text(round(wh * 0.75))}〜{wh_text(round(wh * 1.25))}・Wh単価の安い順）</h2>")
            parts.append(cards(site, L, [e.jan for e in near[:6]]))
    parts.append("</article>")

    if s.available:
        whd = f"1Whあたり{wh_price_text(value, unit=False)}。" if value else ""
        desc = (
            f"{name}の通販最安値は{yen(s.current)}（{jp_date(s.current_date)}時点）。{whd}"
            f"{s.days}日分の価格推移グラフと、記録開始以来の最安値{yen(s.low)}を毎日更新しています。"
        )
    else:
        desc = f"{name}の価格推移グラフ。{s.days}日分の最安値の記録と、記録開始以来の最安値{yen(s.low)}を掲載しています。"

    jsonld = [breadcrumb_ld(L, [("ホーム", ""), ("Wh単価ランキング", "ranking/"), (name, f"p/{jan}/")])]
    if s.available and offers:
        product_ld = {
            "@context": "https://schema.org",
            "@type": "Product",
            "name": name,
            "url": L.abs(f"p/{jan}/"),
            ("gtin13" if len(jan) == 13 else "gtin8"): jan,
            "offers": {
                "@type": "AggregateOffer",
                "priceCurrency": "JPY",
                "lowPrice": s.current,
                "highPrice": max(o["price"] for o in offers),
                "offerCount": s.offers,
            },
        }
        if p.get("image"):
            product_ld["image"] = [p["image"]]
        if brand or p.get("brand"):
            product_ld["brand"] = {"@type": "Brand", "name": brand.name if brand else p["brand"]}
        jsonld.append(product_ld)

    return layout(
        site, L, title=f"{name} の最安値・価格推移とWh単価", description=desc[:160], body="\n".join(parts),
        noindex=not site.indexable(jan), jsonld=jsonld, og_image=p.get("image", ""), chart=True,
    )


def render_drops(site: Site) -> str:
    L = site.linker("drops/")
    drops = site.drops()
    parts = [
        crumbs(L, [("ホーム", ""), ("値下がりランキング", None)]),
        "<h1>ポータブル電源の値下がりランキング（今日）</h1>",
        f"<p>前回の記録から{DROP_MIN_PCT:g}%以上（かつ{DROP_MIN_YEN}円以上）安くなった機種を、下がった割合の大きい順に並べています。"
        f'<span class="muted small">（{updated_text(site)}更新）</span></p>',
    ]
    parts.append(cards(site, L, drops[:200], "drop") if drops else '<p class="muted">今日は大きく値下がりした機種はありませんでした。</p>')
    return layout(
        site, L, title="ポータブル電源の値下がりランキング（今日）",
        description=f"前回の記録から大きく値下がりしたポータブル電源のランキング（{len(drops)}件）。毎朝自動で更新しています。",
        body="\n".join(parts), current="drops",
    )


def render_about(site: Site) -> str:
    st = site.settings
    L = site.linker("about/")
    contact = (
        f'<p>ご意見・誤りのご指摘は<a href="{esc(st.contact_url)}">こちら</a>からお寄せください。</p>'
        if st.contact_url else ""
    )
    trail = crumbs(L, [("ホーム", ""), ("このサイトについて", None)])
    segs = "".join(f"<li>{esc(s.name)}</li>" for s in st.segments)
    body = f"""{trail}
<div class="prose">
<h1>このサイトについて</h1>
<p>{esc(st.site_name)}は、ポータブル電源の通販最安値を毎日自動で記録し、容量1Whあたりの価格（Wh単価）で比べられるようにしたサイトです。</p>

<h2>価格データの集め方</h2>
<ul>
<li>毎朝1回、Yahoo!ショッピングの商品検索APIを使って、機種ごとにJANコード（商品の識別番号）が一致する新品・在庫ありの出品を調べます。</li>
<li>その日に見つかったいちばん安い価格（税込）を「その日の最安値」として記録します。送料・ポイント・クーポンは含みません。</li>
<li>ほかのショップの中央値の半額に満たない出品は、付属品や登録ミスの可能性が高いため除外しています。</li>
<li>在庫のあるショップが見つからなかった日は「在庫なし」として記録し、グラフの線を途切れさせています。</li>
<li>記録する機種は、「ポータブル電源」などの言葉で検索して見つかった人気の機種から自動で選んでいます。</li>
</ul>

<h2>Wh単価ランキングの決め方</h2>
<ul>
<li>その日の最安値を、容量（Wh）で割った値です。例：1,024Whの機種が51,200円なら、1Whあたり50.0円です。</li>
<li>容量・定格出力・電池の種類は、ショップごとの商品名から自動で読み取り、食い違うときは多数決で決めています。読み取れなかった機種はランキングに入れていません。</li>
<li>ソーラーパネルとのセット、拡張バッテリー、2台セットなどのまとめ売りは、本体の容量あたりの価格にならないためランキングに入れていません。</li>
<li>Wh単価は「容量あたりの安さ」だけを比べた目安です。出力・重さ・充電の速さ・保証などは含まれていないので、用途に合わせてご確認ください。</li>
</ul>
<p>容量帯・種類ごとのランキングも作っています。</p>
<ul>{segs}</ul>

<h2>相場（価格指数）の出し方</h2>
<p>記録を始めた日を100として、前日と今日の両方に価格がある機種だけで価格の変化率の平均（幾何平均）を出し、それを毎日積み上げた値です。新しく追加した機種や在庫切れの機種に左右されずに、市場全体の値動きが分かります。</p>

<h2>「買い時の目安」の決め方</h2>
<p>記録した価格だけから機械的に判定しています。将来の値動きを予想するものではありません。</p>
<ul>
<li><strong>記録開始以来の最安値</strong>：14日以上記録している機種で、いまの価格が記録の中でいちばん安い</li>
<li><strong>30日間で最安水準</strong>：直近30日の記録の中でいちばん安い</li>
<li><strong>30日平均より安い</strong>：直近30日の平均より3%以上安い</li>
<li><strong>30日平均より高め</strong>：直近30日の平均より5%以上高い</li>
<li><strong>データ収集中</strong>：記録が7日分たまるまでは判定しません</li>
</ul>

<h2>ご注意</h2>
<ul>
<li>価格や在庫は取得した時点のものです。ショップ側で変わっていることがあるので、購入前に必ずリンク先でご確認ください。</li>
<li>容量などの仕様は商品名からの自動読み取りのため、誤っていることがあります。正確な仕様はメーカーの公式情報でご確認ください。</li>
<li>当サイトの情報の正確さは保証できません。当サイトの情報を利用して生じた損害について、責任を負いかねます。</li>
<li>商品へのリンクの多くはアフィリエイトリンク（広告）です。詳しくは<a href="{L("privacy/")}">プライバシーポリシー・広告について</a>をご覧ください。</li>
</ul>

<h2>運営者</h2>
<p>{esc(st.operator or st.site_name)}</p>
{contact}
</div>"""
    return layout(site, L, title="このサイトについて",
                  description=f"{st.site_name}の価格データの集め方と、Wh単価ランキング・買い時の目安の決め方について。", body=body)


def render_privacy(site: Site) -> str:
    st = site.settings
    L = site.linker("privacy/")
    programs = ["バリューコマース（Yahoo!ショッピング）"]
    if st.rakuten_affiliate_id:
        programs.append("楽天アフィリエイト")
    if st.amazon_tag:
        programs.append("Amazonアソシエイト・プログラム")
    amazon = (
        "<p>当サイトは、Amazon.co.jpを宣伝しリンクすることによってサイトが紹介料を獲得できる手段を提供することを目的に設定された"
        "アフィリエイトプログラムである、Amazonアソシエイト・プログラムの参加者です。"
        "Amazonのアソシエイトとして、当サイトは適格販売により収入を得ています。</p>"
        if st.amazon_tag else ""
    )
    trail = crumbs(L, [("ホーム", ""), ("プライバシーポリシー・広告について", None)])
    body = f"""{trail}
<div class="prose">
<h1>プライバシーポリシー・広告について</h1>

<h2>広告（アフィリエイト）について</h2>
<p>当サイトは、{esc("、".join(programs))}などのアフィリエイトプログラムを利用しています。当サイト内のリンクを経由して商品が購入されると、当サイトに紹介料が支払われることがあります。紹介料の有無によって、掲載する価格や並び順を変えることはありません。並び順は1Whあたりの価格などの決まった基準で自動的に決めています。</p>
{amazon}
<h2>Cookie（クッキー）について</h2>
<p>アフィリエイトプログラムの提供事業者は、リンク経由の購入を計測するためにCookieを使用することがあります。Cookieはブラウザの設定で無効にできます。</p>

<h2>アクセス解析について</h2>
<p>当サイトでは、サイトの改善のためにアクセス解析ツールを使用することがあります。これらのツールはCookie等を利用して匿名のアクセス情報を収集しますが、個人を特定する情報は含みません。</p>

<h2>個人情報について</h2>
<p>当サイトには会員登録や入力フォームはなく、当サイトが訪問者の氏名・連絡先などの個人情報を取得することはありません。</p>

<h2>免責事項</h2>
<p>当サイトに掲載している価格・在庫・仕様などの情報は、取得した時点のものです。正確さには注意していますが、内容を保証するものではありません。商品の購入はリンク先のショップの案内に従い、ご自身の判断で行ってください。</p>

<h2>改定</h2>
<p>このページの内容は、必要に応じて予告なく変更することがあります。</p>
</div>"""
    return layout(site, L, title="プライバシーポリシー・広告について",
                  description=f"{st.site_name}のプライバシーポリシーと、アフィリエイト広告の利用について。", body=body)


def render_404(site: Site) -> str:
    L = site.linker("404.html", absolute=True)
    body = (
        "<h1>ページが見つかりません</h1>"
        "<p>お探しのページは移動したか、記録を終了した可能性があります。</p>"
        f'<p><a href="{L("")}">トップページへ</a>・<a href="{L("ranking/")}">Wh単価ランキング</a></p>'
    )
    return layout(site, L, title="ページが見つかりません", description="ページが見つかりません。", body=body, noindex=True)
