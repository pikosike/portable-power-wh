"""Wh単価（1Whあたりの価格）のランキング、その最安の推移、相場の指数。

容量などは商品名から読み取る（powerlog/specs.py）。容量が分からない商品・セット品はランキングに入れない。
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date, timedelta

from .config import Segment
from .specs import rankable
from .stats import Stats, compute
from .store import Row

INDEX_MIN_PRODUCTS = 5  # 相場の指数を出すのに必要な、前回と今回の両方に価格がある商品の数


def wh_price(price: int | float, wh: int) -> float:
    """1Whあたりの価格（小数1桁）。"""
    return round(price / wh, 1)


def wh_price_text(value: float | None, unit: bool = True) -> str:
    if value is None:
        return "—"
    return f"{value:,.1f}円" + ("/Wh" if unit else "")


@dataclass
class Entry:
    jan: str
    price: int
    capacity_wh: int
    value: float  # 円/Wh
    output_w: int | None
    lfp: bool


@dataclass
class Ranking:
    """全機種、または1つの絞り込み（segment）のランキング。"""

    segment: Segment | None
    entries: list[Entry]  # 今日の値。Wh単価の安い順
    rows: list[Row]       # 日ごとの最安Wh単価
    stats: Stats

    @property
    def slug(self) -> str:
        return self.segment.slug if self.segment else ""

    @property
    def best(self) -> Entry | None:
        return self.entries[0] if self.entries else None

    def rank_of(self, jan: str) -> int | None:
        for i, e in enumerate(self.entries):
            if e.jan == jan:
                return i + 1
        return None

    def change(self, days_back: int) -> tuple[date, float] | None:
        """最新の最安Wh単価と比べる、days_back 日前（なければ記録開始時）の値。"""
        obs = self.stats.observed
        if not self.stats.available or len(obs) < 2:
            return None
        target = obs[-1][0] - timedelta(days=days_back)
        base = None
        for d, v in obs[:-1]:
            if d > target:
                break
            base = (d, v)
        return base or obs[0]


@dataclass
class Market:
    """サイト全体の計算結果。"""

    specs: dict[str, dict]
    overall: Ranking
    segments: list[Ranking] = field(default_factory=list)
    index_rows: list[Row] = field(default_factory=list)
    index_stats: Stats | None = None

    def segment(self, slug: str) -> Ranking | None:
        return next((r for r in self.segments if r.slug == slug), None)

    def entry(self, jan: str) -> Entry | None:
        return next((e for e in self.overall.entries if e.jan == jan), None)

    def index_change(self, days_back: int) -> tuple[date, float, float] | None:
        """(比べた日, その日の指数, 変化率%)。"""
        s = self.index_stats
        if not s or not s.available or len(s.observed) < 2:
            return None
        target = s.observed[-1][0] - timedelta(days=days_back)
        base = None
        for d, v in s.observed[:-1]:
            if d > target:
                break
            base = (d, v)
        base = base or s.observed[0]
        return base[0], base[1], (s.current - base[1]) / base[1] * 100


def rank(segment: Segment | None, jans: list[str], stats: dict[str, Stats], specs: dict[str, dict],
         latest: date | None) -> Ranking:
    entries: list[Entry] = []
    daily: dict[date, float] = {}
    for jan in jans:
        spec = specs[jan]
        if segment is not None and not segment.contains(spec):
            continue
        s = stats[jan]
        wh = spec["capacity_wh"]
        for d, v in s.observed:
            value = wh_price(v, wh)
            if d not in daily or value < daily[d]:
                daily[d] = value
        if s.is_fresh(latest):
            entries.append(Entry(jan, s.current, wh, wh_price(s.current, wh), spec.get("output_w"), bool(spec.get("lfp"))))
    rows = [Row(d.isoformat(), v, None, 0) for d, v in sorted(daily.items())]
    if rows and latest and date.fromisoformat(rows[-1].date) < latest:
        rows.append(Row(latest.isoformat(), None, None, 0))
    entries.sort(key=lambda e: (e.value, -e.capacity_wh, e.jan))
    return Ranking(segment=segment, entries=entries, rows=rows, stats=compute(rows))


def price_index(jans: list[str], stats: dict[str, Stats], min_products: int = INDEX_MIN_PRODUCTS) -> list[Row]:
    """相場の指数（記録を始めた日＝100）。

    前回の記録日と今回の両方に価格がある商品だけで、価格の変化率の平均（幾何平均）を出し、それを積み上げる。
    商品の入れ替わり（新しく追加された商品や在庫切れ）に左右されずに、価格そのものの動きが分かる。
    """
    series = {j: dict(stats[j].observed) for j in jans}
    days = sorted({d for s in series.values() for d in s})
    rows: list[Row] = []
    level = None
    prev: date | None = None
    for d in days:
        if level is None:
            if sum(1 for s in series.values() if d in s) >= min_products:
                level, prev = 100.0, d
                rows.append(Row(d.isoformat(), 100.0, None, 0))
            continue
        pairs = [(s[prev], s[d]) for s in series.values() if prev in s and d in s]
        if len(pairs) < min_products:
            continue
        level *= math.exp(sum(math.log(b / a) for a, b in pairs) / len(pairs))
        rows.append(Row(d.isoformat(), round(level, 1), None, len(pairs)))
        prev = d
    return rows


def compute_market(segments: list[Segment], stats: dict[str, Stats], specs: dict[str, dict],
                   latest: date | None) -> Market:
    jans = sorted(j for j in stats if rankable(specs.get(j, {})))
    overall = rank(None, jans, stats, specs, latest)
    rankings = [rank(seg, jans, stats, specs, latest) for seg in segments]
    index_rows = price_index(jans, stats)
    return Market(
        specs=specs, overall=overall, segments=rankings, index_rows=index_rows,
        index_stats=compute(index_rows) if index_rows else None,
    )
