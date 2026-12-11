"""商品名からポータブル電源の仕様（容量Wh・定格出力W・電池の種類・セット品か・メーカー）を読み取る。

同じ商品（JANコード）でも、ショップごとに商品名の書き方が違う。何件かの商品名からそれぞれ読み取り、
多数決で決める。読み取れなかった項目・食い違う項目は入れない（間違って拾うより、拾わないほうを選ぶ）。
読み違いは config.toml の [products."JANコード"] で直せる。
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass

from .textutil import normalize

MIN_WH, MAX_WH = 100, 30000   # ポータブル電源として扱う容量の範囲
MIN_W, MAX_W = 100, 6000      # 定格出力として扱う範囲

# 種類（kind）: ランキングで単価を比べられないもの
KIND_SOLAR = "solar"      # ソーラーパネルとのセット（パネル代が価格に入る）
KIND_BATTERY = "battery"  # 拡張バッテリー（単体、またはセット）
KIND_PACK = "pack"        # 2台セットなどのまとめ売り
KIND_LABELS = {KIND_SOLAR: "ソーラーパネルとのセット", KIND_BATTERY: "拡張バッテリー（単体・セット）", KIND_PACK: "まとめ売り"}

_NUM = r"(\d{1,2},\d{3}|\d+(?:\.\d+)?)"

# ---- 容量 ------------------------------------------------------------------
# 「1024Wh」「1,024Wh」「1.5kWh」。「WHITE」などの英単語は除く
_WH = re.compile(rf"(?<![\d.,]){_NUM}\s*(K?)WH(?![A-Z])")
_EXPANSION_NEAR = ("最大", "MAX", "~", "〜")                 # 直前にあれば「拡張したときの容量」
_EXPANSION_WIDE = ("拡張", "増設", "エクストラ", "追加")       # 少し前にあれば同上
_EXPANSION_AFTER = ("まで", "に拡張")

# ---- 出力 ------------------------------------------------------------------
_RATED = re.compile(rf"定格(?:出力)?\s*[:：]?\s*(?:AC\s*)?{_NUM}\s*W(?![A-Z])")
_WATTS = re.compile(rf"(?<![\d.,]){_NUM}\s*W(?![A-Z])")
_NOT_OUTPUT_BEFORE = ("瞬間", "最大", "ピーク", "サージ", "入力", "ソーラー", "充電", "パネル", "PD", "USB", "TYPE", "BOOST",
                      "リフト", "昇圧", "MAX", "シガー", "DC")
_NOT_OUTPUT_AFTER = ("USB", "PD", "TYPE", "入力", "充電", "ソーラー", "パネル")

# ---- 電池 ------------------------------------------------------------------
_LFP = re.compile(r"リン酸鉄|LIFEPO4?|(?<![A-Z])LFP(?![A-Z])")

# ---- セット品 --------------------------------------------------------------
_SOLAR_SET = [
    re.compile(r"ソーラーパネル\s*(?:\d{2,3}\s*W\s*)?(?:\d\s*枚\s*)?(?:セット|付き?|付属|同梱)"),
    re.compile(r"(?:\+|セット\s*[:：]?)\s*(?:\d{2,3}\s*W\s*)?(?:折りたたみ\s*)?ソーラー"),
    re.compile(r"ソーラー(?:チャージャー)?\s*\d{2,3}\s*W\s*(?:セット|付き?)"),
]
_BATTERY = re.compile(r"(?:エクストラ|拡張|増設|追加|専用)\s*バッテリー(?!\s*(?:対応|接続|で|に|を|も|搭載|と組み|と接続|との接続))")
_PACK = re.compile(
    r"(\d+)\s*(?:台|個|点)\s*(?:セット|組|パック)"
    r"|(?:セット|パック)\s*[×X*]\s*(\d+)"
)


def _num(text: str) -> float:
    return float(text.replace(",", ""))


def capacities(s: str) -> tuple[set[int], set[int]]:
    """(本体の容量らしい値, 拡張時の容量らしい値) の集合。s は正規化・大文字化済み。"""
    main, expanded = set(), set()
    for m in _WH.finditer(s):
        wh = round(_num(m.group(1)) * (1000 if m.group(2) else 1))
        if not MIN_WH <= wh <= MAX_WH:
            continue
        near = s[max(0, m.start() - 4):m.start()]
        wide = s[max(0, m.start() - 12):m.start()]
        after = s[m.end():m.end() + 6]
        if (any(w in near for w in _EXPANSION_NEAR) or any(w in wide for w in _EXPANSION_WIDE)
                or any(w in after for w in _EXPANSION_AFTER)):
            expanded.add(wh)
        else:
            main.add(wh)
    return main, expanded


def rated_output(s: str) -> int | None:
    rated = {round(_num(m.group(1))) for m in _RATED.finditer(s)}
    rated = {w for w in rated if MIN_W <= w <= MAX_W}
    if len(rated) == 1:
        return rated.pop()
    if rated:
        return None
    found = set()
    for m in _WATTS.finditer(s):
        w = round(_num(m.group(1)))
        if not MIN_W <= w <= MAX_W:
            continue
        before = s[max(0, m.start() - 8):m.start()]
        after = s[m.end():m.end() + 6]
        if any(x in before for x in _NOT_OUTPUT_BEFORE):
            continue
        # 「AC出力300W USB-C…」のように、直前に AC・出力 とあれば後ろに何が続いても本体の出力
        if not ("AC" in before or "出力" in before) and any(x in after for x in _NOT_OUTPUT_AFTER):
            continue
        found.add(w)
    return found.pop() if len(found) == 1 else None


def kind_of(s: str) -> str:
    if any(rx.search(s) for rx in _SOLAR_SET):
        return KIND_SOLAR
    if _BATTERY.search(s):
        return KIND_BATTERY
    counts = [int(n) for m in _PACK.findall(s) for n in m if n]
    if max(counts, default=1) > 1:
        return KIND_PACK
    return ""


def parse(name: str) -> dict:
    """1つの商品名から読み取れた仕様（読み取れない項目は入れない）。"""
    s = normalize(name).upper()
    spec: dict = {}
    main, expanded = capacities(s)
    if len(main) == 1:
        spec["capacity_wh"] = next(iter(main))
    elif not main and len(expanded) == 1:
        spec["capacity_wh"] = next(iter(expanded))  # 「最大容量2048Wh」のような書き方
    out = rated_output(s)
    if out:
        spec["output_w"] = out
    if _LFP.search(s):
        spec["lfp"] = True
    kind = kind_of(s)
    if kind:
        spec["kind"] = kind
    return spec


# ---------------------------------------------------------------------------
# 複数の商品名から決める
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Brand:
    slug: str
    name: str
    aliases: tuple[str, ...]


def _vote(values: list) -> object | None:
    """いちばん多い値。2番目と同数のとき、または読み取れた名前の半分に満たないときは決めない。"""
    values = [v for v in values if v is not None]
    if not values:
        return None
    ranked = Counter(values).most_common(2)
    top, count = ranked[0]
    if len(ranked) > 1 and ranked[1][1] == count:
        return None
    return top if count * 2 >= len(values) else None


def brand_of(texts: list[str], brands: list[Brand] | tuple[Brand, ...]) -> str:
    """名前（とYahoo!のブランド名）からメーカーの slug を決める。見つからなければ空文字。"""
    votes: Counter = Counter()
    for t in texts:
        s = normalize(t).upper()
        for b in brands:
            if any(normalize(a).upper() in s for a in b.aliases if a):
                votes[b.slug] += 1
                break
    if not votes:
        return ""
    ranked = votes.most_common(2)
    if len(ranked) > 1 and ranked[1][1] == ranked[0][1]:
        return ""
    return ranked[0][0]


def product_spec(names: list[str], *, brand_hint: str = "", brands=(), override: dict | None = None) -> dict:
    """商品の仕様を決める。override（config.toml の [products."JAN"]）があればそれを優先する。"""
    names = [n for n in dict.fromkeys(names) if n]
    parsed = [parse(n) for n in names]
    spec: dict = {}
    cap = _vote([p.get("capacity_wh") for p in parsed])
    if cap:
        spec["capacity_wh"] = cap
    out = _vote([p.get("output_w") for p in parsed])
    if out:
        spec["output_w"] = out
    spec["lfp"] = any(p.get("lfp") for p in parsed)
    kinds = [p.get("kind", "") for p in parsed]
    kind = _vote([k for k in kinds if k])
    if kind and sum(1 for k in kinds if k == kind) * 2 >= len(kinds):
        spec["kind"] = kind
    brand = brand_of(names + ([brand_hint] if brand_hint else []), brands)
    if brand:
        spec["brand"] = brand
    for key in ("capacity_wh", "output_w", "lfp", "kind", "brand"):
        if override and key in override:
            value = override[key]
            if value in (None, "", 0):
                spec.pop(key, None)
            else:
                spec[key] = value
    if override and override.get("exclude"):
        spec["excluded"] = True
    spec.setdefault("lfp", False)
    return spec


def rankable(spec: dict) -> bool:
    """Wh単価のランキングに入れられるか（容量が分かり、セット品・除外指定ではない）。"""
    return bool(spec.get("capacity_wh")) and not spec.get("kind") and not spec.get("excluded")


def wh_text(wh: int | None) -> str:
    return "—" if not wh else f"{wh:,}Wh"


def watt_text(w: int | None) -> str:
    return "—" if not w else f"{w:,}W"
