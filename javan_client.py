"""اتصال به سایت javanelec.com (جوان الکترونیک): ورود، سفارش‌ها، جستجو، صفحه‌ی محصول و سبد خرید.

ساختار صفحه‌ها (از روی HTML واقعی سایت):
  ورود:            POST /account/login  (UserName, Password, RememberMe) — بدون کپچا
  لیست سفارش‌ها:   GET /ShoppingRequests/CustomerIndexRequests?status=Delivered&pageNumber=N  (۳۰ تا در هر صفحه)
                   هر سفارش: li با «کد رهگیری» و لینک /shoppingrequests/customerdetails/<کد>
  جزئیات سفارش:    li.req-item: لینک محصول، نام، تعداد (… عدد) و فی (… ریال)
  جستجو:           POST /shops/searchproductpost  (SearchFilter=…)  →  li[data-prdid]
  صفحه‌ی محصول:    JSON-LD نوع Product (قیمت پلکانی در offers، موجود/ناموجود، برند، عکس)
  سبد خرید:        GET /shoppingCarts/create?productId=…  →  فرم (Quantity)  →  POST /shoppingcarts/create
"""
import json
import re
from urllib.parse import quote, urljoin

import requests
from bs4 import BeautifulSoup

from lion_client import HEADERS, LoginError, clean, parse_number

KEY = "javan"
NAME = "جوان الکترونیک"
SHORT = "جوان"
DOMAIN = "javanelec.com"
BASE_URL = "https://www.javanelec.com"
CART_URL = BASE_URL + "/shoppingcarts?viewBasketType=1"
ORDER_TABS = [("InProgress", "در حال پیگیری"), ("Delivered", "تحویل شده")]
PAGE_SIZE = 30
MAX_PAGES = 30


# ------------------------------------------------------------------ parsers
def parse_order_list(html, status=""):
    """[{code, url, date, status, total}] از پاسخ CustomerIndexRequests."""
    soup = BeautifulSoup(html, "lxml")
    orders = []
    for li in soup.select("li.flex-column"):
        a = li.find("a", href=re.compile(r"/shoppingrequests/customerdetails/\d+"))
        if a is None:
            continue
        code = re.search(r"/customerdetails/(\d+)", a["href"]).group(1)
        date = li.find("small")
        orders.append({"code": code, "url": urljoin(BASE_URL, a["href"]),
                       "date": clean(date.get_text()) if date else "", "status": status, "total": ""})
    return orders


def parse_order_items(html):
    """(اقلام, جمع کل) از صفحه‌ی جزئیات سفارش."""
    soup = BeautifulSoup(html, "lxml")
    items = []
    for li in soup.select("li.req-item"):
        a = li.find("a", href=re.compile(r"/shop/product/\d+"))
        name_tag = li.select_one(".font-weight-bold.text-ellipsis")
        if name_tag is None:
            continue
        name = re.sub(r"^\d+\.\s*", "", clean(name_tag.get_text()))
        brand = li.select_one(".text-gray.small.text-ellipsis")
        qty = 0
        for box in li.select(".flex-row-reverse.small"):
            if "عدد" in box.get_text():
                qty = int(parse_number(box.get_text()))
                break
        price = 0
        for box in li.select("div.flex-row-reverse.flex-space-between"):
            if box.find_parent("s") is None and "ریال" in box.get_text():
                price = parse_number(box.get_text())
                break
        if not name or qty <= 0:
            continue
        items.append({"part_number": name, "description": clean(brand.get_text()) if brand else "",
                      "quantity": qty, "unit_price": price, "total_price": price * qty,
                      "link": a["href"] if a else ""})
    total = ""
    for li in soup.select("ul.ul-list-detail li"):
        t = clean(li.get_text(" "))
        if t.startswith("جمع کل"):
            total = clean(t.split(":", 1)[-1])
            break
    return items, total


# ------------------------------------------------------------------ client
class Client:
    def __init__(self, username, password, captcha_callback=None, log=print):
        self.username, self.password, self.log = username, password, log
        self.session = requests.Session()
        self.session.headers.update(HEADERS)
        self.logged_in = False

    def _get(self, path, **kw):
        r = self.session.get(urljoin(BASE_URL, path), timeout=30, **kw)
        r.raise_for_status()
        return r

    def _authenticated(self):
        try:
            return self._get("/account/checkauthentication").text.strip().lower() == "true"
        except requests.RequestException:
            return False

    def login(self):
        r = self._get("/account/login")
        soup = BeautifulSoup(r.text, "lxml")
        form = soup.find("form", action=re.compile("login", re.I))
        data = {}
        if form is not None:
            data = {i["name"]: i.get("value", "") for i in form.find_all("input")
                    if i.get("name") and i.get("type") not in ("checkbox", "submit")}
        data.update({"UserName": self.username, "Password": self.password, "RememberMe": "true"})
        r = self.session.post(urljoin(BASE_URL, "/account/login"), data=data, timeout=30,
                              headers={"Referer": urljoin(BASE_URL, "/account/login")})
        if self._authenticated():
            self.logged_in = True
            self.log("ورود به سایت جوان الکترونیک موفق بود.")
            return True
        errs = [clean(e.get_text()) for e in BeautifulSoup(r.text, "lxml").select(
            ".validation-summary-errors, .field-validation-error, .text-danger")]
        msg = next((e for e in errs if e), "")
        raise LoginError("ورود به جوان الکترونیک ناموفق بود" + (f": {msg}" if msg else "؛ نام کاربری و رمز را بررسی کنید."))

    def fetch_order_list(self, limit=None, known=None, progress=None, cancelled=None):
        if not self.logged_in:
            self.login()
        orders, seen, known = [], set(), known or set()
        page_no = 0
        for status, title in ORDER_TABS:
            for page in range(1, MAX_PAGES + 1):
                if cancelled and cancelled():
                    break
                r = self._get("/ShoppingRequests/CustomerIndexRequests",
                              params={"status": status, "pageNumber": page, "searchFilter": ""})
                found = [o for o in parse_order_list(r.text, title) if o["code"] not in seen]
                for o in found:
                    seen.add(o["code"])
                orders.extend(found)
                page_no += 1
                if progress:
                    progress(page_no, len(orders))
                if len(found) < PAGE_SIZE or (limit and all(o["code"] in known for o in found)):
                    break
        # جدیدترین اول (کد رهگیری صعودی است)
        orders.sort(key=lambda o: int(o["code"]), reverse=True)
        if limit:
            orders = orders[:limit]
        self.log(f"{len(orders)} سفارش از حساب جوان الکترونیک خوانده شد.")
        return orders

    def fetch_order_items(self, order):
        items, total = parse_order_items(self._get(order["url"]).text)
        if total:
            order["total"] = total
        return items

    def add_to_cart(self, product_id, quantity):
        """→ (موفق؟, پیام, None)"""
        if not self.logged_in:
            self.login()
        r = self._get("/shoppingCarts/create", params={"productId": product_id})
        soup = BeautifulSoup(r.text, "lxml")
        form = soup.find("form")
        if form is None:
            return False, "فرم افزودن به سبد پیدا نشد", None
        data = {i["name"]: i.get("value", "") for i in form.find_all("input") if i.get("name")}
        if data.get("IsAuthenticated", "True") != "True":
            self.logged_in = False
            raise LoginError("نشست منقضی شد؛ دوباره تلاش کنید.")
        moq = int(parse_number(data.get("SaleMOQ")) or 1)
        step = int(parse_number(data.get("SaleRatio")) or 1)
        q = max(int(quantity), moq)
        if step > 1 and q % step:
            q += step - q % step
        # مثل addShpCart سایت: تا سقف موجودی «تحویل فوری»، بقیه «سفارش» (پیش‌خرید)
        inv = int(parse_number(data.get("Inventory")))
        instant = min(q, inv)
        order = q - instant
        data.update({"Quantity": str(q), "InstantQuantity": str(instant), "OrderQuantity": str(order)})
        if order <= 0:
            data["SaleMOQOrder"] = "0"
        else:
            data["SaleMOQOrder"] = data.get("SaleMOQOrderTemp", "0")
        if instant != inv:
            data["SaleRatioFake"] = data.get("SaleRatio", "1")
        r = self.session.post(urljoin(BASE_URL, form.get("action") or "/shoppingcarts/create"), data=data, timeout=30,
                              headers={"X-Requested-With": "XMLHttpRequest", "Referer": BASE_URL + "/"})
        soup = BeautifulSoup(r.text, "lxml")
        done = soup.find(attrs={"data-cartquantity": True})
        if r.status_code != 200 or done is None:   # ۲۰۳ = فرم با خطا برگشته
            errs = [clean(e.get_text()) for e in soup.select(".field-validation-error, .validation-summary-errors li")]
            msg = next((e for e in errs if e), "") or f"سایت قبول نکرد ({r.status_code})"
            return False, msg, None
        note = f"{q} عدد" + (" (حداقل/ضریب سفارش جوان)" if q != int(quantity) else "")
        if order:
            note += f" — {order} عدد بیش از موجودی، به‌صورت سفارش (پیش‌خرید)"
        return True, note, int(parse_number(done.get("data-cartquantity")))

    def cart_product_ids(self):
        """شناسه‌ی محصولات سبد خرید (برای بررسی بعد از افزودن)."""
        r = self._get("/shoppingcarts", params={"viewBasketType": 1})
        return {int(x) for x in re.findall(r"/shop/product/(\d+)", r.text)} or None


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
    """آدرس محصولی که نامش با پارت نامبر یکی است (اوریجینال و موجود اول)."""
    s = _session(session)
    r = s.post(urljoin(BASE_URL, "/shops/searchproductpost"),
               data={"SearchFilter": part_number, "pageNumber": 1}, timeout=30)
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "lxml")
    want = _norm(part_number)
    exact, prefix = [], []
    for li in soup.select("li[data-prdid]"):
        a = li.find("a", href=re.compile(r"/shop/product/\d+"))
        name = li.select_one(".en-num > div")
        if a is None or name is None:
            continue
        n = _norm(name.get_text())
        txt = li.get_text(" ")
        rank = (0 if "اوریجینال" in txt else 1, 1 if "ناموجود" in txt else 0)
        if n == want:
            exact.append((rank, a["href"]))
        elif len(want) >= 4 and n.startswith(want) and len(n) - len(want) <= 6:
            prefix.append((rank + (len(n),), a["href"]))
    if exact:
        url = urljoin(BASE_URL, min(exact)[1])
        return (url, True) if allow_prefix else url
    if allow_prefix:
        return (urljoin(BASE_URL, min(prefix)[1]), False) if prefix else (None, False)
    return None


def fetch_product_info(url, session=None):
    """مشخصات، قیمت پلکانی، موجود بودن، برند، پکیج، عکس و دیتاشیت از صفحه‌ی محصول."""
    s = _session(session)
    r = s.get(urljoin(BASE_URL, url), timeout=30)
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "lxml")
    info = {"url": r.url, "specs": {}, "supplier": KEY}
    prod = None
    for tag in soup.find_all("script", type="application/ld+json"):
        try:
            d = json.loads(tag.string or "")
        except ValueError:
            continue
        for x in d if isinstance(d, list) else [d]:
            if isinstance(x, dict) and x.get("@type") == "Product":
                prod = x
    if prod:
        info["part_number"] = clean(prod.get("mpn") or prod.get("name"))
        info["supplier_pn"] = clean(prod.get("name"))
        imgs = prod.get("image")
        info["image"] = (imgs[0] if isinstance(imgs, list) else imgs) or None
        brand = prod.get("brand")
        if isinstance(brand, dict) and brand.get("name") and brand["name"].lower() != "non-brand":
            info["manufacturer"] = clean(brand["name"])
        tiers = []
        offers = prod.get("offers") or []
        for o in offers if isinstance(offers, list) else [offers]:
            q = (o.get("eligibleQuantity") or {}).get("minValue") or 1
            p = parse_number(str(o.get("price") or ""))
            if p > 0:
                tiers.append((int(parse_number(str(q)) or 1), p))
            if "availability" in o:
                info["in_stock"] = "InStock" in o["availability"]
        if tiers:
            tiers = sorted(set(tiers))
            info["price"], info["price_tiers"] = tiers[0][1], tiers
            info["specs"]["قیمت پلکانی جوان (ریال)"] = "  ·  ".join(f"{q}+: {int(p):,}" for q, p in tiers)
    text = clean(soup.get_text(" "))
    m = re.search(r"پکیج:\s*(.+?)\s+(?:بسته‌بندی|عنوان گروه|دیتاشیت|$)", text)
    if m:
        info["package"] = m.group(1).strip()
    ds = soup.find("a", href=re.compile(r"/stfiles/getappdocument/1/true/"))
    if ds is not None:
        info["datasheet"] = urljoin(BASE_URL, ds["href"])
    if "in_stock" in info:
        info["specs"]["موجودی جوان"] = "موجود" if info["in_stock"] else "ناموجود"
    return info


def product_id_from_link(link):
    """'https://www.javanelec.com/shop/product/8649/…' -> 8649"""
    m = re.search(r"javanelec\.com/(?:shop/product/|.*#dtl/)(\d+)", link or "")   # #dtl/ = محصول باز در صفحه‌ی دسته
    return int(m.group(1)) if m else None


def search_url(part_number):
    return f"{BASE_URL}/shop?searchfilter={quote(part_number)}"
