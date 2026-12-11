"""毎日の更新処理: 新しい機種を探して追加し、全商品の最安値を記録する。"""

from __future__ import annotations

import statistics
import time
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Callable

from .config import Settings
from .specs import fits, product_spec, rankable
from .store import Row, Store
from .textutil import contains_any, pick_name, valid_jan
from .yahoo import ApiError, Offer, YahooClient, parse_offers

JST = timezone(timedelta(hours=9), "JST")
OFFERS_KEPT = 5
OUTLIER_RATIO = 0.5  # 中央値の半額未満は付属品や誤登録とみなして除外
RAW_NAMES_KEPT = 8   # 仕様の読み取りに使う、ショップごとの商品名を何件まで保存するか


def now_jst() -> datetime:
    return datetime.now(JST)


@dataclass
class RunSummary:
    date: str
    started: str
    finished: str = ""
    requests: int = 0
    errors: int = 0
    added: int = 0
    rejected: int = 0
    checked: int = 0
    recorded: int = 0
    missing: int = 0
    retired: int = 0
    revived: int = 0
    skipped_for_time: int = 0
    fatal: str = ""
    notes: list[str] = field(default_factory=list)

    @property
    def error_rate(self) -> float:
        return self.errors / self.requests if self.requests else 0.0


def filter_offers(offers: list[Offer], jan: str, exclude_words=(), spec: dict | None = None) -> list[Offer]:
    """JANが一致する新品の出品だけを残し、極端に安い外れ値を除く。安い順に並べて返す。

    spec を渡すと、商品名が仕様と食い違う出品（同じJANで登録された別の機種・セット品）も除く。
    全部が食い違うときは、仕様のほうが間違っている可能性があるので除かない。
    """
    kept = [
        o
        for o in offers
        if (not o.jan or o.jan == jan)
        and o.in_stock
        and o.condition != "used"
        and not contains_any(o.name, exclude_words)
    ]
    if spec:
        kept = [o for o in kept if fits(o.name, spec)] or kept
    if len(kept) >= 3:
        med = statistics.median(o.price for o in kept)
        kept = [o for o in kept if o.price >= med * OUTLIER_RATIO]
    return sorted(kept, key=lambda o: (o.price, o.shipping != 2, -o.shop_reviews))


def spec_for(settings: Settings, jan: str, p: dict) -> dict:
    """保存している商品名から仕様を読み取る（config.toml の直し書きを反映）。"""
    names = list(p.get("raw_names") or []) + [p.get("name", "")]
    return product_spec(names, brand_hint=p.get("brand", ""), brands=settings.brands,
                        override=settings.overrides.get(jan))


# ---------------------------------------------------------------------------
# 新しい機種を探す
# ---------------------------------------------------------------------------

def _active_count(store: Store) -> int:
    return sum(1 for p in store.products.values() if p.get("status", "active") == "active")


def find_candidates(settings: Settings, client: YahooClient, known: set[str],
                    queries: tuple[str, ...] | None = None) -> tuple[list[dict], int]:
    """検索語で人気商品を探し、まだ追跡していない機種を人気順に返す。

    容量（Wh）を商品名から読み取れない商品と、セット品・拡張バッテリーは追加しない。
    戻り値は (候補, 仕様の都合で見送った件数)。
    """
    disc = settings.discovery
    found: dict[str, dict] = {}
    for query in queries or disc.queries:
        for sort in ("-review_count", "-score"):
            payload = client.search(
                query=query,
                sort=sort,
                results=settings.discover_results,
                in_stock=True,
                condition="new",
                price_from=disc.price_from,
                price_to=disc.price_to,
                genre_category_id=disc.genre_category_id,
                image_size=300,
            )
            for o in parse_offers(payload):
                if o.jan in known or not valid_jan(o.jan) or contains_any(o.name, disc.exclude_words):
                    continue
                if disc.price_from and o.price < disc.price_from:
                    continue
                c = found.setdefault(o.jan, {"names": [], "score": 0, "image": "", "brand": "", "shops": set()})
                if o.name not in c["names"]:
                    c["names"].append(o.name)
                c["shops"].add(o.shop_id)
                c["score"] = max(c["score"], o.reviews)
                c["image"] = c["image"] or o.image
                c["brand"] = c["brand"] or o.brand
    out, rejected = [], 0
    for jan, c in sorted(found.items(), key=lambda kv: (kv[1]["score"] + 5 * len(kv[1]["shops"])), reverse=True):
        name = pick_name(c["names"])
        if not name:
            continue
        spec = product_spec(c["names"], brand_hint=c["brand"], brands=settings.brands, override=settings.overrides.get(jan))
        if not rankable(spec):
            rejected += 1
            continue
        out.append({
            "jan": jan,
            "name": name,
            "raw_names": c["names"][:RAW_NAMES_KEPT],
            "brand": c["brand"],
            "image": c["image"],
            "popularity": c["score"] + 5 * len(c["shops"]),
            "spec": spec,
        })
    return out, rejected


def _new_product(settings: Settings, c: dict, today: str) -> dict:
    return {
        "jan": c["jan"],
        "name": settings.overrides.get(c["jan"], {}).get("name") or c["name"],
        "raw_names": c["raw_names"],
        "brand": c["brand"],
        "image": c["image"],
        "popularity": c["popularity"],
        "added": today,
        "status": "active",
        "missing_days": 0,
        "last_checked": "",
        "last_seen": "",
    }


def discover(settings: Settings, store: Store, client: YahooClient, today: str, summary: RunSummary, log) -> None:
    room = min(settings.max_products - _active_count(store), settings.new_products_per_run)
    if room <= 0:
        log(f"  追跡数が上限（{settings.max_products}件）に達しているため、新しい機種は探しません")
        return
    known = set(store.products) | {j for j in settings.overrides if settings.excluded(j)}
    try:
        candidates, rejected = find_candidates(settings, client, known)
    except ApiError as e:
        if e.fatal:
            raise
        summary.notes.append(f"商品探しに失敗 ({e})")
        log(f"  ! 商品探しに失敗しました ({e})")
        return
    for c in candidates[:room]:
        store.products[c["jan"]] = _new_product(settings, c, today)
        summary.added += 1
    summary.rejected = rejected
    log(f"  {summary.added}件を新しく追加（候補 {len(candidates)}件・容量が読めない／セット品で見送り {rejected}件）")


# ---------------------------------------------------------------------------
# 最安値を記録する
# ---------------------------------------------------------------------------

def due_products(settings: Settings, store: Store, today: date) -> list[str]:
    """今日調べる商品（追跡中のもの＋休止中で1週間以上確認していないもの）。古い確認日順。"""
    due = []
    for jan, p in store.products.items():
        if settings.excluded(jan) or spec_for(settings, jan, p).get("not_station"):
            continue
        if p.get("status", "active") == "active":
            due.append(jan)
        else:
            last = p.get("last_checked") or ""
            if not last or (today - date.fromisoformat(last)).days >= 7:
                due.append(jan)
    return sorted(due, key=lambda j: (store.products[j].get("last_checked") or "", j))


def _remember_names(p: dict, offers: list[Offer]) -> None:
    names = list(p.get("raw_names") or [])
    for o in offers:
        if len(names) >= RAW_NAMES_KEPT:
            break
        if o.name and o.name not in names:
            names.append(o.name)
    p["raw_names"] = names


def track(settings: Settings, store: Store, client: YahooClient, today: date, deadline: float,
          summary: RunSummary, log, clock: Callable[[], float] = time.monotonic) -> None:
    day = today.isoformat()
    todo = due_products(settings, store, today)
    log(f"  {len(todo)}件の価格を確認します")
    for i, jan in enumerate(todo):
        if clock() > deadline:
            summary.skipped_for_time = len(todo) - i
            log(f"  ! 時間切れのため {summary.skipped_for_time}件は次回に回します")
            break
        p = store.products[jan]
        try:
            payload = client.search(
                jan_code=jan,
                sort="+price",
                results=settings.offers_per_query,
                in_stock=True,
                condition="new",
            )
        except ApiError as e:
            if e.fatal:
                raise
            log(f"  ! {jan}: 取得に失敗 ({e})")
            continue
        raw = parse_offers(payload)
        found = filter_offers(raw, jan, settings.discovery.exclude_words)
        offers = filter_offers(raw, jan, settings.discovery.exclude_words, spec=spec_for(settings, jan, p))
        summary.checked += 1
        p["last_checked"] = day
        if offers:
            prices = [o.price for o in offers]
            store.record(jan, Row(day, prices[0], round(statistics.median(prices)), len(offers)))
            store.offers[jan] = [o.to_record() for o in offers[:OFFERS_KEPT]]
            if p.get("status") == "retired":
                summary.revived += 1
            p.update(status="active", missing_days=0, last_seen=day)
            if not p.get("image"):
                p["image"] = next((o.image for o in offers if o.image), "")
            if not p.get("brand"):
                p["brand"] = next((o.brand for o in offers if o.brand), "")
            # 名前は食い違う出品の分も覚える（仕様の多数決をやり直せるように）
            _remember_names(p, found)
            summary.recorded += 1
        else:
            store.record(jan, Row(day, None, None, 0))
            store.offers[jan] = []
            p["missing_days"] = int(p.get("missing_days", 0)) + 1
            summary.missing += 1
            if p.get("status", "active") == "active" and p["missing_days"] >= settings.retire_after_missing_days:
                p["status"] = "retired"
                summary.retired += 1
        if (i + 1) % 100 == 0:
            store.save()  # 途中で止まっても記録が残るように
            log(f"  …{i + 1}/{len(todo)}件")


def run_update(settings: Settings, store: Store, client: YahooClient, *, discover_enabled: bool = True,
               max_minutes: float = 55, today: date | None = None, log=print,
               clock: Callable[[], float] = time.monotonic) -> RunSummary:
    started = now_jst()
    today = today or started.date()
    summary = RunSummary(date=today.isoformat(), started=started.isoformat(timespec="seconds"))
    deadline = clock() + max_minutes * 60
    try:
        if discover_enabled:
            log("■ 新しい機種を探しています")
            discover(settings, store, client, today.isoformat(), summary, log)
        log("■ 最安値を記録しています")
        track(settings, store, client, today, deadline, summary, log, clock)
    except ApiError as e:
        summary.fatal = str(e)
        log(f"✖ 中断しました: {e}")
    finally:
        summary.requests = client.requests
        summary.errors = client.errors
        summary.finished = now_jst().isoformat(timespec="seconds")
        store.runs.append(asdict(summary))
        store.save()
    return summary
