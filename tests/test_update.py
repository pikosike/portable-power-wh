import dataclasses
import tempfile
import unittest
from datetime import date
from pathlib import Path

from powerlog.store import Store
from powerlog.update import RAW_NAMES_KEPT, filter_offers, find_candidates, run_update
from powerlog.yahoo import parse_offers
from tests.helpers import FakeClient, ean13, hit, settings

DAY = date(2026, 12, 10)
QUERY = "ポータブル電源"

GOOD = ean13("458000000001")
GOOD2 = ean13("458000000002")
SOLAR_SET = ean13("458000000003")
NO_WH = ean13("458000000004")
PANEL = ean13("458000000005")


def discovery_hits():
    return [
        hit(GOOD, 59800, name="EcoFlow ポータブル電源 デモ 1024Wh リン酸鉄 定格1500W", reviews=500, shop="a"),
        hit(GOOD, 61000, name="【送料無料】EcoFlow ポータブル電源 デモ 1024Wh", reviews=20, shop="b"),
        hit(GOOD2, 39800, name="Jackery ポータブル電源 デモ 768Wh", reviews=100),
        hit(SOLAR_SET, 89800, name="ポータブル電源 1024Wh + 200W ソーラーパネル セット", reviews=900),
        hit(NO_WH, 49800, name="ポータブル電源 大容量 家庭用 蓄電池", reviews=800),
        hit(PANEL, 19800, name="ソーラーパネル 200W 折りたたみ ポータブル電源用", reviews=700),
        hit(ean13("458000000006"), 29800, name="ポータブル電源 512Wh 中古", reviews=999),
    ]


class FilterOffersTest(unittest.TestCase):
    def test_keeps_matching_new_offers(self):
        payload = {"hits": [
            hit(GOOD, 60000), hit(GOOD, 58000), hit(GOOD, 20000),  # 20000 は外れ値
            hit(GOOD, 50000, condition="used"), hit(GOOD2, 40000), hit(GOOD, 55000, in_stock=False),
            hit(GOOD, 57000, name="ポータブル電源 1024Wh 訳あり"),
        ]}
        kept = filter_offers(parse_offers(payload), GOOD, settings().discovery.exclude_words)
        self.assertEqual([o.price for o in kept], [58000, 60000])

    def test_drops_offers_that_contradict_the_spec(self):
        # 同じJANで、別の機種（2048Wh）やソーラーパネルとのセットが出品されていても最安値に使わない
        spec = {"capacity_wh": 3763}
        payload = {"hits": [
            hit(GOOD, 400000, name="DELTA 3800 Gen4 ポータブル電源 3763Wh"),
            hit(GOOD, 420000, name="DELTA 3800 Gen4 ポータブル電源"),
            hit(GOOD, 230000, name="DELTA 3 Max Plus 2048Wh ポータブル電源"),
            hit(GOOD, 520000, name="DELTA 3800 Gen4 3,763Wh+ 400W軽量両面ソーラーパネル"),
        ]}
        kept = filter_offers(parse_offers(payload), GOOD, spec=spec)
        self.assertEqual([o.price for o in kept], [400000, 420000])
        # 全部が食い違うときは、仕様のほうを疑って除かない
        only_other = {"hits": [hit(GOOD, 230000, name="DELTA 3 Max Plus 2048Wh ポータブル電源")]}
        self.assertEqual(len(filter_offers(parse_offers(only_other), GOOD, spec=spec)), 1)


class DiscoveryTest(unittest.TestCase):
    def test_only_power_stations_with_capacity(self):
        client = FakeClient(by_query={QUERY: discovery_hits()})
        found, rejected = find_candidates(settings(), client, set(), (QUERY,))
        self.assertEqual([c["jan"] for c in found], [GOOD, GOOD2])
        self.assertEqual(rejected, 3)  # セット品・容量なし・ソーラーパネル単体
        self.assertEqual(found[0]["spec"]["capacity_wh"], 1024)
        self.assertEqual(found[0]["spec"]["brand"], "ecoflow")
        self.assertEqual(len(found[0]["raw_names"]), 2)

    def test_run_update_adds_and_records(self):
        s = settings()
        s.discovery = dataclasses.replace(s.discovery, queries=(QUERY,))
        client = FakeClient(
            by_query={QUERY: discovery_hits()},
            by_jan={
                GOOD: [hit(GOOD, 59800, shop="a"), hit(GOOD, 61000, shop="b", name="別の書き方 1024Wh 定格1500W")],
                GOOD2: [],
            },
        )
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp))
            summary = run_update(s, store, client, today=DAY, log=lambda m: None)
            self.assertEqual(summary.added, 2)
            self.assertEqual(summary.recorded, 1)
            self.assertEqual(summary.missing, 1)
            self.assertEqual(store.history(GOOD)[-1].min, 59800)
            self.assertIn("別の書き方 1024Wh 定格1500W", store.products[GOOD]["raw_names"])
            self.assertLessEqual(len(store.products[GOOD]["raw_names"]), RAW_NAMES_KEPT)
            self.assertEqual(store.products[GOOD2]["missing_days"], 1)
            reloaded = Store(Path(tmp)).load()
            self.assertEqual(set(reloaded.products), {GOOD, GOOD2})
            self.assertEqual(reloaded.runs[-1]["added"], 2)

    def test_respects_limits_and_exclusions(self):
        s = settings(new_products_per_run=1, overrides={GOOD: {"exclude": True}})
        s.discovery = dataclasses.replace(s.discovery, queries=(QUERY,))
        client = FakeClient(by_query={QUERY: discovery_hits()})
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp))
            run_update(s, store, client, today=DAY, log=lambda m: None)
            self.assertEqual(list(store.products), [GOOD2])

    def test_retires_after_missing_days(self):
        s = settings(retire_after_missing_days=2)
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp))
            store.products[GOOD] = {"jan": GOOD, "name": "x ポータブル電源 1024Wh", "status": "active", "missing_days": 1}
            run_update(s, store, FakeClient(), discover_enabled=False, today=DAY, log=lambda m: None)
            self.assertEqual(store.products[GOOD]["status"], "retired")

    def test_fatal_error_stops_and_saves(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp))
            summary = run_update(settings(), store, FakeClient(fatal=True), today=DAY, log=lambda m: None)
            self.assertIn("403", summary.fatal)
            self.assertTrue((Path(tmp) / "runs.json").is_file())


if __name__ == "__main__":
    unittest.main()
