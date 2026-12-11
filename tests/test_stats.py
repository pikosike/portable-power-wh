import unittest
from datetime import date, timedelta

from powerlog.stats import compute, summary_sentences
from powerlog.store import Row


def rows_from(values, start=date(2026, 1, 1)):
    return [
        Row((start + timedelta(days=i)).isoformat(), v, v, 5 if v is not None else 0)
        for i, v in enumerate(values)
    ]


class StatsTest(unittest.TestCase):
    def test_collecting_until_seven_days(self):
        s = compute(rows_from([1000, 1010, 990]))
        self.assertEqual(s.signal, "collecting")
        self.assertEqual(s.current, 990)
        self.assertEqual(s.change, -20)

    def test_record_low_needs_two_weeks(self):
        values = [1000 + (i % 3) * 10 for i in range(20)] + [950]
        s = compute(rows_from(values))
        self.assertEqual(s.signal, "record_low")
        self.assertTrue(s.new_low)
        self.assertEqual(s.low, 950)

    def test_low30_when_history_short(self):
        values = [1000, 1010, 1020, 1000, 1010, 1020, 1000, 1010, 990]
        s = compute(rows_from(values))
        self.assertEqual(s.signal, "low30")
        self.assertFalse(s.new_low)  # 14日未満は「記録更新」としない

    def test_above_average(self):
        values = [1000] * 20 + [1100]
        s = compute(rows_from(values))
        self.assertEqual(s.signal, "above_avg")

    def test_unavailable_when_latest_missing(self):
        s = compute(rows_from([1000] * 10 + [None]))
        self.assertEqual(s.signal, "unavailable")
        self.assertFalse(s.available)
        self.assertEqual(s.current, 1000)  # 最後に確認できた価格は残る

    def test_drop_detection(self):
        values = [1000] * 10 + [900]
        rows = rows_from(values)
        s = compute(rows)
        latest = date.fromisoformat(rows[-1].date)
        self.assertTrue(s.is_drop(latest))
        self.assertFalse(s.is_drop(latest + timedelta(days=1)))  # 最新の更新で取れていなければ対象外

    def test_small_change_is_not_drop(self):
        rows = rows_from([1000] * 10 + [990])
        s = compute(rows)
        self.assertFalse(s.is_drop(date.fromisoformat(rows[-1].date)))

    def test_empty(self):
        s = compute([])
        self.assertEqual(s.observed, [])
        self.assertTrue(summary_sentences("x", s))

    def test_summary_mentions_range(self):
        s = compute(rows_from([1000, 1200, 1100, 1050, 1000, 980, 1010, 990]))
        text = "".join(summary_sentences("商品", s))
        self.assertIn("980円〜1,200円", text)


if __name__ == "__main__":
    unittest.main()
