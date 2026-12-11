import json
import unittest
from urllib.parse import parse_qs, urlsplit

from powerlog.yahoo import ApiError, YahooClient, parse_offers
from tests.helpers import fixture


class ParseTest(unittest.TestCase):
    def test_parse_fixture(self):
        offers = parse_offers(fixture("yahoo_jan.json"))
        self.assertEqual(len(offers), 4)
        o = offers[0]
        self.assertEqual(o.price, 9980)
        self.assertEqual(o.jan, "4006381333931")
        self.assertEqual(o.shop, "ショップA")
        self.assertEqual(o.shipping, 2)
        self.assertEqual(o.shop_reviews, 15000)
        self.assertEqual(o.brand, "Crucial")
        self.assertTrue(o.image.endswith("a_300"))  # exImage を優先
        self.assertEqual(offers[1].image, "https://item-shopping.c.yimg.jp/i/g/b_m")
        self.assertEqual(offers[2].condition, "used")

    def test_parse_tolerates_missing_fields(self):
        offers = parse_offers({"hits": [{"name": "x", "url": "https://a", "price": "1200"}, {"price": 0}]})
        self.assertEqual(len(offers), 1)
        self.assertEqual(offers[0].price, 1200)
        self.assertEqual(offers[0].shop, "")
        self.assertEqual(parse_offers({}), [])


class FakeOpener:
    def __init__(self, responses):
        self.responses = list(responses)
        self.urls = []

    def __call__(self, url, timeout):
        self.urls.append(url)
        status, payload = self.responses.pop(0)
        body = json.dumps(payload).encode() if isinstance(payload, dict) else payload
        return status, body


def make_client(responses):
    opener = FakeOpener(responses)
    sleeps = []
    client = YahooClient("APPID", interval=1.0, opener=opener, sleep=sleeps.append, monotonic=lambda: 0.0,
                         log=lambda m: None)
    return client, opener, sleeps


class ClientTest(unittest.TestCase):
    def test_requires_app_id(self):
        with self.assertRaises(ApiError) as cm:
            YahooClient("")
        self.assertTrue(cm.exception.fatal)

    def test_builds_query(self):
        client, opener, _ = make_client([(200, {"hits": []})])
        client.search(jan_code="4006381333931", in_stock=True, price_from=None, sort="+price")
        q = parse_qs(urlsplit(opener.urls[0]).query)
        self.assertEqual(q["appid"], ["APPID"])
        self.assertEqual(q["in_stock"], ["true"])
        self.assertEqual(q["sort"], ["+price"])
        self.assertNotIn("price_from", q)
        self.assertTrue(opener.urls[0].startswith("https://shopping.yahooapis.jp/ShoppingWebService/V3/itemSearch?"))

    def test_retries_rate_limit(self):
        client, opener, sleeps = make_client([(429, b"Too Many Requests"), (200, {"hits": [1]})])
        self.assertEqual(client.search(query="x"), {"hits": [1]})
        self.assertEqual(client.requests, 2)
        self.assertEqual(client.errors, 0)
        self.assertIn(5, sleeps)  # 1回目の再試行は5秒待つ

    def test_gives_up_after_retries(self):
        client, _, _ = make_client([(503, b"")] * 4)
        with self.assertRaises(ApiError) as cm:
            client.search(query="x")
        self.assertFalse(cm.exception.fatal)
        self.assertEqual(client.errors, 1)

    def test_auth_error_on_first_call_is_fatal(self):
        client, _, _ = make_client([(403, b"invalid appid")])
        with self.assertRaises(ApiError) as cm:
            client.search(query="x")
        self.assertTrue(cm.exception.fatal)

    def test_auth_error_after_success_is_not_fatal(self):
        client, _, _ = make_client([(200, {"hits": []}), (403, b"limit")])
        client.search(query="a")
        with self.assertRaises(ApiError) as cm:
            client.search(query="b")
        self.assertFalse(cm.exception.fatal)

    def test_paces_requests(self):
        clock = [0.0]
        sleeps = []

        def sleep(sec):
            sleeps.append(sec)
            clock[0] += sec

        client = YahooClient("APPID", interval=1.1, opener=FakeOpener([(200, {})] * 3),
                             sleep=sleep, monotonic=lambda: clock[0], log=lambda m: None)
        for _ in range(3):
            client.search(query="x")
        self.assertEqual(len(sleeps), 2)
        self.assertTrue(all(abs(s - 1.1) < 1e-9 for s in sleeps))


if __name__ == "__main__":
    unittest.main()
