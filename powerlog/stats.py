"""価格の記録から、最安値・平均・買い時の目安などを計算する。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

from .store import Row

# 目安の種類: (表示名, 色の役割, 記号)
SIGNALS = {
    "record_low": ("記録開始以来の最安値", "good", "✓"),
    "low30": ("30日間で最安水準", "good", "✓"),
    "below_avg": ("30日平均より安い", "good", "↓"),
    "average": ("いつもどおりの価格", "neutral", "−"),
    "above_avg": ("30日平均より高め", "warn", "↑"),
    "collecting": ("データ収集中", "neutral", "…"),
    "unavailable": ("在庫なし", "neutral", "×"),
}

DROP_MIN_PCT = 3.0   # 前回比でこれ以上下がったら「値下がり」として扱う
DROP_MIN_YEN = 100


@dataclass
class Stats:
    rows: list[Row]
    observed: list[tuple[date, int]]
    current: int | None = None
    current_date: date | None = None
    available: bool = False
    prev: int | None = None
    prev_date: date | None = None
    change: int | None = None
    change_pct: float | None = None
    low: int | None = None
    low_date: date | None = None
    high: int | None = None
    high_date: date | None = None
    avg7: float | None = None
    avg30: float | None = None
    low30: int | None = None
    days: int = 0
    first_date: date | None = None
    signal: str = "collecting"
    new_low: bool = False
    offers: int = 0

    @property
    def signal_label(self) -> str:
        return SIGNALS[self.signal][0]

    @property
    def signal_role(self) -> str:
        return SIGNALS[self.signal][1]

    @property
    def signal_icon(self) -> str:
        return SIGNALS[self.signal][2]

    def is_fresh(self, latest: date | None) -> bool:
        """最新の更新日に価格が取れているか。"""
        return self.available and latest is not None and self.current_date == latest

    def is_drop(self, latest: date | None) -> bool:
        return (
            self.is_fresh(latest)
            and self.change is not None
            and self.prev_date is not None
            and (self.current_date - self.prev_date).days <= 3
            and self.change <= -DROP_MIN_YEN
            and (self.change_pct or 0) <= -DROP_MIN_PCT
        )


def _window(observed: list[tuple[date, int]], end: date, days: int) -> list[int]:
    start = end - timedelta(days=days - 1)
    return [v for d, v in observed if start <= d <= end]


def compute(rows: list[Row], *, collecting_days: int = 7) -> Stats:
    observed = [(date.fromisoformat(r.date), r.min) for r in rows if r.min is not None]
    s = Stats(rows=rows, observed=observed, days=len(observed))
    if not observed:
        s.signal = "unavailable" if rows else "collecting"
        return s

    s.first_date = observed[0][0]
    s.current_date, s.current = observed[-1]
    s.available = rows[-1].min is not None
    s.offers = rows[-1].offers if s.available else 0
    if len(observed) >= 2:
        s.prev_date, s.prev = observed[-2]
        s.change = s.current - s.prev
        s.change_pct = s.change / s.prev * 100 if s.prev else None

    values = [v for _, v in observed]
    s.low = min(values)
    s.low_date = max(d for d, v in observed if v == s.low)
    s.high = max(values)
    s.high_date = max(d for d, v in observed if v == s.high)

    w7 = _window(observed, s.current_date, 7)
    w30 = _window(observed, s.current_date, 30)
    s.avg7 = sum(w7) / len(w7)
    s.avg30 = sum(w30) / len(w30)
    s.low30 = min(w30)

    earlier = values[:-1]
    s.new_low = s.days >= 14 and bool(earlier) and s.current < min(earlier)

    if not s.available:
        s.signal = "unavailable"
    elif s.days < collecting_days:
        s.signal = "collecting"
    elif s.days >= 14 and s.current <= s.low:
        s.signal = "record_low"
    elif len(w30) >= 7 and s.current <= s.low30:
        s.signal = "low30"
    elif s.current <= s.avg30 * 0.97:
        s.signal = "below_avg"
    elif s.current >= s.avg30 * 1.05:
        s.signal = "above_avg"
    else:
        s.signal = "average"
    return s


def summary_sentences(name: str, s: Stats) -> list[str]:
    """グラフの下に載せる、データから組み立てた説明文。"""
    from .textutil import jp_date, yen

    if not s.observed:
        return ["まだ価格を記録できていません。次回の更新をお待ちください。"]
    out = []
    if s.days == 1:
        out.append(f"{jp_date(s.first_date)}から記録を始めました。現在の最安値は{yen(s.current)}です。")
        return out
    out.append(
        f"{jp_date(s.first_date)}から{s.days}日分の最安値を記録しており、"
        f"その間の価格は{yen(s.low)}〜{yen(s.high)}の範囲で動いています。"
    )
    if s.available and s.avg30:
        diff = (s.current - s.avg30) / s.avg30 * 100
        if abs(diff) < 1:
            out.append(f"最新の最安値{yen(s.current)}は、直近30日の平均（{yen(s.avg30)}）とほぼ同じ水準です。")
        else:
            word = "安い" if diff < 0 else "高い"
            out.append(f"最新の最安値{yen(s.current)}は、直近30日の平均（{yen(s.avg30)}）より{abs(diff):.1f}%{word}水準です。")
    if s.signal == "record_low":
        out.append("記録を始めてからいちばん安い価格になっています。")
    elif s.low_date and s.low is not None and s.current is not None and s.low < s.current:
        out.append(f"これまでの最安は{jp_date(s.low_date)}の{yen(s.low)}でした。")
    if not s.available:
        out.append("現在、在庫のあるショップが見つかっていません。")
    return out
