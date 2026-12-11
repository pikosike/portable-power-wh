"""デモ用の架空データを作る（APIキーなしで見た目と動作を確認するため）。

価格・ショップ・在庫・型番はすべて架空。JANコードは店内用の20番台を使い、実在の商品と重ならないようにしている。
メーカー別ページを見せるため、メーカー名だけは config.toml の [[brands]] から借りる（デモは公開しない前提）。
"""

from __future__ import annotations

import random
import shutil
from datetime import date, timedelta
from pathlib import Path

from .config import Settings
from .store import Row, Store
from .update import now_jst

DEMO_MARKER = ".powerlog-demo"
SHOPS = ["デモショップ東京", "サンプル電機", "テストアウトドア", "架空デジタル", "モック防災館", "ダミー商店", "見本ストア"]

# (容量Wh, 定格出力W, 1Whあたりの基準価格)
_MODELS = [
    (256, 300, 105), (288, 300, 98), (512, 600, 86), (538, 600, 80), (716, 800, 78), (768, 1000, 74),
    (1024, 1500, 68), (1070, 1500, 64), (1152, 1800, 60), (1264, 2000, 66), (1536, 1800, 58), (1800, 2000, 57),
    (2048, 2400, 55), (2560, 3000, 54), (3072, 3000, 52), (4096, 3600, 50),
]


def _jan(body12: str) -> str:
    digits = [int(c) for c in body12]
    total = sum(d * (3 if i % 2 == 0 else 1) for i, d in enumerate(reversed(digits)))
    return body12 + str((10 - total % 10) % 10)


def _price(value: float) -> int:
    return max(1000, int(round(value / 100.0)) * 100 - 10)


def _series(rng: random.Random, base: float, length: int, drift: float) -> list[int | None]:
    values: list[int | None] = []
    p = base
    sale_left = 0
    for _ in range(length):
        p *= 1 + drift + rng.gauss(0, 0.004)
        if sale_left == 0 and rng.random() < 0.035:
            sale_left = rng.randint(2, 6)
        factor = rng.choice((0.8, 0.85, 0.9)) if sale_left else 1.0
        sale_left = max(0, sale_left - 1)
        values.append(_price(p * factor))
    return values


def _add(store: Store, rng: random.Random, today: date, jan: str, name: str, values: list[int | None]) -> None:
    start = today - timedelta(days=len(values) - 1)
    rows = []
    for i, v in enumerate(values):
        d = (start + timedelta(days=i)).isoformat()
        if v is None:
            rows.append(Row(d, None, None, 0))
        else:
            rows.append(Row(d, v, _price(v * rng.uniform(1.03, 1.12)), rng.randint(2, 12)))
    store.write_history(jan, rows)

    last = values[-1]
    offers = []
    if last is not None:
        price = last
        for shop in rng.sample(SHOPS, k=4):
            offers.append({
                "shop": shop,
                "url": f"https://example.com/demo/{jan}/{len(offers) + 1}",
                "price": price,
                "shipping": rng.choice([1, 2, 2, 3]),
                "shop_rate": round(rng.uniform(3.6, 4.9), 2),
                "shop_reviews": rng.randint(20, 40000),
            })
            price = _price(price + rng.randint(300, 6000))
    store.offers[jan] = offers
    store.products[jan] = {
        "jan": jan,
        "name": name,
        "raw_names": [name],
        "brand": "",
        "image": "",
        "popularity": rng.randint(5, 3000),
        "added": start.isoformat(),
        "status": "active",
        "missing_days": 0 if last is not None else 3,
        "last_checked": today.isoformat(),
        "last_seen": today.isoformat(),
    }


def make_demo(settings: Settings, data_dir: Path, *, days: int = 150, seed: int = 11,
              today: date | None = None) -> Store:
    data_dir = Path(data_dir)
    if data_dir.exists():
        if any(data_dir.iterdir()) and not (data_dir / DEMO_MARKER).exists():
            raise RuntimeError(f"{data_dir} はデモ用フォルダではないため上書きしません")
        shutil.rmtree(data_dir)
    data_dir.mkdir(parents=True)
    (data_dir / DEMO_MARKER).write_text("", encoding="utf-8")

    rng = random.Random(seed)
    today = today or now_jst().date()
    store = Store(data_dir)
    brands = [b.name for b in settings.brands[:6]] or ["デモメーカー"]

    k = 0
    for mi, (wh, watts, per_wh) in enumerate(_MODELS):
        for variant in range(2 if mi % 3 else 3):
            brand = brands[(mi + variant) % len(brands)]
            lfp = (mi + variant) % 4 != 0
            model = f"デモ機{'ABCDEFGH'[k % 8]}{wh // 10}"
            chem = "リン酸鉄 " if lfp else ""
            name = f"{brand} ポータブル電源 {model} {wh}Wh {chem}定格{watts}W（架空の商品）"
            base = wh * per_wh * rng.uniform(0.85, 1.2) * (1.05 if lfp else 1.0)
            length = 5 if k % 11 == 10 else rng.randint(40, days)
            values = _series(rng, base, length, rng.uniform(-0.0012, 0.0004))
            if k % 7 == 0 and len(values) >= 2:
                values[-1] = _price(values[-2] * 0.88)  # 今日の値下がり
            if k % 9 == 1 and len(values) >= 15:
                values[-1] = _price(min(v for v in values[:-1] if v) * 0.97)  # 最安値の更新
            if k % 13 == 5 and len(values) >= 10:
                values[-3:] = [None, None, None]  # 在庫切れ
            jan = _jan(f"20{mi:02d}{variant:02d}{rng.randint(0, 999999):06d}")
            _add(store, rng, today, jan, name, values)
            k += 1

    # セット品（ランキングには入らないことを見せる）
    jan = _jan(f"2099{rng.randint(0, 99999999):08d}")
    _add(store, rng, today, jan, f"{brands[0]} ポータブル電源 デモ機Z100 1024Wh ソーラーパネル200W セット（架空の商品）",
         _series(rng, 1024 * 85, 60, 0.0))

    finished = now_jst().replace(year=today.year, month=today.month, day=today.day, hour=6, minute=40, second=0, microsecond=0)
    store.runs.append({"date": today.isoformat(), "started": finished.isoformat(), "finished": finished.isoformat(),
                       "requests": 0, "errors": 0, "added": 0, "recorded": 0, "missing": 0, "fatal": ""})
    store.save()
    return store
