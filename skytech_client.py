"""اتصال به سایت skytech.ir (اسکای‌تک): ورود، سفارش‌ها، جستجو، صفحه‌ی محصول و سبد خرید.

سایت با ASP.NET WebForms ساخته شده: هر دکمه یک «پست‌بک» است (فرم صفحه + __EVENTTARGET).
  ورود:            /Login.aspx  →  ContentPlaceHolder1$TextBox1 (موبایل)، TextBox2 (رمز)، Button1 — بدون کپچا
  لیست سفارش‌ها:   /Buy.aspx  →  تب‌ها LinkButton3 (در حال تحویل) و LinkButton4 (تحویل شده)
                   هر سفارش: DataList1_ID_FactorLabel_i + دکمه‌ی DataList1$ctlNN$Button7 (مشاهده جزئیات)
  جزئیات سفارش:    DataList2_*: Part_Name، QTY، PerPrice (فی)، Image1 (images/Parts/<ID_Parts>.jpg)
  جستجو:           /SearchPart.aspx?Part_Name=…  →  لینک‌های product_details.aspx?ID_Parts=…
  صفحه‌ی محصول:    DataList21_* (قیمت پلکانی)، Label9 (موجودی)، DataList24_* (مشخصات)، og:image
  سبد خرید:        صفحه‌ی محصول: TextBox6 (تعداد) + پست‌بک Button4 (فقط بعد از ورود)
"""
import re
from urllib.parse import quote, urljoin

import requests
from bs4 import BeautifulSoup

from lion_client import HEADERS, LoginError, clean, parse_number

KEY = "skytech"
NAME = "اسکای‌تک"
SHORT = "اسکای‌تک"
DOMAIN = "skytech.ir"
BASE_URL = "https://skytech.ir"
CART_URL = BASE_URL + "/Cart.aspx"
ORDER_TABS = [("ctl00$ContentPlaceHolder1$LinkButton3", "در حال تحویل"),
              ("ctl00$ContentPlaceHolder1$LinkButton4", "تحویل شده")]
P = "ContentPlaceHolder1_"


def form_state(html):
    """همه‌ی فیلدهای فرم (viewstate، hidden و متنی) برای پست‌بک بعدی."""
    soup = BeautifulSoup(html, "lxml")
    form = soup.find("form") or soup
    data = {}
    for i in form.find_all("input"):
        name, typ = i.get("name"), (i.get("type") or "text").lower()
        if name and typ in ("hidden", "text", "password"):
            data[name] = i.get("value", "")
    data["__EVENTTARGET"] = ""
    data["__EVENTARGUMENT"] = ""
    return data


def _span(soup, idpart, i=None):
    tag = soup.find(id=f"{P}{idpart}" + ("" if i is None else f"_{i}"))
    return clean(tag.get_text(" ")) if tag else ""


# ------------------------------------------------------------------ parsers
def parse_order_list(html, status="", tab=""):
    """[{code, url, date, status, total, _target, _tab}]"""
    soup = BeautifulSoup(html, "lxml")
    orders = []
    for tag in soup.find_all(id=re.compile(rf"^{P}DataList1_ID_FactorLabel_\d+$")):
        i = int(tag["id"].rsplit("_", 1)[1])
        code = clean(tag.get_text())
        if not code:
            continue
        btn = soup.find(id=f"{P}DataList1_Button7_{i}")
        orders.append({
            "code": code, "url": BASE_URL + "/Buy.aspx",
            "date": _span(soup, "DataList1_DateTimeLabel", i).split(" ")[0],
            "status": _span(soup, "DataList1_StatusFactor_NameLabel", i) or status,
            "total": (_span(soup, "DataList1_SUMMMLabel", i) or _span(soup, "DataList1_SUMMLabel", i)) + " ریال",
            "_target": btn.get("name") if btn else f"ctl00$ContentPlaceHolder1$DataList1$ctl{i:02d}$Button7",
            "_tab": tab})
    return orders


def parse_order_items(html):
    soup = BeautifulSoup(html, "lxml")
    items = []
    for tag in soup.find_all(id=re.compile(rf"^{P}DataList2_Part_NameLabel_\d+$")):
        i = int(tag["id"].rsplit("_", 1)[1])
        name = clean(tag.get_text())
        qty = int(parse_number(_span(soup, "DataList2_QTYLabel", i)))
        price = parse_number(_span(soup, "DataList2_PerPriceLabel", i))
        img = soup.find(id=f"{P}DataList2_Image1_{i}")
        m = re.search(r"Parts/(\d+)\.", img.get("src", "")) if img else None
        desc = " | ".join(x for x in (_span(soup, "DataList2_art_NameFALabel", i), _span(soup, "DataList2_Part_Name2Label", i),
                                      _span(soup, "DataList2_Package2Label", i)) if x)
        if not name or qty <= 0:
            continue
        items.append({"part_number": name, "description": desc, "quantity": qty, "unit_price": price,
                      "total_price": price * qty,
                      "link": f"{BASE_URL}/product_details.aspx?ID_Parts={m.group(1)}" if m else ""})
    return items


# ------------------------------------------------------------------ client
class Client:
    def __init__(self, username, password, captcha_callback=None, log=print):
        self.username, self.password, self.log = username, password, log
        self.session = requests.Session()
        self.session.headers.update(HEADERS)
        self.logged_in = False
        self._tab_html = {}

    def _get(self, path, **kw):
        r = self.session.get(urljoin(BASE_URL + "/", path), timeout=30, **kw)
        r.raise_for_status()
        return r

    def _postback(self, path, html, target, extra=None):
        data = form_state(html)
        data["__EVENTTARGET"] = target
        data.update(extra or {})
        r = self.session.post(urljoin(BASE_URL + "/", path), data=data, timeout=30,
                              headers={"Referer": urljoin(BASE_URL + "/", path)})
        r.raise_for_status()
        return r

    @staticmethod
    def _is_logged_in(html):
        return "exituser.aspx" in html or "خروج از سیستم" in html

    def login(self):
        page = self._get("/Login.aspx")
        if self._is_logged_in(page.text):
            self.logged_in = True
            return True
        r = self._postback("/Login.aspx", page.text, "ctl00$ContentPlaceHolder1$Button1", {
            "ctl00$ContentPlaceHolder1$TextBox1": self.username,
            "ctl00$ContentPlaceHolder1$TextBox2": self.password})
        if self._is_logged_in(r.text) or self._is_logged_in(self._get("/Default.aspx").text):
            self.logged_in = True
            self.log("ورود به سایت اسکای‌تک موفق بود.")
            return True
        raise LoginError("ورود به اسکای‌تک ناموفق بود؛ شماره موبایل و رمز را بررسی کنید.")

    def _tab(self, tab):
        page = self._get("/Buy.aspx")
        if not self._is_logged_in(page.text):
            self.logged_in = False
            raise LoginError("نشست منقضی شد؛ دوباره تلاش کنید.")
        html = self._postback("/Buy.aspx", page.text, tab).text
        self._tab_html[tab] = html
        return html

    def fetch_order_list(self, limit=None, known=None, progress=None, cancelled=None):
        if not self.logged_in:
            self.login()
        orders, seen = [], set()
        for n, (tab, title) in enumerate(ORDER_TABS, 1):
            if cancelled and cancelled():
                break
            for o in parse_order_list(self._tab(tab), title, tab):
                if o["code"] not in seen:
                    seen.add(o["code"])
                    orders.append(o)
            if progress:
                progress(n, len(orders))
        orders.sort(key=lambda o: int(o["code"]), reverse=True)
        if limit:
            orders = orders[:limit]
        self.log(f"{len(orders)} سفارش از حساب اسکای‌تک خوانده شد.")
        return orders

    def fetch_order_items(self, order):
        tab = order.get("_tab") or ORDER_TABS[-1][0]
        html = self._tab_html.get(tab) or self._tab(tab)
        r = self._postback("/Buy.aspx", html, order["_target"])
        items = parse_order_items(r.text)
        if not items:   # viewstate کهنه: یک بار دیگر از نو
            r = self._postback("/Buy.aspx", self._tab(tab), order["_target"])
            items = parse_order_items(r.text)
        return items

    def add_to_cart(self, product_id, quantity):
        if not self.logged_in:
            self.login()
        page = self._get(f"/product_details.aspx?ID_Parts={product_id}")
        if 'name="Button4"' not in page.text:
            if not self._is_logged_in(page.text):
                self.logged_in = False
                raise LoginError("نشست منقضی شد؛ دوباره تلاش کنید.")
            return False, "دکمه‌ی افزودن به سبد در صفحه‌ی محصول نیست (احتمالاً ناموجود)", None
        r = self._postback(f"/product_details.aspx?ID_Parts={product_id}", page.text, "Button4",
                           {"TextBox6": str(int(quantity))})
        soup = BeautifulSoup(r.text, "lxml")
        alert = re.search(r"alert\(['\"](.+?)['\"]\)", r.text)
        msg = clean(alert.group(1)) if alert else ""
        if any(w in msg for w in ("موجودی", "خطا", "حداقل", "امکان")):
            return False, msg, None
        cart = soup.find("a", href="Cart.aspx")
        return True, f"{int(quantity)} عدد" + (f" — {msg}" if msg else ""), None if cart is None else clean(cart.get_text())

    def cart_product_ids(self):
        r = self._get("/Cart.aspx")
        return {int(x) for x in re.findall(r"product_details\.aspx\?ID_Parts=(\d+)", r.text)}


# ------------------------------------------------------------------ public pages (بدون نیاز به ورود)
def _session(session=None):
    if session is not None:
        return session
    s = requests.Session()
    s.headers.update(HEADERS)
    return s


def _norm(t):
    return re.sub(r"[^a-z0-9]", "", (t or "").lower())


def search_product(part_number, session=None, allow_prefix=False):
    s = _session(session)
    r = s.get(f"{BASE_URL}/SearchPart.aspx", params={"Part_Name": part_number}, timeout=30)
    r.raise_for_status()
    want = _norm(part_number)
    prefix = []
    for pid, slug in dict.fromkeys(re.findall(r'product_details\.aspx\?ID_Parts=(\d+)&(?:amp;)?([^"\'&<>]*)', r.text)):
        n = _norm(slug)
        url = f"{BASE_URL}/product_details.aspx?ID_Parts={pid}"
        if n == want:
            return (url, True) if allow_prefix else url
        if len(want) >= 4 and n.startswith(want) and len(n) - len(want) <= 6:
            prefix.append((len(n), url))
    if allow_prefix:
        return (min(prefix)[1], False) if prefix else (None, False)
    return None


def fetch_product_info(url, session=None):
    s = _session(session)
    r = s.get(urljoin(BASE_URL + "/", url), timeout=30)
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "lxml")
    info = {"url": r.url, "specs": {}, "supplier": KEY}

    def lab(n):
        t = soup.find(id=f"DataList21_Label{n}_0")
        return clean(t.get_text()) if t else ""
    pn = soup.find(id="DataList21_Label7_0") or soup.find(id="DataList4_Part_NameLabel_0")
    if pn:
        info["part_number"] = info["supplier_pn"] = clean(pn.get_text())
    desc = " | ".join(x for x in (lab(23), lab(24)) if x)
    if desc:
        info["description"] = desc
    if lab(21):
        info["package"] = lab(21)
    tiers = []
    for price_lab, qty_lab in ((1, None), (11, 10), (12, 13), (2, 3)):
        p = parse_number(lab(price_lab))
        if p > 0:
            q = int(parse_number(lab(qty_lab))) if qty_lab else 1
            tiers.append((q or 1, p))
    if tiers:
        tiers = sorted(set(tiers))
        info["price"], info["price_tiers"] = tiers[0][1], tiers
        info["specs"]["قیمت پلکانی اسکای‌تک (ریال)"] = "  ·  ".join(f"{q}+: {int(p):,}" for q, p in tiers)
    stock = soup.find(id="Label9")
    if stock is not None and clean(stock.get_text()):
        info["stock"] = int(parse_number(stock.get_text()))
        info["specs"]["موجودی اسکای‌تک"] = f"{info['stock']:,}"
    for t in soup.find_all(id=re.compile(r"^DataList24_Tittle_Name_FALabel_\d+$")):
        i = t["id"].rsplit("_", 1)[1]
        val = soup.find(id=f"DataList24_AnswreLabel_{i}")
        unit = soup.find(id=f"DataList24_MeghiasLabel_{i}")
        if val is not None and clean(val.get_text()):
            info["specs"][clean(t.get_text())] = " ".join(x for x in (clean(val.get_text()),
                                                                     clean(unit.get_text()) if unit else "") if x)
    og = soup.find("meta", attrs={"name": "og:image"}) or soup.find("meta", attrs={"property": "og:image"})
    if og and og.get("content") and "/Parts/" in og["content"]:
        info["image"] = og["content"]
    ds = soup.find("a", href=re.compile(r"\.pdf$", re.I))
    if ds is not None:
        info["datasheet"] = urljoin(BASE_URL + "/", quote(ds["href"].replace("\\", "/"), safe="/:._-"))
    return info


def product_id_from_link(link):
    m = re.search(r"skytech\.ir/product_details\.aspx\?ID_Parts=(\d+)", link or "", re.I)
    return int(m.group(1)) if m else None


def search_url(part_number):
    return f"{BASE_URL}/SearchPart.aspx?Part_Name={quote(part_number)}"
