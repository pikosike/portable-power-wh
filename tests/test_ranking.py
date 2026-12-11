import unittest
from datetime import date, timedelta

from powerlog.config import Segment
from powerlog.ranking import compute_market, price_index, rank, wh_price, wh_price_text
from powerlog.stats import compute
from powerlog.store import Row

DAY = date(2026, 12, 10)


def history(prices: list[int | None], end: date = DAY) -> list[Row]:
    start = end - timedelta(days=len(prices) - 1)
    return [Row((start + timedelta(days=i)).isoformat(), p, p, 3 if p else 0) for i, p in enumerate(prices)]


class SegmentTest(unittest.TestCase):
    def test_contains(self):
        mid = Segment("mid", "中型", min_wh=500, max_wh=999)
        self.assertTrue(mid.contains({"capacity_wh": 768}))
        self.assertFalse(mid.contains({"capacity_wh": 1024}))
        self.assertFalse(mid.contains({}))
        lfp = Segment("lfp", "リン酸鉄", lfp=True)
        self.assertTrue(lfp.contains({"capacity_wh": 512, "lfp": True}))
        self.assertFalse(lfp.contains({"capacity_wh": 512, "lfp": False}))
        watts = Segment("1500w", "1500W以上", min_output_w=1500)
        self.assertTrue(watts.contains({"capacity_wh": 1024, "output_w": 1800}))
        self.assertFalse(watts.contains({"capacity_wh": 1024}))  # 出力が分からない機種は入れない


class RankTest(unittest.TestCase):
    def setUp(self):
        self.stats = {
            "a": compute(history([60000, 55000])),          # 1024Wh → 53.7円/Wh
            "b": compute(history([30000, 30000])),          # 512Wh → 58.6円/Wh
            "c": compute(history([90000, None])),           # 今日は在庫なし
            "d": compute(history([100000, 98000])),         # 2048Wh → 47.9円/Wh、ただしセット品
        }
        self.specs = {
            "a": {"capacity_wh": 1024, "lfp": True},
            "b": {"capacity_wh": 512},
            "c": {"capacity_wh": 2048},
            "d": {"capacity_wh": 2048, "kind": "solar"},
        }

    def test_wh_price(self):
        self.assertEqual(wh_price(51200, 1024), 50.0)
        self.assertEqual(wh_price_text(50.0), "50.0円/Wh")
        self.assertEqual(wh_price_text(None), "—")

    def test_rank_orders_by_wh_price_and_skips_stale(self):
        r = rank(None, ["a", "b", "c"], self.stats, self.specs, DAY)
        self.assertEqual([e.jan for e in r.entries], ["a", "b"])
        self.assertEqual(r.best.value, 53.7)
        # 昨日の最安は在庫のあった c（90000/2048=43.9）、今日は a
        self.assertEqual([x.min for x in r.rows], [43.9, 53.7])

    def test_market_leaves_out_sets(self):
        m = compute_market([Segment("lfp", "リン酸鉄", lfp=True)], self.stats, self.specs, DAY)
        self.assertNotIn("d", [e.jan for e in m.overall.entries])
        self.assertEqual([e.jan for e in m.segments[0].entries], ["a"])
        self.assertEqual(m.segments[0].rank_of("a"), 1)


class PriceIndexTest(unittest.TestCase):
    def test_index_follows_common_moves(self):
        stats = {f"p{i}": compute(history([10000 * (i + 1), 9000 * (i + 1)])) for i in range(5)}
        rows = price_index(list(stats), stats)
        self.assertEqual([r.min for r in rows], [100.0, 90.0])

    def test_new_products_do_not_move_the_index(self):
        stats = {f"p{i}": compute(history([10000, 10000, 10000])) for i in range(5)}
        stats["new"] = compute(history([500000]))  # 今日から記録を始めた高い機種
        rows = price_index(list(stats), stats)
        self.assertEqual(rows[-1].min, 100.0)

    def test_needs_enough_products(self):
        stats = {f"p{i}": compute(history([10000, 9000])) for i in range(3)}
        self.assertEqual(price_index(list(stats), stats), [])


if __name__ == "__main__":
    unittest.main()
