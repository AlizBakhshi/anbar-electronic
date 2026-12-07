"""تست‌های جستجو در سایت‌ها (بدون اینترنت).

اجرا:   python -m unittest discover -s tests -v
- تست‌های توابع کمکی: یکدست‌سازی عبارت، مرتب‌سازی مرتبط بودن، تطبیق کلمه‌ها.
- تست‌های پارسرها روی پاسخ‌های ضبط‌شده‌ی واقعی (tests/fixtures/*.json) — اگر سایتی ظاهرش را عوض کند
  و پاسخ تازه ضبط شود، این تست‌ها نشان می‌دهند کدام سایت دیگر درست خوانده نمی‌شود.
  ضبط دوباره:  python tests/record_fixtures.py
"""
import glob
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

import requests  # noqa: E402

import site_search as ss  # noqa: E402
from replay import ReplaySession  # noqa: E402


def R(query, pn, desc=""):
    return ss.rank(query, {"part_number": pn, "description": desc})


class Helpers(unittest.TestCase):
    def test_normalize_query(self):
        self.assertEqual(ss.normalize_query("  سيم   لحيم "), "سیم لحیم")
        self.assertEqual(ss.normalize_query("NE۵۵۵"), "NE555")
        self.assertEqual(ss.normalize_query("«LM317»"), "LM317")
        self.assertEqual(ss.normalize_query("   "), "")

    def test_parse_number(self):
        self.assertEqual(ss.parse_number("۱۲,۵۰۰ ریال"), 12500)
        self.assertEqual(ss.parse_number("1٬207٬360"), 1207360)
        self.assertEqual(ss.parse_number("$0.0449"), 0.0449)
        self.assertIsNone(ss.parse_number("ناموجود"))

    def test_norm_keeps_decimal(self):
        self.assertNotEqual(ss.norm("LCD 2.8"), ss.norm("LCD 2*8"))
        self.assertEqual(ss.norm("AMS1117-3.3"), ss.norm("ams1117 3.3"))

    def test_rank_part_numbers(self):
        self.assertEqual(R("NE555", "NE555"), 0)
        self.assertEqual(R("ne555", "NE555"), 0)
        self.assertEqual(R("NE555", "NE555P"), 1)
        self.assertEqual(R("NE555", "ماژول تایمر NE555"), 2)        # ماژول بعد از خود قطعه
        self.assertEqual(R("NE555", "X", "تراشه تایمر NE555 پکیج DIP"), 2)
        self.assertEqual(R("NE555", "LM317"), 3)
        self.assertEqual(R("ATMEGA328P-AU", "ATMEGA328PAU"), 0)

    def test_rank_multi_word(self):
        self.assertEqual(R("lcd 2.8", "HS28", "2.8 320x240 ST7789 SPI LCD"), 2)
        self.assertEqual(R("lcd 2.8", "LCD 2*8 آبی"), 3)
        self.assertEqual(R("lcd 2.8", "X", "LCD 12.8 inch"), 3)
        self.assertEqual(R("lcd 2.8", "X", "TLCDWTW 2.8V LED"), 3)           # lcd وسط پارت نامبر
        self.assertEqual(R("lcd 2.8", "X", "نمایشگر TFT لمسی 2.8 اینچ"), 2)  # هم‌معنی فارسی
        self.assertEqual(R("10k 0603", "RC0603FR-0710KL", "100mW 10kΩ 0603 Thick Film"), 2)

    def test_rank_persian(self):
        self.assertEqual(R("اسپری", "اسپری چرب ناهید"), 2)
        self.assertEqual(R("اسپری چرب", "اسپری خشک"), 3)

    def test_values(self):
        self.assertEqual(R("10k 0603", "x", "مقاومت 10 کیلو اهم 0603"), 2)
        self.assertEqual(R("10k 0603", "x", "10K OHM 1% 0603"), 2)
        self.assertEqual(R("10k 0603", "x", "100k 0603"), 3)
        self.assertEqual(R("100nf 0805", "x", "خازن 100 نانو 0805"), 2)
        self.assertEqual(R("100uf 25v", "x", "خازن 100µF 25V"), 2)
        self.assertEqual(R("100uf 25v", "x", "1000uf 25v"), 3)

    def test_package_in_rank(self):
        r = {"part_number": "LM7805", "description": "regulator", "package": "TO-220", "manufacturer": "", "note": ""}
        self.assertEqual(ss.rank("LM7805 TO-220", r), 2)

    def test_anchor_token(self):
        self.assertEqual(ss._anchor_token("TL431 SOT-23"), "tl431")
        self.assertEqual(ss._anchor_token("sot-23 tl431"), "tl431")
        self.assertEqual(ss._anchor_token("ATMEGA328P TQFP-32"), "atmega328p")
        self.assertIsNone(ss._anchor_token("10k 0603"))
        self.assertIsNone(ss._anchor_token("NE555"))

    def test_dedupe_and_clean(self):
        a = ss._result("x", part_number=" NE555\n", url="https://a.ir/p/1", description="a&amp;b\xa0c")
        b = ss._result("x", part_number="NE555", url="https://a.ir/p/1/")
        self.assertEqual(a["part_number"], "NE555")
        self.assertEqual(a["description"], "a&b c")
        self.assertEqual(len(ss._dedupe([a, b])), 1)
        # شناسه‌ی محصول در ?… (اسکای‌تک) — دو محصول جدا هستند
        c = ss._result("x", url="https://skytech.ir/product_details.aspx?ID_Parts=441&NE555DR")
        d = ss._result("x", url="https://skytech.ir/product_details.aspx?ID_Parts=27796&NE555")
        self.assertEqual(len(ss._dedupe([c, d])), 2)
        self.assertIsNone(ss._result("x", price=0)["price"])
        self.assertEqual(ss._result("x", tiers=[(1, 0), (10, 500)])["price"], 500)

    def test_latin_part(self):
        self.assertEqual(ss.latin_part("تراشه تایمر NE555 پکیج DIP", "NE555"), "NE555")
        self.assertEqual(ss.latin_part("اسپری چرب 200ml", "اسپری"), "اسپری چرب 200ml")

    def test_transient(self):
        self.assertTrue(ss._transient(requests.ConnectionError()))
        e = requests.HTTPError()
        e.response = type("R", (), {"status_code": 503})()
        self.assertTrue(ss._transient(e))
        e.response.status_code = 404
        self.assertFalse(ss._transient(e))


class RecordedSites(unittest.TestCase):
    """هر فایل fixture: پاسخ‌های ضبط‌شده‌ی یک (سایت، عبارت) + خلاصه‌ی نتیجه‌ی درست در زمان ضبط."""

    def test_fixtures(self):
        files = sorted(glob.glob(os.path.join(HERE, "fixtures", "*.json")))
        if not files:   # پاسخ‌های ضبط‌شده در مخزن عمومی نیستند (کپی صفحه‌های سایت‌ها)؛ اول ضبط کنید
            self.skipTest("fixture ضبط‌شده‌ای نیست — اول: python tests/record_fixtures.py")
        for path in files:
            with open(path, encoding="utf-8") as f:
                fx = json.load(f)
            with self.subTest(site=fx["site"], query=fx["query"]):
                rows = ss.SITE_BY_KEY[fx["site"]]["fn"](fx["query"], ReplaySession(fx["responses"]))
                got = [ss.snapshot(r) for r in rows]
                self.assertEqual(len(got), len(fx["expected"]), "تعداد نتیجه عوض شده")
                self.assertEqual(got, fx["expected"])
                for r in rows:
                    self.assertTrue(r["part_number"].strip())
                    self.assertTrue(r["url"].startswith("http"))
                    if r["price"] is not None and r["currency"] == "toman":
                        self.assertGreater(r["price"], 50)


if __name__ == "__main__":
    unittest.main()
