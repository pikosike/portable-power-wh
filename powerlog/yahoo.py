"""Yahoo!ショッピング 商品検索API（v3）のクライアント。

仕様: https://developer.yahoo.co.jp/webapi/shopping/v3/itemsearch.html
- 認証は Client ID（appid）のみ。IP制限・Referer制限なし。
- 利用制限は 1クエリ/秒。超えると 429（または 500）が返る。
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Callable

from .textutil import normalize

ENDPOINT = "https://shopping.yahooapis.jp/ShoppingWebService/V3/itemSearch"
USER_AGENT = "powerlog/1.0"
RETRY_STATUSES = {429, 500, 502, 503, 504}
BACKOFF_SECONDS = (5, 20, 60)

# 送料の区分（APIの shipping.code）
SHIPPING_NONE = 1        # 設定なし（送料別）
SHIPPING_FREE = 2        # 送料無料
SHIPPING_CONDITIONAL = 3  # 条件付き送料無料


class ApiError(Exception):
    def __init__(self, message: str, status: int | None = None, fatal: bool = False):
        super().__init__(message)
        self.status = status
        self.fatal = fatal


@dataclass
class Offer:
    name: str
    url: str
    price: int
    jan: str
    shop: str
    shop_id: str
    shipping: int
    shop_rate: float
    shop_reviews: int
    reviews: int
    review_rate: float
    image: str
    brand: str
    in_stock: bool
    condition: str

    def to_record(self) -> dict:
        """保存用（ショップ一覧の表示に必要な項目だけ）。"""
        return {
            "shop": self.shop,
            "url": self.url,
            "price": self.price,
            "shipping": self.shipping,
            "shop_rate": self.shop_rate,
            "shop_reviews": self.shop_reviews,
        }


def _num(value, cast, default):
    try:
        return cast(value)
    except (TypeError, ValueError):
        return default


def parse_offers(payload: dict) -> list[Offer]:
    """APIのレスポンス（JSON）から出品の一覧を取り出す。欠けた項目には既定値を入れる。"""
    offers: list[Offer] = []
    for hit in payload.get("hits") or []:
        price = _num(hit.get("price"), int, 0)
        url = hit.get("url") or ""
        if price <= 0 or not url:
            continue
        seller = hit.get("seller") or {}
        seller_review = seller.get("review") or {}
        review = hit.get("review") or {}
        shipping = hit.get("shipping") or {}
        brand = hit.get("brand") or {}
        image = (hit.get("exImage") or {}).get("url") or (hit.get("image") or {}).get("medium") or ""
        offers.append(
            Offer(
                name=normalize(hit.get("name") or ""),
                url=url,
                price=price,
                jan=str(hit.get("janCode") or "").strip(),
                shop=normalize(seller.get("name") or ""),
                shop_id=str(seller.get("sellerId") or ""),
                shipping=_num(shipping.get("code"), int, SHIPPING_NONE),
                shop_rate=_num(seller_review.get("rate"), float, 0.0),
                shop_reviews=_num(seller_review.get("count"), int, 0),
                reviews=_num(review.get("count"), int, 0),
                review_rate=_num(review.get("rate"), float, 0.0),
                image=image,
                brand=normalize(brand.get("name") or ""),
                in_stock=bool(hit.get("inStock", True)),
                condition=str(hit.get("condition") or "new"),
            )
        )
    return offers


Opener = Callable[[str, float], tuple[int, bytes]]


def _urllib_open(url: str, timeout: float) -> tuple[int, bytes]:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as res:
            return res.status, res.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read() if e.fp else b""


class YahooClient:
    def __init__(
        self,
        app_id: str,
        *,
        interval: float = 1.1,
        timeout: float = 20.0,
        opener: Opener | None = None,
        sleep: Callable[[float], None] = time.sleep,
        monotonic: Callable[[], float] = time.monotonic,
        log: Callable[[str], None] = print,
    ):
        if not app_id:
            raise ApiError("YAHOO_APP_ID が設定されていません（GitHub の Secrets か .env に入れてください）", fatal=True)
        self.app_id = app_id
        self.interval = interval
        self.timeout = timeout
        self.opener = opener or _urllib_open
        self.sleep = sleep
        self.monotonic = monotonic
        self.log = log
        self.requests = 0
        self.successes = 0
        self.errors = 0
        self._last = -1e9

    def _wait_turn(self) -> None:
        wait = self.interval - (self.monotonic() - self._last)
        if wait > 0:
            self.sleep(wait)
        self._last = self.monotonic()

    def build_url(self, params: dict) -> str:
        query = {"appid": self.app_id}
        for key, value in params.items():
            if value is None or value == "":
                continue
            if isinstance(value, bool):
                value = "true" if value else "false"
            query[key] = str(value)
        return ENDPOINT + "?" + urllib.parse.urlencode(query)

    def search(self, **params) -> dict:
        url = self.build_url(params)
        attempts = len(BACKOFF_SECONDS) + 1
        last_error = ""
        for attempt in range(attempts):
            self._wait_turn()
            self.requests += 1
            try:
                status, body = self.opener(url, self.timeout)
            except (urllib.error.URLError, TimeoutError, OSError) as e:
                status, body, last_error = 0, b"", f"通信エラー: {e}"
            if status == 200:
                try:
                    payload = json.loads(body.decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError) as e:
                    last_error = f"JSONを読めませんでした: {e}"
                else:
                    self.successes += 1
                    return payload
            elif status in (400, 401, 403):
                self.errors += 1
                snippet = body[:300].decode("utf-8", "replace")
                # 1件も成功していないなら設定の問題（Client ID の誤りなど）なので全体を止める
                raise ApiError(f"HTTP {status}: {snippet}", status=status, fatal=self.successes == 0)
            elif status and status not in RETRY_STATUSES:
                self.errors += 1
                raise ApiError(f"HTTP {status}: {body[:200].decode('utf-8', 'replace')}", status=status)
            else:
                last_error = last_error or f"HTTP {status}"
            if attempt < attempts - 1:
                wait = BACKOFF_SECONDS[attempt]
                self.log(f"  ・一時的なエラー（{last_error}）。{wait}秒待って再試行します")
                self.sleep(wait)
                last_error = ""
        self.errors += 1
        raise ApiError(f"再試行しても失敗しました: {last_error}", status=None)
