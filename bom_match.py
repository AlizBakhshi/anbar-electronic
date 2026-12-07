"""تطبیق ردیف‌های BOM (مثلاً خروجی Altium) با قطعه‌های انبار.

قطعه‌های عمومی (خازن، مقاومت، سلف، LED، فریت، کریستال) از روی نوع + مقدار + پکیج تطبیق داده می‌شوند،
بقیه از روی پارت نامبر (Comment / LibRef / Value). انتخاب‌های کاربر در جدول bom_aliases می‌ماند
تا دفعه‌ی بعد همان ردیف خودکار به همان قطعه وصل شود.
"""
import difflib
import re

import passive_match as pm

ALTIUM_COLS = {"comment": "comment", "description": "desc", "designator": "designators", "footprint": "footprint",
               "libref": "libref", "library ref": "libref", "quantity": "qty", "value": "value"}


# ---------------------------------------------------------------- خواندن فایل
def altium_columns(headers):
    """{field: index} اگر فایل شبیه BOM آلتیوم باشد، وگرنه None."""
    cols = {}
    for i, h in enumerate(headers):
        f = ALTIUM_COLS.get(re.sub(r"\s+", " ", (h or "").strip().lower()))
        if f and f not in cols:
            cols[f] = i
    if "designators" in cols and "footprint" in cols and ("comment" in cols or "libref" in cols):
        return cols
    return None


def altium_rows(headers, rows):
    cols = altium_columns(headers)
    out = []
    for r in rows:
        f = {k: ("" if i >= len(r) or r[i] is None else str(r[i]).strip()) for k, i in cols.items()}
        if not (f.get("comment") or f.get("libref") or f.get("value")):
            continue
        f["qty"] = _int(f.get("qty")) or len([d for d in re.split(r"[,\s;]+", f.get("designators", "")) if d]) or 1
        out.append(f)
    return out


def _int(t):
    m = re.search(r"\d+", str(t or "").replace(",", ""))
    return int(m.group()) if m else 0


# ---------------------------------------------------------------- مشخصات
def fmt_value(v, unit):
    """'100nf' -> '100nF' ؛ '4.7k' -> '4.7KΩ' ؛ '100' -> '100Ω'"""
    t = v.replace("µ", "u").replace("μ", "u").replace(",", ".").strip()
    m = re.match(r"^(\d+(?:\.\d+)?)\s*([pnumkKMR]?)", t)
    if not m:
        return None
    num, pre = m.group(1), m.group(2)
    if unit == "Ω":
        if pre == "R":
            pre = ""
        pre = {"k": "K", "m": "M"}.get(pre, pre)
        return f"{num}{pre}Ω"
    return f"{num}{pre.lower() if pre in 'NUP' else pre}{unit}"


def _color(text):
    for c in ("blue", "red", "green", "yellow", "white", "orange", "amber", "pink", "purple", "rgb", "warm white"):
        if re.search(r"\b" + c + r"\b", text):
            return c.title()
    return None


def label_for(f):
    """(نام عمومی به سبک انبار یا None, هشدار)"""
    text = " ".join(f.get(k, "") for k in ("comment", "desc", "libref")).lower()
    fp = f.get("footprint", "")
    raw = f.get("value", "")
    value = "" if raw.lower() in ("", "[noparam]", "*", "-") else raw
    pkg = pm.pkg_of(fp) or pm.pkg_of(text)
    multi = "," in value
    warn = ""
    if multi:
        warn = "چند مقدار در یک ردیف — Value را در Altium گروه‌بندی کنید"

    def need_value():
        return "" if value else "Value خالی است"

    if "capacitor" in text or re.match(r"^c[_-]?(el|ply|\d{4})", fp.lower()):
        if multi or not value:
            return None, warn or need_value()
        v = fmt_value(value, "F")
        if "tantal" in text:
            m = re.search(r"cap[_-]?([A-E])\b", fp, re.I) or re.search(r"case\s*([A-E])\b", fp + " " + text, re.I)
            return f"Capacitor {v} Tantal " + (m.group(1).upper() if m else pkg or ""), ""
        if "electr" in text or fp.upper().startswith("C_EL"):
            d = pm.dims(fp.replace("X", "x"))
            return f"Capacitor {v} Electrolytic" + (f" {d[0]:g}x{d[1]:g}" if d else ""), ""
        if re.search(r"polyester|film|mkt|ply", text + " " + fp.lower()):
            return f"Capacitor {v} MKT", ""
        return f"Capacitor {v}" + (f" {pkg}" if pkg else ""), ""
    if "resistor" in text and "array" not in text:
        if multi or not value:
            return None, warn or need_value()
        v = fmt_value(value, "Ω")
        if re.search(r"\b(thd|tht|axial|dip)\b", text) or fp.lower().startswith("res-"):
            return f"Resistor {v} Axial", ""
        return f"Resistor {v}" + (f" {pkg}" if pkg else ""), ""
    if "inductor" in text:
        if multi or not value:
            return None, warn or need_value()
        return f"Inductor {fmt_value(value, 'H')}" + (f" {pkg}" if pkg else ""), ""
    if re.search(r"\bled\b", text):
        color = _color(fp.lower()) or _color(text)
        return "LED " + " ".join(x for x in (color, pkg) if x), "" if color else "رنگ LED مشخص نیست"
    if "ferrite" in text or "bead" in text:
        return "Ferrite Bead" + (f" {pkg}" if pkg else ""), ""
    if "crystal" in text:
        m = re.search(r"(\d+(?:\.\d+)?)\s*([kKmM])hz", " ".join((value, f.get("desc", ""), f.get("comment", ""))), re.I)
        if m:
            return f"Crystal {m.group(1)}{m.group(2).upper()}Hz", ""
    return None, warn


def spec_of(name):
    """مشخصات پارامتری یک نام (هم برای قطعه‌ی انبار، هم برای نام ساخته‌شده از BOM)."""
    low = name.lower()
    if low.startswith("ferrite bead"):
        return {"kind": "bead", "pkg": pm.pkg_of(name)}
    if low.startswith("resistor") and re.search(r"axial|tht|dip", low):
        return {"kind": "res_tht", "value": pm.qty(name[8:], "Ω|R|ohm")}
    try:
        return pm.parse_part(name)
    except Exception:  # noqa: BLE001
        return None


def _same_passive(a, b):
    """(سازگار؟, امتیاز) — پکیج/کیس فقط وقتی هر دو طرف دارند باید یکی باشد."""
    ka, kb = a["kind"], b["kind"]
    if ka != kb:
        return False, 0
    if ka == "led":
        if a.get("color") and b.get("color") and a["color"] != b["color"]:
            return False, 0
    elif ka != "bead" and not pm.close(a.get("value"), b.get("value"), 0.005):
        return False, 0
    if a.get("volt") and b.get("volt") and not pm.close(a["volt"], b["volt"], 0.01):
        return False, 0   # 330uF 16V و 330uF 35V دو قطعه‌ی جدا هستند
    score = 2 if a.get("volt") and b.get("volt") else 0
    for key in ("pkg", "case"):
        if a.get(key) and b.get(key):
            if a[key] != b[key]:
                return False, 0
            score += 2
        elif a.get(key) or b.get(key):
            score -= 1
    if a.get("dims") and b.get("dims"):
        x, y = sorted(a["dims"]), sorted(b["dims"])
        score += 2 if (pm.close(x[0], y[0], 0.05) and pm.close(x[1], y[1], 0.1)) else -2
    return True, score


# ---------------------------------------------------------------- پارت نامبرها
def norm(s):
    return re.sub(r"[^A-Z0-9.]", "", (s or "").upper().replace("µ", "U").replace("Ω", ""))


def _keys(f):
    out = []
    for k in ("comment", "libref", "value"):
        v = f.get(k, "")
        if v and v.lower() != "[noparam]":
            out.append(v)
            first = v.split()[0]
            if first != v:
                out.append(first)
    return [k for k in dict.fromkeys(out) if len(re.findall(r"\d", k)) >= 2 and len(norm(k)) >= 5]


def _nums(s):
    return set(re.findall(r"\d+(?:\.\d+)?", s or ""))


class Matcher:
    def __init__(self, db):
        self.db = db
        db.conn.execute("CREATE TABLE IF NOT EXISTS bom_aliases (key TEXT PRIMARY KEY, part_number TEXT NOT NULL)")
        self.parts = db.list_parts()
        self.by_norm = {}
        self.specs = []
        for p in self.parts:
            self.by_norm.setdefault(norm(p["part_number"]), p)
            s = spec_of(p["part_number"])
            if s:
                self.specs.append((p, s))
        self.exists = {p["part_number"].lower(): p for p in self.parts}
        self.aliases = {r["key"]: r["part_number"] for r in db.q("SELECT key, part_number FROM bom_aliases")}

    @staticmethod
    def alias_key(f):
        return "|".join(norm(f.get(k, "")) for k in ("comment", "footprint", "value", "libref"))

    def _rank(self, p):
        q = p["quantity"] or 0
        return (0 if q > 0 else 1, -q, len(p["part_number"]))

    def match(self, f):
        """-> dict(label, warn, cands=[part_number…], strong=bool, note)"""
        label, warn = label_for(f)
        res = {"label": label, "warn": warn, "cands": [], "strong": False, "note": "", "alias": False}
        alias = self.aliases.get(self.alias_key(f))
        cands = []
        if label:
            spec = spec_of(label)
            if spec:
                hits = []
                for p, s in self.specs:
                    ok, score = _same_passive(spec, s)
                    if ok:
                        hits.append((-score,) + self._rank(p) + (p["part_number"],))
                hits.sort()
                cands = [h[-1] for h in hits]
                if cands:
                    res["strong"] = True
        if not cands and not label:
            keys = _keys(f)
            exact, prefix = [], []
            for k in keys:
                nk = norm(k)
                if nk in self.by_norm:
                    exact.append(self.by_norm[nk]["part_number"])
                wild = re.match(r"^(.*?\d)X{1,3}$", nk)
                for np_, p in self.by_norm.items():
                    if np_ == nk:
                        continue
                    if (len(np_) >= 5 and (np_.startswith(nk) or nk.startswith(np_))) or \
                            (wild and re.match(re.escape(wild.group(1)) + r"[A-Z0-9]{1,3}", np_)):
                        prefix.append(p)
            prefix.sort(key=self._rank)
            cands = list(dict.fromkeys(exact + [p["part_number"] for p in prefix]))
            res["strong"] = bool(cands)
            if not exact and cands:
                res["note"] = "پارت نامبر مشابه"
        if not cands and not warn:
            # پیشنهاد تقریبی (پیش‌فرض انتخاب نمی‌شود)
            src = label or f.get("comment") or f.get("libref") or ""
            ns, nums = norm(src), _nums(src)
            scored = []
            for p in self.parts:
                pn = p["part_number"]
                if nums and not nums <= _nums(pn):
                    continue
                r = difflib.SequenceMatcher(None, ns, norm(pn)).ratio()
                if r >= 0.6:
                    scored.append((-r, pn))
            scored.sort()
            cands = [pn for _, pn in scored[:6]]
            if cands:
                res["note"] = "مشابه دارد"
        if alias and alias.lower() in self.exists:
            cands = [self.exists[alias.lower()]["part_number"]] + [c for c in cands if c.lower() != alias.lower()]
            res["strong"] = res["alias"] = True
            res["note"] = "انتخاب قبلی شما"
        elif res["strong"] and len(cands) > 1 and not res["note"]:
            res["note"] = f"{len(cands)} گزینه در انبار"
        res["cands"] = cands
        res["default"] = cands[0] if res["strong"] else (label or f.get("comment") or f.get("libref") or f.get("value"))
        return res

    def in_stock_db(self, pn):
        return self.exists.get((pn or "").strip().lower())

    def remember(self, f, part_number):
        self.db.conn.execute("INSERT OR REPLACE INTO bom_aliases(key, part_number) VALUES(?,?)",
                             (self.alias_key(f), part_number))
