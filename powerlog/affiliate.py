"""アフィリエイトリンクの組み立て。

IDが未設定のときは素のURL（またはリンクなし）になるので、
アフィリエイトの審査前でもサイトはそのまま動き、IDを入れた次の更新から収益リンクに切り替わる。
"""

from __future__ import annotations

from urllib.parse import quote, quote_plus

from .config import Settings


def yahoo_item(url: str, settings: Settings) -> str:
    """Yahoo!ショッピングの商品URL → バリューコマース経由のURL。

    公式の手順（https://developer.yahoo.co.jp/webapi/shopping/affiliate.html）で
    APIに affiliate_id を渡したときに返るURLと同じ形を、ここで組み立てる。
    """
    if not (settings.vc_sid and settings.vc_pid) or not url.startswith("http"):
        return url
    return (
        "https://ck.jp.ap.valuecommerce.com/servlet/referral"
        f"?sid={quote(settings.vc_sid)}&pid={quote(settings.vc_pid)}&vc_url={quote(url, safe='')}"
    )


def rakuten_search(keyword: str, settings: Settings) -> str | None:
    """楽天市場の検索結果ページへのアフィリエイトリンク。IDがなければ表示しない。"""
    if not settings.rakuten_affiliate_id or not keyword:
        return None
    target = "https://search.rakuten.co.jp/search/mall/" + quote(keyword, safe="") + "/"
    enc = quote(target, safe="")
    return f"https://hb.afl.rakuten.co.jp/hgc/{settings.rakuten_affiliate_id}/?pc={enc}&m={enc}"


def amazon_search(keyword: str, settings: Settings) -> str | None:
    """Amazonの検索結果ページへのアソシエイトリンク。タグがなければ表示しない。"""
    if not settings.amazon_tag or not keyword:
        return None
    return f"https://www.amazon.co.jp/s?k={quote_plus(keyword)}&tag={quote(settings.amazon_tag)}"
