import unittest

from powerlog.specs import KIND_BATTERY, KIND_PACK, KIND_SOLAR, Brand, brand_of, parse, product_spec, rankable

BRANDS = (
    Brand("ecoflow", "EcoFlow", ("EcoFlow", "エコフロー")),
    Brand("jackery", "Jackery", ("Jackery",)),
    Brand("anker", "Anker", ("Anker", "アンカー")),
)


class ParseTest(unittest.TestCase):
    def check(self, name, **expected):
        spec = parse(name)
        for key, value in expected.items():
            self.assertEqual(spec.get(key), value, f"{key}: {name} → {spec}")

    def test_capacity_ignores_expanded_capacity(self):
        self.check(
            "EcoFlow ポータブル電源 DELTA 2 大容量 1024Wh リン酸鉄 AC出力1500W(X-Boost最大2200W) 拡張バッテリーで最大3kWh",
            capacity_wh=1024, output_w=1500, lfp=True, kind=None,
        )
        self.check("ポータブル電源 2048Wh 拡張バッテリー接続で6144Whまで", capacity_wh=2048)
        self.check("ポータブル電源 1024Wh〜3072Wh 拡張可能", capacity_wh=1024)

    def test_capacity_formats(self):
        self.check("【大容量 1,024Wh】ポータブル電源", capacity_wh=1024)
        self.check("ポータブル電源 1.5kWh 家庭用", capacity_wh=1500)
        self.check("ポータブル電源 ５１２Ｗｈ", capacity_wh=512)  # 全角
        self.check("最大容量 2048Wh ポータブル電源", capacity_wh=2048)
        self.check("ポータブル電源 1000 WHITE 512Wh", capacity_wh=512)  # WHITE は容量ではない

    def test_ambiguous_capacity_is_left_out(self):
        self.check("ポータブル電源 1024Wh 2048Wh 選べる", capacity_wh=None)
        self.check("ソーラーパネル 100W 折りたたみ", capacity_wh=None)
        self.check("モバイルバッテリー 20000mAh", capacity_wh=None)

    def test_rated_output(self):
        self.check("Jackery ポータブル電源 1000 New 1070Wh リン酸鉄 定格1500W 瞬間最大3000W", output_w=1500)
        self.check("BLUETTI ポータブル電源 AC180 1152Wh/1800W", output_w=1800)
        self.check("ポータブル電源 1024Wh ソーラー入力500W AC出力1200W", output_w=1200)
        self.check("ポータブル電源 288Wh AC出力300W USB-C PD100W", output_w=300)
        self.check("ポータブル電源 1024Wh 100W USB-C対応", output_w=None)
        self.check("ポータブル電源 1024Wh 1500W 2000W", output_w=None)  # どちらか分からない

    def test_lfp(self):
        self.check("ポータブル電源 LiFePO4 512Wh", lfp=True)
        self.check("ポータブル電源 LFP電池 512Wh", lfp=True)
        self.check("ポータブル電源 512Wh 三元系", lfp=None)

    def test_kinds(self):
        self.check("EcoFlow RIVER 2 Pro ポータブル電源 768Wh + 220W ソーラーパネル セット", kind=KIND_SOLAR)
        self.check("ポータブル電源 1024Wh ソーラーパネル100W付き", kind=KIND_SOLAR)
        self.check("ポータブル電源 1024Wh ソーラーパネル セット", kind=KIND_SOLAR)
        self.check("ポータブル電源 ソーラーパネル対応 1000Wh ソーラー充電", kind=None)
        self.check("DELTA Max専用 エクストラバッテリー 2016Wh", kind=KIND_BATTERY)
        self.check("拡張バッテリー対応 2048Wh ポータブル電源", kind=None)
        self.check("ポータブル電源 500Wh 2台セット", kind=KIND_PACK)


class ProductSpecTest(unittest.TestCase):
    def test_majority_vote(self):
        spec = product_spec(["A 1024Wh", "B 1024Wh リン酸鉄", "C 1000Wh"])
        self.assertEqual(spec["capacity_wh"], 1024)
        self.assertTrue(spec["lfp"])
        self.assertNotIn("capacity_wh", product_spec(["A 1024Wh", "B 1000Wh"]))  # 同数なら決めない

    def test_one_odd_listing_does_not_make_a_set(self):
        names = ["ポータブル電源 1024Wh", "ポータブル電源 1024Wh 定格1500W", "ポータブル電源 1024Wh ソーラーパネル セット"]
        self.assertNotIn("kind", product_spec(names))
        names.append("ポータブル電源 1024Wh + ソーラーパネル 200W")
        self.assertEqual(product_spec(names)["kind"], KIND_SOLAR)

    def test_brand(self):
        self.assertEqual(brand_of(["EcoFlow DELTA 2 1024Wh"], BRANDS), "ecoflow")
        self.assertEqual(product_spec(["DELTA 2 1024Wh"], brand_hint="エコフロー", brands=BRANDS)["brand"], "ecoflow")
        self.assertEqual(brand_of(["名もなきメーカー 1024Wh"], BRANDS), "")

    def test_override_wins(self):
        spec = product_spec(["ポータブル電源 1024Wh"], override={"capacity_wh": 1070, "lfp": True, "output_w": 1500})
        self.assertEqual((spec["capacity_wh"], spec["lfp"], spec["output_w"]), (1070, True, 1500))
        spec = product_spec(["ポータブル電源 1024Wh ソーラーパネル セット"], override={"kind": ""})
        self.assertTrue(rankable(spec))
        self.assertFalse(rankable(product_spec(["ポータブル電源 1024Wh"], override={"exclude": True})))

    def test_rankable(self):
        self.assertTrue(rankable(product_spec(["ポータブル電源 1024Wh"])))
        self.assertFalse(rankable(product_spec(["ポータブル電源 大容量"])))
        self.assertFalse(rankable(product_spec(["ポータブル電源 1024Wh ソーラーパネル セット"])))


if __name__ == "__main__":
    unittest.main()
