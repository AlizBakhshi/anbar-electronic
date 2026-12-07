"""ضبط پاسخ واقعی سایت‌ها برای تست‌های آفلاین (tests/fixtures).

    python tests/record_fixtures.py              همه‌ی سایت‌ها
    python tests/record_fixtures.py lion eca     فقط این سایت‌ها

بعد از ضبط، نتیجه‌ی پارس شدن را با چشم بررسی کنید؛ همین نتیجه «درست» فرض می‌شود.
"""
import hashlib
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

import site_search as ss  # noqa: E402
from replay import RecordingSession  # noqa: E402

# برای هر سایت یک عبارت «پارت نامبر» و یک عبارت دیگر (چندکلمه‌ای یا فارسی) که آن سایت نتیجه دارد
QUERIES = {
    "lion": ["NE555", "ATMEGA328P"], "skytech": ["NE555", "LM7805", "DRV8462DDVR"], "javan": ["NE555", "اسپری"],
    "eca": ["NE555", "اسپری"], "caferobot": ["NE555", "lcd 2.8"], "roboeq": ["NE555", "اسپری"],
    "merqc": ["NE555", "اسپری"], "voltatech": ["NE555", "اسپری"], "ickala": ["ATMEGA328P"],
    "buybest": ["NE555", "ATMEGA328P"], "kavir": ["ILI9341"], "lcsc": ["NE555", "lcd 2.8"],
}


def main(sites):
    out_dir = os.path.join(HERE, "fixtures")
    os.makedirs(out_dir, exist_ok=True)
    for site in sites:
        for q in QUERIES[site]:
            store = {}
            rows = ss.SITE_BY_KEY[site]["fn"](q, RecordingSession(store))
            name = f"{site}_{ss.norm(q) or hashlib.md5(q.encode()).hexdigest()[:6]}.json"
            fx = {"site": site, "query": q, "responses": store, "expected": [ss.snapshot(r) for r in rows]}
            with open(os.path.join(out_dir, name), "w", encoding="utf-8") as f:
                json.dump(fx, f, ensure_ascii=False, indent=0)
            print(f"{site:10} {q:12} {len(rows):3} نتیجه -> {name}")


if __name__ == "__main__":
    main(sys.argv[1:] or list(QUERIES))
