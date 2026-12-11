import unittest

from powerlog.specs import (KIND_BATTERY, KIND_PACK, KIND_SOLAR, Brand, brand_of, fits, parse, product_spec, rankable,
                            rated_output)
from powerlog.textutil import normalize


def _s(name: str) -> str:
    return normalize(name).upper()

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
        self.assertNotIn("capacity_wh", product_spec(["A 1024Wh", "B 2048Wh"]))  # 同数なら決めない

    def test_near_values_count_as_one(self):
        # 実例（富士倉 ES-5000PB）: 8500Wh と 8,448Wh は同じ値の書き方違い
        names = ["富士倉 大容量ポータブルバッテリー パワーバッテリー 8500Wh 定格出力5000W ES-5000PB",
                 "富士倉 パワーバッテリー ES-5000PB バッテリー容量8,448Wh",
                 "ES-5000PB 5000Wh 大容量 パワー バッテリー 電源 富士倉"]
        self.assertEqual(product_spec(names)["capacity_wh"], 8448)
        # 実例（エスケイジャパン SKJ-MT1000SB）: 1085Wh×2 と 970Wh・960Wh で本当に割れている → 決めない
        names = ["ポータブル電源 1000W・1085Wh SKJ-MT1000SB", "エスケイジャパン ポータブル電源 1000/970Wh SKJ-MT1000SB",
                 "ポータブル電源 大容量 1000W 1085Wh SKJ-MT1000SB", "ポータブル電源 1000W 大容量 960Wh SKJ-MT1000SB",
                 "(ポイント5倍)エスケイジャパン ポータブル電源 1000/970Wh SKJ-MT1000SB"]
        self.assertNotIn("capacity_wh", product_spec(names))

    def test_model_code_is_not_capacity(self):
        # 実例: コムテックのオゾン発生器「JD2000WH」（WH＝ホワイト）を 2000Wh と読んでいた
        names = ["COMTEC コムテック オゾンサーバー クリーンエイト ポータブル JD2000WH ホワイト",
                 "コムテック クリーンエイト ポータブル ホワイト JD2000WH オゾン 除菌 消臭"]
        self.assertNotIn("capacity_wh", parse(names[0]))
        spec = product_spec(names)
        self.assertTrue(spec.get("not_station"))
        self.assertFalse(rankable(spec))

    def test_set_listings_under_the_same_jan_do_not_vote(self):
        # 実例: DELTA 3800 Gen4 の JAN に、拡張バッテリー・パネルとのセットや別機種の出品が混ざっている
        names = ["EcoFlow DELTA3800Gen4 出力3000W 3763Wh 30.6kg エコフロー 最大11.8kWh ポータブル電源",
                 "DELTA 3 Max Plus 2048Wh 3000W ポータブル電源 大容量 EcoFlow",
                 "EcoFlow DELTA 3800 Gen4 ポータブル電源 3763Wh+1000W Alternator Charger Plus",
                 "EcoFlow DELTA 3800 Gen4 ポータブル電源 3,763Wh+ 400W軽量両面ソーラーパネル 家庭用",
                 "EcoFlow DELTA 3800 Gen4 ポータブル電源 3,763Wh+エクストラバッテリー 2048Wh 家庭用"]
        self.assertEqual(parse(names[3]).get("kind"), KIND_SOLAR)
        self.assertEqual(parse(names[4]).get("kind"), KIND_BATTERY)
        spec = product_spec(names)
        self.assertEqual(spec["capacity_wh"], 3763)
        self.assertNotIn("kind", spec)
        self.assertEqual(spec["output_w"], 3000)
        self.assertFalse(fits(names[1], spec))   # 別機種（2048Wh）の出品
        self.assertFalse(fits(names[4], spec))   # セット品の出品
        self.assertTrue(fits(names[0], spec))
        self.assertTrue(fits("EcoFlow DELTA 3800 Gen4", spec))  # 容量の書いていない出品は残す

    def test_english_expansion_battery(self):
        self.assertEqual(parse("DJI Power Expansion Battery 2000 ポータブル電源 DY0022").get("kind"), KIND_BATTERY)
        self.assertNotIn("kind", parse("ポータブル電源 Expansion Battery対応 1024Wh"))

    def test_watts_of_cables_and_panels_are_not_output(self):
        self.assertIsNone(rated_output(_s("DJI Power 1000 Mini 100W折りたたみ式ソーラーパネルコンボ ポータブル")))
        self.assertEqual(parse("DJI Power 1000 V2 200W折りたたみ式ソーラーパネルコンボ ポータブル電源").get("kind"), KIND_SOLAR)
        self.assertIsNone(rated_output(_s("DJI POWER 1000 Mini 1008Wh 100W巻き取り式USB-Cケーブル内蔵 ホワイト")))
        self.assertIsNone(rated_output(_s("DELTA 3 Max Plus 2048Wh + 1000W Alternator Charger Plus")))
        self.assertEqual(rated_output(_s("ポータブル電源 2048Wh 2400W出力 AC入力調整可能 APP管理")), 2400)
        self.assertEqual(rated_output(_s("ポータブル電源 小型 コンパクト 200W 288Wh アウトドア")), 200)
        self.assertEqual(rated_output(_s("ポータブル電源 Mighty 1000 1016Wh/1000W 自動車バッテリーを充電 静音")), 1000)

    def test_same_name_with_promo_counts_once(self):
        # 同じショップの名前が「【12/8 0時から…】付き」と「なし」で2回入ると、票が割れていた
        names = ["EcoFlow DELTA3800Gen4 出力3000W 3763Wh エコフロー ポータブル電源",
                 "【12/8 0時から 12/14 0時まで】DELTA 3 Max Plus 2048Wh 3000W ポータブル電源 大容量",
                 "新製品 EcoFlow DELTA 3800 Gen4 ポータブル電源 3763Wh+1000W Alternator Charger Plus",
                 "DELTA 3 Max Plus 2048Wh 3000W ポータブル電源 大容量"]
        self.assertEqual(product_spec(names)["capacity_wh"], 3763)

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
