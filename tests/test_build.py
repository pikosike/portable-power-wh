import json
import re
import tempfile
import unittest
import xml.etree.ElementTree as ET
from datetime import date
from pathlib import Path

from powerlog.check import check_site
from powerlog.config import ConfigError, load_settings
from powerlog.demo import make_demo
from powerlog.site.build import BuildError, build_site
from powerlog.site.pages import Linker
from powerlog.store import Store
from tests.helpers import ROOT, settings

DAY = date(2026, 12, 10)
BASE = "https://example.github.io/power/"


class LinkerTest(unittest.TestCase):
    def test_relative_links(self):
        L = Linker("p/123/", site_url="https://x.example/sub/")
        self.assertEqual(L(""), "../../")
        self.assertEqual(L("ranking/lfp/"), "../../ranking/lfp/")
        self.assertEqual(L("assets/style.css"), "../../assets/style.css")
        self.assertEqual(L.abs("p/123/"), "https://x.example/sub/p/123/")

    def test_local_links_point_to_files(self):
        L = Linker("", site_url="https://x.example/", pretty=False)
        self.assertEqual(L("ranking/"), "ranking/index.html")


class ConfigTest(unittest.TestCase):
    def test_real_config_loads(self):
        s = settings()
        self.assertTrue(s.discovery.queries)
        self.assertTrue(s.segments)
        self.assertTrue(s.brands)

    def test_bad_override_is_reported(self):
        text = (ROOT / "config.toml").read_text(encoding="utf-8") + '\n[products."4580000000000"]\ncapacity = 1\n'
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.toml"
            path.write_text(text, encoding="utf-8")
            with self.assertRaises(ConfigError):
                load_settings(path, env={})


class BuildTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.tmp.name)
        cls.data = cls.root / "data"
        make_demo(settings(), cls.data, today=DAY)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def build(self, name, *, demo=False, pretty=True, **overrides):
        out = self.root / name
        status = build_site(settings(**overrides), self.data, out, pretty=pretty, demo=demo, log=lambda m: None)
        return out, status

    def test_site_has_no_broken_links(self):
        for pretty in (True, False):
            out, _ = self.build(f"site-{pretty}", pretty=pretty)
            self.assertEqual(check_site(out), [])

    def test_pages_for_rankings_and_brands(self):
        out, status = self.build("pages")
        s = settings()
        self.assertTrue((out / "ranking" / "index.html").is_file())
        for seg in s.segments:
            self.assertTrue((out / "ranking" / seg.slug / "index.html").is_file(), seg.slug)
        self.assertTrue((out / "brand" / "ecoflow" / "index.html").is_file())
        self.assertGreater(status["ranked_today"], 10)
        self.assertIsNotNone(status["best_wh_price"]["all"])
        self.assertIsNotNone(status["price_index"])
        html = (out / "ranking" / "index.html").read_text(encoding="utf-8")
        self.assertIn('data-unit="円/Wh"', html)
        self.assertIn('id="market"', html)

    def test_sets_are_not_ranked(self):
        out, _ = self.build("sets")
        store = Store(self.data).load()
        solar = next(j for j, p in store.products.items() if "ソーラーパネル" in p["name"])
        ranking = (out / "ranking" / "index.html").read_text(encoding="utf-8")
        self.assertNotIn(f"p/{solar}/", ranking)
        page = (out / "p" / solar / "index.html").read_text(encoding="utf-8")
        self.assertIn("ランキングには入れていません", page)

    def test_demo_is_hidden_from_search_engines(self):
        out, _ = self.build("demo", demo=True)
        self.assertIn("Disallow: /", (out / "robots.txt").read_text(encoding="utf-8"))
        home = (out / "index.html").read_text(encoding="utf-8")
        self.assertIn('content="noindex,follow"', home)
        self.assertIn("架空のデータ", home)
        self.assertEqual(len(list(ET.parse(out / "sitemap.xml").getroot())), 0)

    def test_sitemap_skips_thin_pages(self):
        out, status = self.build("real")
        locs = [e[0].text for e in ET.parse(out / "sitemap.xml").getroot()]
        self.assertIn(BASE, locs)
        self.assertIn(BASE + "ranking/", locs)
        products = [u for u in locs if "/p/" in u]
        self.assertEqual(len(products), status["indexed_products"])
        self.assertLess(status["indexed_products"], status["products"])
        for page in (out / "p").iterdir():
            html = (page / "index.html").read_text(encoding="utf-8")
            indexed = f"{BASE}p/{page.name}/" in locs
            self.assertEqual('content="noindex,follow"' not in html, indexed, page.name)

    def test_required_notices(self):
        out, _ = self.build("notices")
        for page in ("index.html", "ranking/index.html", "about/index.html"):
            html = (out / page).read_text(encoding="utf-8")
            self.assertIn("【PR】", html)  # ステマ規制への対応（広告であることの表示）
            self.assertIn('<a href="https://developer.yahoo.co.jp/sitemap/">', html)  # APIのクレジット表示

    def test_affiliate_links_follow_settings(self):
        out, _ = self.build("plain")
        joined = "".join(p.read_text(encoding="utf-8") for p in (out / "p").glob("*/index.html"))
        self.assertNotIn("valuecommerce", joined)
        self.assertNotIn("hb.afl.rakuten.co.jp", joined)
        self.assertNotIn("amazon.co.jp", joined)

        out, _ = self.build("aff", vc_sid="111", vc_pid="222", rakuten_affiliate_id="aaaa.bbbb.cccc.dddd",
                            amazon_tag="test-22")
        htmls = [p.read_text(encoding="utf-8") for p in (out / "p").glob("*/index.html")]
        joined = "".join(htmls)
        self.assertIn("https://ck.jp.ap.valuecommerce.com/servlet/referral?sid=111&amp;pid=222&amp;vc_url=https%3A%2F%2Fexample.com", joined)
        self.assertIn("https://hb.afl.rakuten.co.jp/hgc/aaaa.bbbb.cccc.dddd/?pc=https%3A%2F%2Fsearch.rakuten.co.jp", joined)
        self.assertIn("tag=test-22", joined)
        ranking = (out / "ranking" / "index.html").read_text(encoding="utf-8")
        self.assertIn("valuecommerce", ranking)  # ランキングの「ショップで見る」も収益リンク
        self.assertIn("Amazonのアソシエイトとして", (out / "privacy" / "index.html").read_text(encoding="utf-8"))

    def test_product_page_contents(self):
        out, _ = self.build("product")
        html = max((p.read_text(encoding="utf-8") for p in (out / "p").glob("*/index.html")), key=len)
        self.assertIn('class="chart"', html)
        self.assertIn("1Whあたり", html)
        self.assertIn('"@type":"BreadcrumbList"', html)
        self.assertRegex(html, r"通販最安値（\d{4}年\d+月\d+日時点・税込）")

    def test_overrides_apply(self):
        store = Store(self.data).load()
        jan = sorted(store.products)[0]
        out, _ = self.build("override", overrides={jan: {"exclude": True}})
        self.assertFalse((out / "p" / jan).exists())
        other = sorted(store.products)[1]
        out, _ = self.build("rename", overrides={other: {"name": "直した名前 1024Wh"}})
        self.assertIn("直した名前 1024Wh", (out / "p" / other / "index.html").read_text(encoding="utf-8"))

    def test_refuses_to_wipe_foreign_folder(self):
        target = self.root / "precious"
        target.mkdir()
        (target / "important.txt").write_text("x", encoding="utf-8")
        with self.assertRaises(BuildError):
            build_site(settings(), self.data, target, log=lambda m: None)
        self.assertTrue((target / "important.txt").exists())

    def test_empty_data_builds(self):
        out = self.root / "empty-out"
        status = build_site(settings(), self.root / "no-data", out, log=lambda m: None)
        self.assertEqual(status["products"], 0)
        self.assertEqual(check_site(out), [])
        self.assertIn("まだ価格データがありません", (out / "index.html").read_text(encoding="utf-8"))

    def test_feed_and_status(self):
        out, status = self.build("feed")
        ns = {"a": "http://www.w3.org/2005/Atom"}
        entries = ET.parse(out / "feed.xml").getroot().findall("a:entry", ns)
        self.assertEqual(len(entries), min(30, status["drops_today"]))
        self.assertTrue(all(re.match(r"tag:example\.github\.io,", e.find("a:id", ns).text) for e in entries))
        saved = json.loads((out / "status.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["products"], status["products"])


if __name__ == "__main__":
    unittest.main()
