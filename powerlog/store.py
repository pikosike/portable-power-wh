"""データの保存先（data/ 以下）。

data/products.json   追跡中の商品の一覧（名前・カテゴリ・画像など）
data/offers.json     各商品の、最新のショップ別価格（安い順に上位5件）
data/history/<JAN>.csv  毎日の最安値の記録（date,min,median,offers）
data/runs.json       自動実行の記録（直近90回）
"""

from __future__ import annotations

import csv
import io
import json
import os
from pathlib import Path
from typing import NamedTuple


class Row(NamedTuple):
    date: str  # YYYY-MM-DD（日本時間）
    min: int | None
    median: int | None
    offers: int


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8", newline="\n")
    os.replace(tmp, path)


def _read_json(path: Path, default):
    if not path.is_file():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def _dump(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, indent=1, sort_keys=True) + "\n"


class Store:
    def __init__(self, data_dir: Path):
        self.dir = Path(data_dir)
        self.products: dict[str, dict] = {}
        self.offers: dict[str, list[dict]] = {}
        self.runs: list[dict] = []
        self._history_cache: dict[str, list[Row]] = {}

    # ---- 読み書き -------------------------------------------------------
    def load(self) -> "Store":
        self.products = _read_json(self.dir / "products.json", {}).get("products", {})
        self.offers = _read_json(self.dir / "offers.json", {}).get("offers", {})
        self.runs = _read_json(self.dir / "runs.json", {}).get("runs", [])
        self._history_cache.clear()
        return self

    def save(self) -> None:
        _atomic_write(self.dir / "products.json", _dump({"products": self.products}))
        _atomic_write(self.dir / "offers.json", _dump({"offers": self.offers}))
        _atomic_write(self.dir / "runs.json", _dump({"runs": self.runs[-90:]}))

    # ---- 価格の履歴 ------------------------------------------------------
    def history_path(self, jan: str) -> Path:
        return self.dir / "history" / f"{jan}.csv"

    def history(self, jan: str) -> list[Row]:
        if jan in self._history_cache:
            return self._history_cache[jan]
        path = self.history_path(jan)
        rows: list[Row] = []
        if path.is_file():
            with path.open(encoding="utf-8", newline="") as f:
                for rec in csv.DictReader(f):
                    rows.append(
                        Row(
                            date=rec["date"],
                            min=int(rec["min"]) if rec.get("min") else None,
                            median=int(rec["median"]) if rec.get("median") else None,
                            offers=int(rec.get("offers") or 0),
                        )
                    )
        rows.sort(key=lambda r: r.date)
        self._history_cache[jan] = rows
        return rows

    def write_history(self, jan: str, rows: list[Row]) -> None:
        buf = io.StringIO()
        w = csv.writer(buf, lineterminator="\n")
        w.writerow(["date", "min", "median", "offers"])
        for r in sorted(rows, key=lambda r: r.date):
            w.writerow([r.date, "" if r.min is None else r.min, "" if r.median is None else r.median, r.offers])
        _atomic_write(self.history_path(jan), buf.getvalue())
        self._history_cache[jan] = sorted(rows, key=lambda r: r.date)

    def record(self, jan: str, row: Row) -> None:
        """その日の記録を追加（同じ日に2回実行したら上書き）。"""
        rows = [r for r in self.history(jan) if r.date != row.date]
        rows.append(row)
        self.write_history(jan, rows)

    def latest_date(self) -> str | None:
        """全商品の中で最も新しい記録日（＝最後に更新が走った日）。"""
        latest = None
        for jan in self.products:
            rows = self.history(jan)
            if rows and (latest is None or rows[-1].date > latest):
                latest = rows[-1].date
        return latest
