"""تطبیق اقلام سفارش فروشگاه‌ها با قطعه‌های انبار، تا ورود سفارش قطعه‌ی تکراری نسازد.

هر فروشگاه اسم قطعه را جور خودش می‌نویسد (جوان: «330UF 16V-6.3*12-105C-GREEN»، انبار: «Capacitor 330uF 16V 6.3x12»).
ترتیب تطبیق:
  ۱) پارت نامبر یکسان                       → قطعی
  ۲) انتخاب قبلی کاربر (order_aliases)       → قطعی
  ۳) همان محصول سایت (لینک/شناسه‌ی محصول، یا پارت نامبر لیون قطعه) → قطعی
  ۴) قطعه‌ی عمومی با نوع + مقدار + پکیج/ابعاد/ولتاژ یکسان → پیشنهاد (بررسی لازم)
  ۵) پارت نامبر شبیه                        → فقط پیشنهاد، انتخاب نمی‌شود
"""
import difflib
import re

import bom_match as bm
import passive_match as pm
import suppliers

SURE = ("exact", "alias", "same")


def _num(v):
    return f"{float(v):g}"


def generic_label(name, desc=""):
    """نام عمومی به سبک انبار از اسم فروشگاه، یا None.
    '330UF 16V-6.3*12-105C-GREEN' -> 'Capacitor 330uF 16V Electrolytic 6.3x12'
    'RESISTOR 1KOHMS 0402 5%'    -> 'Resistor 1KΩ 0402 5%'"""
    t = (name or "").upper().replace("µ", "U").replace("Μ", "U").replace(",", ".")
    low = f"{name} {desc}".lower()
    pkg = pm.pkg_of(t)
    volt = re.search(r"(\d+(?:\.\d+)?)\s*V(?:DC)?\b", t)
    vtxt = f" {_num(volt.group(1))}V" if volt else ""
    dims = re.search(r"(\d+(?:\.\d+)?)\s*[*X×]\s*(\d+(?:\.\d+)?)", t)
    m = re.search(r"(\d+(?:\.\d+)?)\s*([PNU])F\b", t)
    if m and not re.search(r"\b(LED|DIODE|IC)\b", t):
        v = f"{_num(m.group(1))}{m.group(2).lower()}F"
        if "TANT" in t or "تانتال" in low:
            case = re.search(r"\b(?:CASE\s*)?([A-E])\b", t)
            return f"Capacitor {v}{vtxt} Tantal " + (case.group(1) if case else pkg or "")
        if re.search(r"MKT|FILM|POLYESTER|پلی", t + low):
            return f"Capacitor {v}{vtxt} MKT"
        if dims and not pkg or re.search(r"ELECTRO|105C|85C|الکترولیت", t + low):
            return f"Capacitor {v}{vtxt} Electrolytic" + (f" {_num(dims.group(1))}x{_num(dims.group(2))}" if dims else "")
        return f"Capacitor {v}{vtxt}" + (f" {pkg}" if pkg else "")
    m = re.search(r"(\d+(?:\.\d+)?)\s*([KM]?)\s*(?:OHMS?|Ω)", t)
    if (m or re.match(r"\s*RES(?:ISTOR)?\b", t)) and not re.search(r"NTC|PTC|THERMIST|VARIST|POT|TRIM", t):
        if not m:
            m = re.search(r"(\d+(?:\.\d+)?)\s*([KMR]?)\b", t.split("RESISTOR")[-1])
        if m:
            pre = {"R": ""}.get(m.group(2), m.group(2))
            tol = re.search(r"(\d+(?:\.\d+)?)\s*%", t)
            axial = re.search(r"AXIAL|THT|DIP|1/4W|1/2W", t)
            return (f"Resistor {_num(m.group(1))}{pre}Ω" + (" Axial" if axial else f" {pkg}" if pkg else "")
                    + (f" {_num(tol.group(1))}%" if tol else ""))
    m = re.search(r"(\d+(?:\.\d+)?)\s*([UMN])H\b", t)
    if m and re.search(r"INDUCTOR|CHOKE|سلف|\bL\b", t + low):
        return f"Inductor {_num(m.group(1))}{m.group(2).lower()}H" + (f" {pkg}" if pkg else "")
    if re.search(r"\bLED\b", t) and not re.search(r"DRIVER|DISPLAY|SEGMENT|MATRIX|STRIP", t):
        color = bm._color(low)
        if color:
            return f"LED {color}" + (f" {pkg}" if pkg else " 3mm" if "3MM" in t else " 5mm" if "5MM" in t else "")
    m = re.search(r"(\d+(?:\.\d+)?)\s*(K|M)HZ\b", t)
    if m and re.search(r"CRYSTAL|XTAL|کریستال", t + low):
        return f"Crystal {_num(m.group(1))}{m.group(2)}Hz" + (f" {pkg}" if pkg else "")
    return None


class OrderMatcher:
    def __init__(self, db):
        self.db = db
        db.conn.execute("CREATE TABLE IF NOT EXISTS order_aliases (key TEXT PRIMARY KEY, part_number TEXT NOT NULL)")
        self.bm = bm.Matcher(db)            # فهرست قطعه‌ها و مشخصات پارامتری‌شان
        self.aliases = {r["key"]: r["part_number"] for r in db.q("SELECT key, part_number FROM order_aliases")}
        self.by_product = {}                # (فروشگاه، شناسه‌ی محصول) -> قطعه
        self.by_lion_pn = {}
        for p in self.bm.parts:
            key = suppliers.of_link(p["purchase_link"])
            pid = suppliers.product_id(p["purchase_link"]) if key else None
            if pid:
                self.by_product.setdefault((key, pid), p)
            if p["lion_pn"]:
                self.by_lion_pn.setdefault(bm.norm(p["lion_pn"]), p)
        parts = {p["id"]: p for p in self.bm.parts}
        for o in db.q("SELECT part_id, supplier, url FROM part_offers WHERE exact=1"):
            pid = suppliers.module(o["supplier"]).product_id_from_link(o["url"]) if o["supplier"] in suppliers.MODULES else None
            if pid and o["part_id"] in parts:
                self.by_product.setdefault((o["supplier"], pid), parts[o["part_id"]])

    @staticmethod
    def alias_key(supplier, name):
        return f"{supplier}|{bm.norm(name)}"

    def part(self, pn):
        return self.bm.in_stock_db(pn)

    def match(self, supplier, item):
        """-> {status, default, cands, label, note}
        status: exact | alias | same | param | fuzzy | new"""
        pn = (item["part_number"] or "").strip()
        res = {"status": "new", "default": pn, "cands": [], "label": None, "note": ""}
        p = self.part(pn)
        if p:
            res.update(status="exact", default=p["part_number"], cands=[p["part_number"]])
            return res
        a = self.aliases.get(self.alias_key(supplier, pn))
        if a and self.part(a):
            a = self.part(a)["part_number"]
            res.update(status="alias", default=a, cands=[a], note="انتخاب قبلی شما")
            return res
        link = item["link"] or ""
        key = suppliers.of_link(link) or supplier
        pid = suppliers.module(key).product_id_from_link(link) if link and key in suppliers.MODULES else None
        same = self.by_product.get((key, pid)) if pid else None
        if same is None and supplier == "lion":
            same = self.by_lion_pn.get(bm.norm(pn))
        if same is not None:
            res.update(status="same", default=same["part_number"], cands=[same["part_number"]],
                       note="همان محصول سایت")
            return res
        label = generic_label(pn, item["description"] or "")
        res["label"] = label
        if label:
            spec = bm.spec_of(label)
            if spec:
                hits = []
                for q, s in self.bm.specs:
                    ok, score = bm._same_passive(spec, s)
                    if ok:
                        hits.append((-score,) + self.bm._rank(q) + (q["part_number"],))
                hits.sort()
                if hits:
                    res.update(status="param", cands=[h[-1] for h in hits], default=hits[0][-1],
                               note="مشخصات یکسان" + (f" · {len(hits)} گزینه" if len(hits) > 1 else ""))
                    return res
        # پارت نامبر شبیه: فقط پیشنهاد
        n = bm.norm(pn)
        if len(n) >= 4:
            scored = []
            for q in self.bm.parts:
                qn = bm.norm(q["part_number"])
                if len(qn) >= 4 and (qn.startswith(n) or n.startswith(qn)):
                    scored.append((0, q["part_number"]))
                else:
                    r = difflib.SequenceMatcher(None, n, qn).ratio()
                    if r >= 0.8:
                        scored.append((1 - r, q["part_number"]))
            scored.sort()
            if scored:
                res.update(status="fuzzy", cands=[s[1] for s in scored[:6]], note="مشابه در انبار هست")
        return res

    def remember(self, supplier, name, part_number):
        self.db.conn.execute("INSERT OR REPLACE INTO order_aliases(key, part_number) VALUES(?,?)",
                             (self.alias_key(supplier, name), part_number))
        self.db.conn.commit()
