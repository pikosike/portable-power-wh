import unittest

from powerlog.textutil import clean_name, model_number, pick_name, search_keyword, valid_jan, yen, yen_signed


class CleanNameTest(unittest.TestCase):
    def test_removes_promotions(self):
        raw = "【送料無料】Crucial クルーシャル P3 Plus 1TB NVMe M.2 SSD CT1000P3PSSD8JP 国内正規品 ポイント5倍 ★"
        name = clean_name(raw)
        self.assertNotIn("送料無料", name)
        self.assertNotIn("ポイント", name)
        self.assertNotIn("正規品", name)
        self.assertNotIn("★", name)
        self.assertIn("CT1000P3PSSD8JP", name)
        self.assertTrue(name.startswith("Crucial"))

    def test_normalizes_full_width(self):
        self.assertEqual(clean_name("ＳＳＤ　１ＴＢ"), "SSD 1TB")

    def test_keeps_spec_brackets_but_drops_promo_brackets(self):
        name = clean_name("メモリ DDR5-5600 [16GBx2] (国内正規品) (2枚組)")
        self.assertIn("[16GBx2]", name)
        self.assertIn("(2枚組)", name)
        self.assertNotIn("国内", name)

    def test_truncates_long_names(self):
        name = clean_name("あ" * 50 + " " + "い" * 50, max_len=80)
        self.assertLessEqual(len(name), 80)

    def test_pick_name_prefers_clean_short(self):
        names = [
            "【送料無料】Crucial P3 Plus 1TB CT1000P3PSSD8JP 国内正規品 5年保証 ポイント10倍",
            "Crucial P3 Plus 1TB CT1000P3PSSD8JP",
            "CT1000",
        ]
        self.assertEqual(pick_name(names), "Crucial P3 Plus 1TB CT1000P3PSSD8JP")


class JanTest(unittest.TestCase):
    def test_valid_codes(self):
        self.assertTrue(valid_jan("4006381333931"))
        self.assertTrue(valid_jan("73513537"))

    def test_invalid_codes(self):
        self.assertFalse(valid_jan("4006381333932"))  # チェックディジット違い
        self.assertFalse(valid_jan("0000000000000"))
        self.assertFalse(valid_jan("12345"))
        self.assertFalse(valid_jan(None))
        self.assertFalse(valid_jan("40063813339a1"))

    def test_instore_codes_rejected_by_default(self):
        from tests.helpers import ean13

        code = ean13("201234567890")
        self.assertFalse(valid_jan(code))
        self.assertTrue(valid_jan(code, allow_instore=True))


class KeywordTest(unittest.TestCase):
    def test_model_number(self):
        self.assertEqual(model_number("Crucial P3 Plus 1TB NVMe PCIe4.0 M.2 SSD CT1000P3PSSD8JP"), "CT1000P3PSSD8JP")
        self.assertIsNone(model_number("DDR5-5600 16GBx2 デスクトップ用 PC5-44800"))

    def test_search_keyword_uses_brand_and_model(self):
        self.assertEqual(search_keyword("P3 Plus 1TB CT1000P3PSSD8JP", "Crucial"), "Crucial CT1000P3PSSD8JP")

    def test_search_keyword_falls_back_to_name(self):
        kw = search_keyword("デスクトップ用 メモリ 16GB 2枚組 とても長い商品名がここに続きます 追加の説明文")
        self.assertLessEqual(len(kw), 40)
        self.assertTrue(kw.startswith("デスクトップ用"))


class FormatTest(unittest.TestCase):
    def test_yen(self):
        self.assertEqual(yen(12345), "12,345円")
        self.assertEqual(yen(None), "—")
        self.assertEqual(yen_signed(-1200), "−1,200円")
        self.assertEqual(yen_signed(300), "+300円")


if __name__ == "__main__":
    unittest.main()
