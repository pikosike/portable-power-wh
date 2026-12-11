"""商品名からポータブル電源の仕様（容量Wh・定格出力W・電池の種類・セット品か・メーカー）を読み取る。

同じ商品（JANコード）でも、ショップごとに商品名の書き方が違う。何件かの商品名からそれぞれ読み取り、
多数決で決める。読み取れなかった項目・食い違う項目は入れない（間違って拾うより、拾わないほうを選ぶ）。
読み違いは config.toml の [products."JANコード"] で直せる。
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass

from .textutil import clean_name, normalize

MIN_WH, MAX_WH = 100, 30000   # ポータブル電源として扱う容量の範囲
MIN_W, MAX_W = 100, 6000      # 定格出力として扱う範囲

# 種類（kind）: ランキングで単価を比べられないもの
KIND_SOLAR = "solar"      # ソーラーパネルとのセット（パネル代が価格に入る）
KIND_BATTERY = "battery"  # 拡張バッテリー（単体、またはセット）
KIND_PACK = "pack"        # 2台セットなどのまとめ売り
KIND_LABELS = {KIND_SOLAR: "ソーラーパネルとのセット", KIND_BATTERY: "拡張バッテリー（単体・セット）", KIND_PACK: "まとめ売り"}

_NUM = r"(\d{1,2},\d{3}|\d+(?:\.\d+)?)"

# ---- 容量 ------------------------------------------------------------------
# 「1024Wh」「1,024Wh」「1.5kWh」。「WHITE」などの英単語と、「JD2000WH」のような型番（WH＝ホワイト）は除く
_WH = re.compile(rf"(?<![\dA-Z.,]){_NUM}\s*(K?)WH(?![A-Z])")
_EXPANSION_NEAR = ("最大", "MAX", "~", "〜")                 # 直前にあれば「拡張したときの容量」
_EXPANSION_WIDE = ("拡張", "増設", "エクストラ", "追加")       # 少し前にあれば同上
_EXPANSION_AFTER = ("まで", "に拡張")

# ---- 出力 ------------------------------------------------------------------
_RATED = re.compile(rf"定格(?:出力)?\s*[:：]?\s*(?:AC\s*)?{_NUM}\s*W(?![A-Z])")
_WATTS = re.compile(rf"(?<![\d.,]){_NUM}\s*W(?![A-Z])")
_NOT_OUTPUT_BEFORE = ("瞬間", "最大", "ピーク", "サージ", "入力", "ソーラー", "充電", "パネル", "PD", "USB", "TYPE", "BOOST",
                      "リフト", "昇圧", "MAX", "シガー", "DC")
# 数字のすぐ後ろの語（「100W巻き取り式USB-Cケーブル」「1000W Alternator Charger」）がこれを含めば本体の出力ではない
_NOT_OUTPUT_AFTER = ("USB", "PD", "TYPE", "入力", "充電", "ソーラー", "パネル", "ケーブル", "チャージャー", "CHARGER",
                     "ALTERN", "折りたたみ")

# ---- 電池 ------------------------------------------------------------------
_LFP = re.compile(r"リン酸鉄|LIFEPO4?|(?<![A-Z])LFP(?![A-Z])")

# ---- セット品 --------------------------------------------------------------
_SOLAR_SET = [
    re.compile(r"ソーラーパネル\s*(?:\d{2,3}\s*W\s*)?(?:\d\s*枚\s*)?(?:セット|付き?|付属|同梱|コンボ|COMBO)"),
    re.compile(r"(?:\+|セット\s*[:：]?)\s*(?:\d{2,3}\s*W\s*)?(?:折りたたみ\s*)?ソーラー"),
    re.compile(r"ソーラー(?:チャージャー)?\s*\d{2,3}\s*W\s*(?:セット|付き?)"),
    re.compile(r"\+[^+]{0,15}?ソーラーパネル"),   # 「3,763Wh+ 400W軽量両面ソーラーパネル」
]
_BATTERY = re.compile(r"(?:(?:エクストラ|拡張|増設|追加|専用)\s*バッテリー|(?:EXPANSION|EXTRA)\s*BATTERY)"
                      r"(?!\s*(?:対応|接続|で|に|を|も|搭載|と組み|と接続|との接続|COMPATIBLE))")

# ---- ポータブル電源かどうか ------------------------------------------------
# どの出品名にもこの言葉がない商品（「ポータブル」で引っかかったオゾン発生器など）は扱わない
_STATION = re.compile(r"ポータブル電源|蓄電池|蓄電器|ポータブルバッテリー|パワーバッテリー|パワーステーション"
                      r"|POWER\s*STATION|ポータブルパワー")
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


def _next_word(s: str, pos: int) -> str:
    """pos のすぐ後ろの語。続けて書かれた語（「100W巻き取り式USB-Cケーブル」）は長めに、
    空白の後の語（「300W USB-C」「1000W 自動車バッテリーを充電」）は頭の数文字だけを見る。"""
    rest = s[pos:pos + 48]
    if rest[:1] == " ":
        return rest.lstrip(" ").split(" ", 1)[0][:6]
    return rest.split(" ", 1)[0][:16]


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
        after = _next_word(s, m.end())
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


NEAR = 0.03             # この割合以内の差は同じ値の書き方違いとみなす（8,448Wh と 8500Wh、1kWh と 1008Wh）
OFFER_TOLERANCE = 0.05  # 出品名の容量が商品の容量とこれ以上違えば、別の機種の出品とみなす


def _vote_near(values: list) -> int | None:
    """数値の多数決。近い値（NEAR以内）は同じ票として数える。

    いちばん支持の多い値の仲間から、いちばん多く書かれている値（同数なら小さいほう）を選ぶ。
    支持の多い値どうしが離れているとき、または読み取れた名前の半分に満たないときは決めない。
    """
    values = [v for v in values if v]
    if not values:
        return None
    near = lambda a, b: abs(a - b) <= NEAR * max(a, b)  # noqa: E731
    support = {v: sum(1 for w in values if near(v, w)) for v in set(values)}
    best = max(support.values())
    winners = sorted(v for v, n in support.items() if n == best)
    if not near(winners[0], winners[-1]):
        return None
    if best * 2 < len(values):
        return None
    counts = Counter(values)
    return min(winners, key=lambda v: (-counts[v], v))


def is_station(names: list[str]) -> bool:
    """どれかの商品名に「ポータブル電源」などの言葉があるか。"""
    return any(_STATION.search(normalize(n).upper()) for n in names if n)


def fits(name: str, spec: dict) -> bool:
    """出品名が商品の仕様と食い違わないか（別の機種やセット品の出品が、同じJANで登録されていないか）。

    セット品・容量不明の商品は比べようがないので、いつでも True。
    """
    if spec.get("kind") or not spec.get("capacity_wh"):
        return True
    got = parse(name)
    if got.get("kind"):
        return False
    wh = got.get("capacity_wh")
    return not wh or abs(wh - spec["capacity_wh"]) <= OFFER_TOLERANCE * spec["capacity_wh"]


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
    # 販促の飾り（【12/8 0時から…】など）だけが違う名前は、同じショップの同じ名前なので1票にする
    unique: dict[str, str] = {}
    for n in names:
        if n:
            unique.setdefault(clean_name(n, max_len=10_000) or n, n)
    names = list(unique.values())
    parsed = [parse(n) for n in names]
    spec: dict = {}
    kinds = [p.get("kind", "") for p in parsed]
    kind = _vote([k for k in kinds if k])
    if kind and sum(1 for k in kinds if k == kind) * 2 >= len(kinds):
        spec["kind"] = kind
    # 単品の商品なら、同じJANで出ているセット品の出品名（パネルのW数・拡張バッテリーのWh）は数えない
    voters = parsed if spec.get("kind") else ([p for p in parsed if not p.get("kind")] or parsed)
    cap = _vote_near([p.get("capacity_wh") for p in voters])
    if cap:
        spec["capacity_wh"] = cap
    out = _vote_near([p.get("output_w") for p in voters])
    if out:
        spec["output_w"] = out
    spec["lfp"] = any(p.get("lfp") for p in parsed)
    if names and not is_station(names):
        spec["not_station"] = True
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
    if override and override.get("capacity_wh"):
        spec.pop("not_station", None)  # 容量を書いた＝ポータブル電源だと確かめた
    if override and override.get("exclude"):
        spec["excluded"] = True
    spec.setdefault("lfp", False)
    return spec


def rankable(spec: dict) -> bool:
    """Wh単価のランキングに入れられるか（容量が分かり、セット品・除外指定・ポータブル電源以外ではない）。"""
    return (bool(spec.get("capacity_wh")) and not spec.get("kind") and not spec.get("excluded")
            and not spec.get("not_station"))


def wh_text(wh: int | None) -> str:
    return "—" if not wh else f"{wh:,}Wh"


def watt_text(w: int | None) -> str:
    return "—" if not w else f"{w:,}W"
