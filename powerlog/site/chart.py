"""価格推移グラフ（サーバー側で描くSVG）。

JavaScriptがなくても表示でき、JSが動けば十字線とツールチップで各日の値を読める。
横幅に応じて2種類（広い画面用・スマホ用）を描き、CSSで出し分ける。
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from datetime import date
from html import escape

from ..store import Row


@dataclass(frozen=True)
class Layout:
    width: int
    height: int
    left: int
    right: int
    top: int
    bottom: int
    x_labels: int
    y_ticks: int
    css: str


WIDE = Layout(720, 300, 66, 86, 22, 34, 6, 5, "chart-wide")
NARROW = Layout(360, 260, 54, 72, 22, 34, 3, 4, "chart-narrow")


def nice_ticks(lo: float, hi: float, count: int = 5) -> list[float]:
    """lo〜hi を覆う、きりのいい目盛り。"""
    if hi < lo:
        lo, hi = hi, lo
    if hi == lo:
        pad = max(abs(hi) * 0.05, 1)
        lo, hi = lo - pad, hi + pad
    raw = (hi - lo) / max(count - 1, 1)
    mag = 10 ** math.floor(math.log10(raw))
    step = mag * 10
    for m in (1, 2, 2.5, 5, 10):
        if m * mag >= raw:
            step = m * mag
            break
    start = math.floor(lo / step) * step
    end = math.ceil(hi / step) * step
    n = int(round((end - start) / step))
    return [start + i * step for i in range(n + 1)]


def tick_label(value: float, compact: bool) -> str:
    if compact:
        man = value / 10000
        return f"{man:.1f}".rstrip("0").rstrip(".") + "万"
    if abs(value - round(value)) > 1e-9:
        return f"{value:,.1f}"
    return f"{round(value):,}"


def _num(v: int | float) -> str:
    """値の表示（小数は1桁まで）。"""
    if isinstance(v, float) and not v.is_integer():
        return f"{v:,.1f}"
    return f"{round(v):,}"


def _date_label(d: date, with_year: bool) -> str:
    return f"{d.year}/{d.month}/{d.day}" if with_year else f"{d.month}/{d.day}"


def _f(v: float) -> str:
    return f"{v:.1f}".rstrip("0").rstrip(".")


def _svg(points: list[tuple[date, int | float | None]], L: Layout, aria: str, unit: str, low_word: str) -> str:
    observed = [(d, v) for d, v in points if v is not None]
    first, last = points[0][0], points[-1][0]
    span = (last - first).days
    pw = L.width - L.left - L.right
    ph = L.height - L.top - L.bottom
    values = [v for _, v in observed]
    ticks = nice_ticks(min(values), max(values), L.y_ticks)
    y0, y1 = ticks[0], ticks[-1]
    compact = y1 >= 100000

    def X(d: date) -> float:
        return L.left + (pw / 2 if span == 0 else (d - first).days / span * pw)

    def Y(v: float) -> float:
        return L.top + (1 - (v - y0) / (y1 - y0)) * ph

    out = [
        f'<svg class="{L.css}" viewBox="0 0 {L.width} {L.height}" role="img" aria-label="{escape(aria)}" '
        f'data-points="{escape(json.dumps([[round(X(d), 1), round(Y(v), 1), d.isoformat(), v] for d, v in observed]))}">'
    ]
    # 目盛りと補助線
    for t in ticks:
        y = _f(Y(t))
        out.append(f'<line class="grid" x1="{L.left}" x2="{L.left + pw}" y1="{y}" y2="{y}"/>')
        out.append(f'<text class="tick" x="{L.left - 8}" y="{_f(Y(t) + 4)}" text-anchor="end">{tick_label(t, compact)}</text>')
    base = L.top + ph
    out.append(f'<line class="axis" x1="{L.left}" x2="{L.left + pw}" y1="{base}" y2="{base}"/>')

    # 日付の目盛り
    n = min(L.x_labels, span + 1)
    seen: set[date] = set()
    with_year = first.year != last.year
    for k in range(n):
        frac = 0.5 if n == 1 else k / (n - 1)
        d = date.fromordinal(first.toordinal() + round(span * frac))
        if d in seen:
            continue
        seen.add(d)
        anchor = "middle" if n == 1 else ("start" if k == 0 else "end" if k == n - 1 else "middle")
        out.append(f'<text class="tick" x="{_f(X(d))}" y="{base + 20}" text-anchor="{anchor}">{_date_label(d, with_year)}</text>')

    # 折れ線（在庫なしの日で線を切る）
    segments: list[list[tuple[float, float]]] = [[]]
    for d, v in points:
        if v is None:
            if segments[-1]:
                segments.append([])
        else:
            segments[-1].append((X(d), Y(v)))
    for seg in segments:
        if len(seg) >= 2:
            path = "M" + " L".join(f"{_f(x)} {_f(y)}" for x, y in seg)
            out.append(f'<path class="line" d="{path}"/>')
        elif len(seg) == 1:
            out.append(f'<circle class="pt" cx="{_f(seg[0][0])}" cy="{_f(seg[0][1])}" r="2.5"/>')

    # 最安値の印と、最新値のラベル
    end_d, end_v = observed[-1]
    ex, ey = X(end_d), Y(end_v)
    low_v = min(values)
    low_d = max(d for d, v in observed if v == low_v)
    if low_d != end_d and low_v < end_v:
        lx, ly = X(low_d), Y(low_v)
        out.append(f'<circle class="dot dot-low" cx="{_f(lx)}" cy="{_f(ly)}" r="4"/>')
        near_end = abs(lx - ex) < 70 and abs(ly - ey) < 24
        if not near_end:
            anchor = "start" if lx < L.left + 50 else "end" if lx > L.left + pw - 50 else "middle"
            ty = ly + 18 if ly + 18 < base - 4 else ly - 10
            out.append(f'<text class="val" x="{_f(lx)}" y="{_f(ty)}" text-anchor="{anchor}">{low_word} {_num(low_v)}{escape(unit)}</text>')
    out.append(f'<circle class="dot" cx="{_f(ex)}" cy="{_f(ey)}" r="4"/>')
    out.append(f'<text class="val val-end" x="{_f(ex + 9)}" y="{_f(ey + 4)}">{_num(end_v)}{escape(unit)}</text>')

    # ホバー用（JSが位置を動かす）
    out.append(f'<line class="xhair" x1="0" x2="0" y1="{L.top}" y2="{base}" visibility="hidden"/>')
    out.append('<circle class="hover-dot" cx="0" cy="0" r="5" visibility="hidden"/>')
    out.append(f'<rect class="hit" x="{L.left}" y="{L.top}" width="{pw}" height="{ph}"/>')
    out.append("</svg>")
    return "".join(out)


def price_chart(rows: list[Row], caption: str = "", label: str = "最安値の推移グラフ", unit: str = "円",
                low_word: str = "最安") -> str:
    points = [(date.fromisoformat(r.date), r.min) for r in rows]
    observed = [(d, v) for d, v in points if v is not None]
    if not observed:
        return ""
    # 先頭の「在庫なし」は描かない
    while points and points[0][1] is None:
        points.pop(0)
    lo = min(v for _, v in observed)
    hi = max(v for _, v in observed)
    aria = (
        f"{label}。{observed[0][0].isoformat()}から{observed[-1][0].isoformat()}まで、"
        f"最低{_num(lo)}{unit}、最高{_num(hi)}{unit}、最新{_num(observed[-1][1])}{unit}。"
    )
    cap = f"<figcaption>{escape(caption)}</figcaption>" if caption else ""
    return (
        f'<figure class="chart" tabindex="0" data-unit="{escape(unit)}" aria-label="{escape(label)}（左右キーで日付を移動）">'
        + _svg(points, WIDE, aria, unit, low_word)
        + _svg(points, NARROW, aria, unit, low_word)
        + '<div class="chart-tip" role="status" hidden></div>'
        + cap
        + "</figure>"
    )


def sparkline(values: list[int], width: int = 96, height: int = 28) -> str:
    """一覧用の小さな折れ線（直近の値動きの形だけを見せる）。"""
    if len(values) < 2:
        return ""
    lo, hi = min(values), max(values)
    if hi == lo:
        hi = lo + 1
    pad = 5
    n = len(values) - 1
    pts = [
        (pad + i / n * (width - 2 * pad), pad + (1 - (v - lo) / (hi - lo)) * (height - 2 * pad))
        for i, v in enumerate(values)
    ]
    poly = " ".join(f"{_f(x)},{_f(y)}" for x, y in pts)
    x, y = pts[-1]
    return (
        f'<svg class="spark" viewBox="0 0 {width} {height}" width="{width}" height="{height}" aria-hidden="true">'
        f'<polyline points="{poly}"/><circle cx="{_f(x)}" cy="{_f(y)}" r="3"/></svg>'
    )
