"""جستجوی یک قطعه در سایت‌های فروش (لیون، اسکای‌تک، جوان، ECA و LCSC).

هر سایت یک تابع جدا دارد که لیستی از نتیجه برمی‌گرداند؛ خرابی یکی روی بقیه اثر ندارد.
هر نتیجه یک dict است:
  site, part_number, description, manufacturer, package, url, image,
  price (تومان برای سایت‌های ایرانی، دلار برای LCSC), currency ("toman" | "usd"),
  tiers [(تعداد، قیمت)], stock (عدد یا None), available (True/False/None), note
قیمت سایت‌های ایرانی ریالی است و این‌جا به تومان تبدیل می‌شود.
"""
import html
import re
import time
from urllib.parse import quote, urljoin

import requests
from bs4 import BeautifulSoup

HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/129.0 Safari/537.36"),
    "Accept-Language": "fa-IR,fa;q=0.9,en;q=0.8",
}
TIMEOUT = 25
MAX_RESULTS = 60          # از هر سایت
CACHE_SECONDS = 15 * 60

_FA_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


def to_en_digits(text):
    return (text or "").translate(_FA_DIGITS)


def parse_number(text):
    """'۱۲,۵۰۰ ریال' -> 12500.0 ؛ اگر عددی نبود None"""
    t = to_en_digits(text).replace("٬", "").replace(",", "").replace("،", "")
    m = re.search(r"\d+(?:\.\d+)?", t)
    return float(m.group()) if m else None


def clean(text):
    return re.sub(r"\s+", " ", text or "").strip()


def norm(text):
    # ممیز بین دو رقم حفظ می‌شود تا «2.8» با «2*8» یا «28» یکی نشود
    t = re.sub(r"(?<=\d)[.٫/](?=\d)", "p", to_en_digits(text or "").lower())
    return re.sub(r"[^a-z0-9]", "", t)


def latin_part(title, query=""):
    """پارت نامبرِ لاتین داخل عنوان فارسی؛ کلمه‌ای که بیشتر به عبارت جستجو شبیه است."""
    words = re.findall(r"[A-Za-z0-9][A-Za-z0-9\-_/+.#]*[A-Za-z0-9+#]|[A-Za-z0-9]", title or "")
    words = [w for w in words if re.search(r"[A-Za-z]", w) and re.search(r"\d", w)] or words
    best = min(words, key=lambda w: (relevance(query, w), -len(w))) if words else None
    if best is None or relevance(query, best) == 3:
        return title or ""   # مثلاً جستجوی «اسپری»: کلمه‌ی لاتینِ مرتبطی نیست، خود نام محصول
    return best


def _session():
    s = requests.Session()
    s.headers.update(HEADERS)
    return s


def _text(v):
    """متن تمیز: موجودیت‌های HTML، فاصله‌ی نشکن، خط جدید و فاصله‌های تکراری."""
    return clean(html.unescape(str(v or "")).replace("\xa0", " ").replace("\u200f", "").replace("\u200e", ""))


def _result(site, **kw):
    r = {"site": site, "part_number": "", "description": "", "manufacturer": "", "package": "", "url": "",
         "image": "", "price": None, "currency": "toman", "tiers": [], "stock": None, "available": None, "note": ""}
    r.update(kw)
    for k in ("part_number", "description", "manufacturer", "package", "note", "url", "image"):
        r[k] = _text(r[k])
    if r["package"] in ("-", "N/A", "n/a"):
        r["package"] = ""
    # قیمت صفر یا منفی یعنی «قیمت ندارد / استعلامی»
    r["tiers"] = [(q, p) for q, p in r["tiers"] if q and p and p > 0]
    if r["price"] is not None and r["price"] <= 0:
        r["price"] = None
    if r["tiers"] and r["price"] is None:
        r["price"] = r["tiers"][0][1]
    if r["stock"] is not None and r["stock"] < 0:
        r["stock"] = None
    return r


def snapshot(r):
    """خلاصه‌ی پایدار یک نتیجه برای تست‌ها."""
    return {k: r.get(k) for k in ("part_number", "price", "currency", "available", "stock", "url")}


def _safe(fn):
    """برای کارهای موازی: خطای یک درخواست بقیه را خراب نکند (None برمی‌گردد)."""
    try:
        return fn()
    except Exception:  # noqa: BLE001
        return None


def _rial_to_toman(v):
    return round(v / 10) if v else None


# ------------------------------------------------------------------ لیون
def search_lion(query, s):
    base = "https://lionelectronic.ir"
    r = s.get(f"{base}/products", params={"search": query, "searchMode": "text"}, timeout=TIMEOUT)
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "lxml")
    table = soup.select_one("table#dataTable")
    if table is None:
        return []
    heads = [clean(th.get_text()).lower() for th in table.select("thead th")]
    pkg_col = next((i for i, h in enumerate(heads) if h.startswith("package")), None)
    out = []
    for tr in table.select("tbody tr[data-id]"):
        try:   # یک ردیف خراب نباید کل نتیجه‌ی سایت را از بین ببرد
            a = tr.select_one("a.part-number")
            if a is None:
                continue
            tds = tr.find_all("td", recursive=False)
            tiers = []
            for row in tr.select(".pdct-price-row"):
                q, p = row.select_one(".pdct-quantity"), row.select_one(".new-price") or row.select_one(".price-text")
                qty = parse_number(q.get("data-id") or q.get_text()) if q else None
                price = parse_number(p.get_text()) if p else None
                if qty and price:
                    tiers.append((int(qty), _rial_to_toman(price)))
            tiers.sort()
            stock_tag = tr.select_one(".prd-quantity")
            stock = parse_number(stock_tag.get_text()) if stock_tag else None
            note = ""
            if stock_tag is None and len(tds) > 1:   # ناموجود: به‌جای موجودی متنی مثل «به زودی» آمده
                tail = [clean(x) for x in tds[1].find_all(string=True, recursive=False) if clean(x)]
                note = tail[-1] if tail else ""
                for child in tds[1].find_all(["span", "div"], recursive=False):
                    if not child.select(".pdct-price-row, input") and clean(child.get_text()):
                        note = clean(child.get_text())
            desc = [clean(p.get_text()) for p in tr.select(".short-description-in-list p") if clean(p.get_text())]
            brand = tr.select_one("a.brand_tag img")
            img = tr.select_one(".product-thumb img")
            pkg = clean(tds[pkg_col].get_text()) if pkg_col is not None and pkg_col < len(tds) else ""
            out.append(_result(
                "lion", part_number=clean(a.get_text()), description=desc[0] if desc else "",
                manufacturer=brand.get("alt", "") if brand else "", package="" if pkg == "N/A" else pkg,
                url=urljoin(base, a["href"]), image=urljoin(base, img["src"]) if img and img.get("src") else "",
                tiers=tiers, stock=int(stock) if stock is not None else None,
                available=(stock or 0) > 0 if stock_tag else False, note=note))
        except Exception:  # noqa: BLE001
            continue
    return out


# ------------------------------------------------------------------ اسکای‌تک
def search_skytech(query, s):
    base = "https://skytech.ir/"
    r = s.get(f"{base}SearchPart.aspx", params={"Part_Name": query}, timeout=TIMEOUT)
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "lxml")
    if "product_details.aspx" in r.url.lower():
        # فقط یک کالا پیدا شده: سایت مستقیم به صفحه‌ی همان کالا می‌رود (مثلاً DRV8462DDVR)
        row = _safe(lambda: _skytech_product_page(soup, base, r.url))
        return [row] if row else []
    pre = "ContentPlaceHolder1_DataList1_"
    out = []
    for n in range(500):
        pn = soup.find(id=f"{pre}Label3_{n}")
        if pn is None:
            break
        try:   # یک ردیف خراب نباید کل نتیجه‌ی سایت را از بین ببرد
            out.append(_skytech_row(soup, pre, n, pn, base, r.url))
        except Exception:  # noqa: BLE001
            continue
    return out


def _skytech_product_page(soup, base, page_url):
    def txt(id_):
        t = soup.find(id=id_)
        return clean(t.get_text()) if t else ""
    pn = txt("DataList21_Label7_0") or txt("DataList4_Part_NameLabel_0")
    if not pn:
        return None
    tiers = []
    for qty, id_ in ((1, "DataList21_Label1_0"), (10, "DataList21_Label11_0"), (100, "DataList21_Label12_0"),
                     (1000, "DataList21_Label2_0")):
        v = parse_number(txt(id_))
        if v:
            tiers.append((qty, _rial_to_toman(v)))
    m = re.search(r"موجودی\s*در\s*انبار\s*:?\s*([\d۰-۹,٬]+)", soup.get_text(" "))
    stock = int(parse_number(m.group(1))) if m else None
    img = soup.select_one("#DataList20 img[src]")
    origin = txt("DataList21_Label22_0")
    return _result(
        "skytech", part_number=pn,
        description=" — ".join(x for x in (txt("DataList21_Label23_0"), txt("DataList21_Label24_0")) if x),
        package=txt("DataList21_Label21_0"), url=page_url, image=urljoin(base, img["src"]) if img else "",
        tiers=tiers, stock=stock, available=(stock or 0) > 0 if stock is not None else None,
        note="اورجینال" if "ORIGINAL" in origin.upper() else origin)


def _skytech_row(soup, pre, n, pn, base, page_url):
    def txt(name):
        t = soup.find(id=f"{pre}{name}_{n}")
        return clean(t.get_text()) if t else ""
    tiers = []
    for qty, name in ((1, "Pre_PRICELabel"), (10, "New_PRICELabel"), (100, "New2_PRICELabel"),
                      (1000, "New3_PRICELabel")):
        v = parse_number(txt(name))
        if v:
            tiers.append((qty, _rial_to_toman(v)))
    a = pn.find_parent("a", href=True)
    box = pn.find_parent(class_="thumbnail")
    img = box.select_one("img[src*='images/Parts/']") if box else None
    original = box is not None and box.select_one("img[src*='ORIGINAL']") is not None
    stock = parse_number(txt("Label1"))
    fa_cat, en_desc = txt("Label5"), txt("Label4")
    return _result(
        "skytech", part_number=clean(pn.get_text()),
        description=" — ".join(x for x in (fa_cat, en_desc) if x), package=txt("Label6"),
        url=urljoin(base, a["href"]) if a else page_url, image=urljoin(base, img["src"]) if img else "",
        tiers=tiers, stock=int(stock) if stock is not None else None,
        available=(stock or 0) > 0 if stock is not None else None, note="اورجینال" if original else "")


# ------------------------------------------------------------------ جوان الکترونیک
def search_javan(query, s):
    base = "https://www.javanelec.com"
    data = {"SearchFilter": query, "sortColumn": "Price", "sortOrder": "asc", "pageNumber": "1",
            "pageSize": str(min(MAX_RESULTS, 48)), "pti": "", "RouteType": "shop", "productCategory": ""}
    r = s.post(f"{base}/shops/searchproductpost", data=data, timeout=TIMEOUT,
               headers={"X-Requested-With": "XMLHttpRequest", "Referer": f"{base}/shop?searchfilter={quote(query)}"})
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "lxml")
    out = []
    for li in soup.select("#search_result_content > li"):
        try:   # یک ردیف خراب نباید کل نتیجه‌ی سایت را از بین ببرد
            a = li.find("a", href=True)
            info = li.select_one(".en-num")
            fields = [clean(d.get_text()) for d in info.find_all("div", recursive=False)] if info else []
            fields += [""] * (3 - len(fields))
            kind = clean((li.select_one("span[data-prdtype]") or BeautifulSoup("", "lxml")).get_text())
            in_stock = li.get("data-bsktype") == "shopping"
            price_tag = li.select_one(".font-weight-bold.px-01")
            price = parse_number(price_tag.get_text()) if price_tag else None
            note = kind
            if not in_stock:
                lead = re.search(r"تحویل\s*([\d۰-۹]+)\s*روز", li.get_text(" "))
                note = " · ".join(x for x in (kind, f"تحویل {to_en_digits(lead.group(1))} روزه" if lead else "") if x)
            img = li.find("img")
            out.append(_result(
                "javan", part_number=fields[0], manufacturer=fields[1], package=fields[2],
                url=a["href"] if a else "", image=img.get("src", "") if img else "",
                price=_rial_to_toman(price) if in_stock else None, available=in_stock, note=note))
        except Exception:  # noqa: BLE001
            continue
    return out


# ------------------------------------------------------------------ PrestaShop 1.7 (ECA، کویر): جستجوی JSON
def _prestashop(site, search_url, query, s, placeholder_price=0, default_available=None):
    """placeholder_price: قیمتی که سایت برای کالای ناموجود می‌گذارد (کویر: ۲۰۰۰ ریال)."""
    r = s.get(search_url, timeout=TIMEOUT,
              params={"controller": "search", "s": query, "resultsPerPage": MAX_RESULTS, "ajax": 1,
                      "action": "productSearch"},
              headers={"Accept": "application/json", "X-Requested-With": "XMLHttpRequest"})
    r.raise_for_status()
    d = r.json()
    avail = {}
    for art in BeautifulSoup(d.get("rendered_products") or "", "lxml").select("article[data-id-product]"):
        m = art.find("meta", itemprop="availability")
        if m is not None:
            avail[str(art["data-id-product"])] = "InStock" in (m.get("content") or "")
    out = []
    for p in d.get("products") or []:
        try:   # یک محصولِ عجیب نباید کل نتیجه‌ی سایت را خراب کند
            name = clean(p.get("name"))
            cover = ((p.get("cover") or {}).get("bySize") or {}).get("home_default") or {}
            off = parse_number(str(p.get("discount_percentage_absolute") or "")) if p.get("has_discount") else None
            rial = p.get("price_amount")
            placeholder = rial is not None and rial <= placeholder_price
            available = avail.get(str(p.get("id_product")), default_available)
            out.append(_result(
                site, part_number=latin_part(name, query), description=name,
                manufacturer=clean(p.get("manufacturer_name")), url=p.get("url") or p.get("link") or "",
                image=cover.get("url", ""),
                price=None if placeholder else _rial_to_toman(rial),   # قیمتِ بعد از تخفیف
                available=False if placeholder else available,
                note="ناموجود — قیمت با استعلام" if placeholder else (f"{int(off)}٪ تخفیف" if off else "")))
        except Exception:  # noqa: BLE001
            continue
    return out


def search_eca(query, s):
    return _prestashop("eca", "https://eshop.eca.ir/search", query, s)


def search_kavir(query, s):
    # کویر کالای ناموجود را با قیمت نمادین ۲۰۰۰ ریال نشان می‌دهد و بقیه موجودند
    return _prestashop("kavir", "https://kavirelectronic.ir/eshop/search", query, s,
                       placeholder_price=2000, default_available=True)


# ------------------------------------------------------------------ LCSC
def _lcsc_page(s, keyword, page):
    r = s.post("https://wmsc.lcsc.com/ftps/wm/product/query/list", timeout=TIMEOUT,
               json={"keyword": keyword, "currentPage": page, "pageSize": 50},
               headers={"Accept": "application/json, text/plain, */*", "Origin": "https://www.lcsc.com",
                        "Referer": "https://www.lcsc.com/"})
    r.raise_for_status()
    d = r.json()
    if d.get("code") != 200:
        raise RuntimeError(d.get("msg") or "پاسخ نامعتبر از LCSC")
    return (d.get("result") or {}).get("dataList") or []


LCSC_SCAN_PAGES = 4   # جستجوی چندکلمه‌ای: چند صفحه‌ی ۵۰تایی بررسی و محلی فیلتر می‌شود


def search_lcsc(query, s):
    toks = query_tokens(query)
    if len(toks) <= 1:
        items = _lcsc_page(s, query, 1)
    else:
        # جستجوی LCSC کلمه‌ها را «یا» می‌کند (برای «lcd 2.8» هر چیزی با 2.8 ولت/آمپر می‌آید).
        # پس با کلمه‌ی اصلی (بیشترین حرف) و خود عبارت می‌گردیم و فقط آن‌هایی را نگه می‌داریم که همه‌ی کلمه‌ها را دارند.
        main = max(toks, key=lambda t: (len(re.sub(r"[^a-z]", "", t)), len(t)))
        jobs = [(query, 1)] + [(main, p) for p in range(1, LCSC_SCAN_PAGES + 1)]
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(len(jobs)) as pool:
            pages = list(pool.map(lambda j: _safe(lambda: _lcsc_page(s, *j)), jobs))
        if all(p is None for p in pages):
            raise RuntimeError("پاسخی از LCSC نیامد")
        seen, items = set(), []
        for p in (x for page in pages if page for x in page):
            hay = " ".join(str(p.get(k) or "") for k in ("productModel", "productIntroEn", "catalogName",
                                                           "encapStandard", "brandNameEn"))
            if p.get("productCode") not in seen and all_tokens_in(query, hay):
                seen.add(p.get("productCode"))
                items.append(p)
    out = []
    for p in items[:MAX_RESULTS]:
        tiers = [(int(t["ladder"]), float(t.get("usdPrice") or t.get("productPrice") or 0))
                 for t in p.get("productPriceList") or [] if t.get("ladder")]
        tiers = sorted(t for t in tiers if t[1] > 0)
        stock = p.get("stockNumber")
        moq = p.get("minBuyNumber")
        out.append(_result(
            "lcsc", part_number=p.get("productModel") or "", description=p.get("productIntroEn") or "",
            manufacturer=p.get("brandNameEn") or "", package=p.get("encapStandard") or "",
            url=p.get("url") or f"https://www.lcsc.com/product-detail/{p.get('productCode')}.html",
            image=p.get("productImageUrl") or "", currency="usd", tiers=tiers,
            stock=int(stock) if stock is not None else None, available=(stock or 0) > 0,
            note=" · ".join(x for x in (p.get("productCode") or "", f"حداقل {moq} عدد" if moq and moq > 1 else "") if x)))
    return out


def _schema_available(tag):
    """schema.org availability (InStock / OutOfStock / …) -> True/False/None"""
    if tag is None:
        return None
    v = (tag.get("content") or tag.get("href") or "").lower()
    if not v:
        return None
    return "instock" in v.replace(" ", "")


# ------------------------------------------------------------------ کافه ربات (Magento، قیمت تومان)
def search_caferobot(query, s):
    base = "https://thecaferobot.com/store/"
    r = s.get(f"{base}catalogsearch/result/", params={"q": query, "product_list_limit": 36}, timeout=TIMEOUT)
    r.raise_for_status()
    out = []
    for li in BeautifulSoup(r.text, "lxml").select("li.product-item"):
        try:
            a = li.select_one("a.product-item-link")
            if a is None:
                continue
            name = clean(a.get_text())
            final = li.select_one("[data-price-type='finalPrice'][data-price-amount]")
            low = li.select_one(".minimal-price-link [data-price-amount]")
            price = parse_number(final["data-price-amount"]) if final else None
            low_price = parse_number(low["data-price-amount"]) if low else None
            img = li.select_one("img.product-image-photo")
            unavailable = li.select_one(".stock.unavailable, .out-of-stock") is not None
            note = f"در تعداد بالا تا {int(low_price):,} تومان" if low_price and price and low_price < price else ""
            out.append(_result(
                "caferobot", part_number=latin_part(name, query), description=name, url=a["href"],
                image=(img.get("data-src") or img.get("src") or "") if img else "",
                price=round(price) if price else None,
                available=False if unavailable else (True if li.select_one("button.tocart") else None), note=note))
        except Exception:  # noqa: BLE001
            continue
    return out


# ------------------------------------------------------------------ روبوایکیو (بازارچه‌ی چند فروشنده، قیمت ریال)
def search_roboeq(query, s):
    base = "https://roboeq.ir"
    r = s.get(f"{base}/search/q/{quote(query, safe='')}/", timeout=TIMEOUT)
    r.raise_for_status()
    out = []
    for tr in BeautifulSoup(r.text, "lxml").select("tr.get-product-info"):
        try:
            a = tr.select_one("a.title")
            if a is None:
                continue
            h2 = a.select_one("h2") or a
            name = clean(" ".join(h2.find_all(string=True, recursive=False)) or h2.get_text())
            tds = tr.find_all("td", recursive=False)
            cat = tr.select_one("a[href*='/search/category/']")
            seller = clean(tds[2].get_text(" ")) if len(tds) > 2 else ""
            ship = clean(tds[3].get_text(" ")) if len(tds) > 3 else ""
            price_td = tr.select_one(".html-price-td")
            nums = [parse_number(x.get_text()) for x in price_td.select("strong, span span")] if price_td else []
            nums = [n for n in nums if n]
            price = min(nums) if nums else None
            single = price_td.select_one("strong") if price_td else None
            if single is not None and parse_number(single.get_text()):
                price = parse_number(single.get_text())   # «بهترین قیمت تکی»
            img = tr.select_one("img.product-image")
            text = tr.get_text(" ")
            out.append(_result(
                "roboeq", part_number=latin_part(name, query),
                description=" — ".join(x for x in (name, clean(cat.get_text()) if cat else "") if x),
                url=urljoin(base, a["href"]), image=urljoin(base, img["src"]) if img and img.get("src") else "",
                price=_rial_to_toman(price), available=False if ("ناموجود" in text or not price) else True,
                note=" · ".join(x for x in (seller, ship) if x)))
        except Exception:  # noqa: BLE001
            continue
    return out


# ------------------------------------------------------------------ مرک‌کیو / محمد الکترونیک (قیمت ریال)
def search_merqc(query, s):
    base = "https://www.merqc.com"
    r = s.get(f"{base}/site/search", params={"param": query}, timeout=TIMEOUT)
    r.raise_for_status()
    out = []
    for box in BeautifulSoup(r.text, "lxml").select(".product-thumb"):
        try:
            a = box.select_one(".caption h4 a") or box.select_one("a[href*='/item/']")
            if a is None:
                continue
            name = clean(a.get_text())
            price_tag = box.select_one("[itemprop='price']")
            price = parse_number(price_tag.find(string=True, recursive=False) or price_tag.get_text()) if price_tag else None
            desc = box.select_one("p.description")
            img = box.select_one(".image img")
            avail = _schema_available(box.select_one("[itemprop='availability']"))
            if avail is None and box.select_one("button.add-item-cart") is not None:
                avail = True
            pn = latin_part(name, query)
            extra = clean(name.replace(pn, "", 1)) if pn != name else ""   # «NE555P org» -> org
            out.append(_result(
                "merqc", part_number=pn, description=clean(desc.get_text())[:160] if desc else name,
                url=urljoin(base, a["href"]),
                image=urljoin(base, img.get("data-original") or img.get("src") or "") if img else "",
                price=_rial_to_toman(price), available=avail if price else False, note=extra))
        except Exception:  # noqa: BLE001
            continue
    return out


# ------------------------------------------------------------------ ولتاتک (ووکامرس، API عمومی فروشگاه)
def search_voltatech(query, s):
    r = s.get("https://voltatech.ir/wp-json/wc/store/v1/products", timeout=TIMEOUT,
              params={"search": query, "per_page": min(MAX_RESULTS, 50)})
    r.raise_for_status()
    out = []
    for p in r.json():
        try:
            name = clean(BeautifulSoup(p.get("name") or "", "lxml").get_text())
            pr = p.get("prices") or {}
            price = parse_number(str(pr.get("price") or ""))
            if price:
                price = price / (10 ** int(pr.get("currency_minor_unit") or 0))
                if (pr.get("currency_code") or "IRT").upper() == "IRR":
                    price = price / 10
            regular = parse_number(str(pr.get("regular_price") or ""))
            off = round(100 * (1 - float(pr["price"]) / float(pr["regular_price"]))) if p.get("on_sale") and regular else 0
            imgs = p.get("images") or []
            low = p.get("low_stock_remaining")
            out.append(_result(
                "voltatech", part_number=latin_part(name, query), description=name, url=p.get("permalink") or "",
                image=(imgs[0].get("thumbnail") or imgs[0].get("src") or "") if imgs else "",
                price=round(price) if price else None, stock=int(low) if low else None,
                available=bool(p.get("is_in_stock")), note=f"{off}٪ تخفیف" if off > 0 else ""))
        except Exception:  # noqa: BLE001
            continue
    return out


# ------------------------------------------------------------------ آی‌سی کالا (PrestaShop قدیمی، قیمت ریال)
def search_ickala(query, s):
    # سرور آی‌سی کالا کند است (۱۵ تا ۲۰ ثانیه)؛ نتیجه‌ی بقیه‌ی سایت‌ها منتظرش نمی‌ماند
    r = s.get("https://ickala.com/search", params={"search_query": query, "n": MAX_RESULTS}, timeout=45)
    r.raise_for_status()
    out = []
    for li in BeautifulSoup(r.text, "lxml").select("li.ajax_block_product"):
        try:
            box = li.select_one("[itemtype*='schema.org/Product']") or li

            def meta(prop, root=box):
                t = root.find(attrs={"itemprop": prop})
                return (t.get("content") or t.get("href") or clean(t.get_text())) if t else ""
            offer = box.select_one("[itemprop='offers']") or box
            name = meta("name")
            a = li.select_one("a.product-name") or li.find("a", href=True)
            url = meta("url", offer) or (a["href"] if a else "")
            price = parse_number(meta("price", offer))
            cur = (meta("priceCurrency", offer) or "IRR").upper()
            title = clean(a.get("title") or a.get_text()) if a else ""
            out.append(_result(
                "ickala", part_number=meta("mpn") or name, description=title if title and title != name else meta("description")[:160],
                url=url.split("?")[0], image=meta("image"),
                price=(_rial_to_toman(price) if cur == "IRR" else round(price)) if price else None,
                available=_schema_available(offer.find(attrs={"itemprop": "availability"}))))
        except Exception:  # noqa: BLE001
            continue
    return out


# ------------------------------------------------------------------ بای بست (JSON، قیمت تومان، پلکانی)
def search_buybest(query, s):
    data = {"keyword": query, "category": "", "tag": "", "spec_value_ids": "", "position": "", "brand_ids": "",
            "children_ids": "", "tag_ids": "", "buyable": 0, "discounted": 0, "sort": 0, "pageNumber": 1,
            "itemCount": min(MAX_RESULTS, 48), "paginationListCount": 7, "__ajax": 1}
    r = s.post("https://buybestelectronic.ir/ajax/Shop/categorySearch", data=data, timeout=TIMEOUT,
               headers={"X-Requested-With": "XMLHttpRequest",
                        "Referer": f"https://buybestelectronic.ir/shop/part-search?keyword={quote(query)}"})
    r.raise_for_status()
    out = []
    for p in r.json().get("parts") or []:
        try:
            tiers = []
            for t in p.get("price_list") or []:
                v = t.get("discounted_price") or t.get("price")
                if v and t.get("min_quantity"):
                    tiers.append((int(parse_number(str(t["min_quantity"]))), round(float(v))))
            tiers.sort()
            brand = (p.get("brand") or {}).get("name_en") or (p.get("brand") or {}).get("name") or ""
            origin = (p.get("origin") or {}).get("title") or ""
            off = parse_number(str(p.get("discount_percent") or "0"))
            out.append(_result(
                "buybest", part_number=clean(p.get("part_no") or p.get("name")),
                description=clean(p.get("name")) if p.get("name") != p.get("part_no") else "",
                manufacturer=clean(brand), package=clean(p.get("package")), url=p.get("url") or "",
                image=p.get("thumb_url_200") or "", tiers=tiers,
                price=None if tiers else parse_number(str(p.get("discounted_price") or p.get("price") or "")),
                available=bool(p.get("is_available")) if p.get("is_available") is not None else None,
                note=" · ".join(x for x in (origin, f"{int(off)}٪ تخفیف" if off else "") if x)))
        except Exception:  # noqa: BLE001
            continue
    return out


# ------------------------------------------------------------------ فهرست سایت‌ها
SITES = [
    {"key": "lion", "name": "لیون", "home": "https://lionelectronic.ir", "fn": search_lion,
     "page": lambda q: f"https://lionelectronic.ir/products?search={quote(q)}&searchMode=text"},
    {"key": "skytech", "name": "اسکای‌تک", "home": "https://skytech.ir", "fn": search_skytech,
     "page": lambda q: f"https://skytech.ir/SearchPart.aspx?Part_Name={quote(q)}"},
    {"key": "javan", "name": "جوان", "home": "https://www.javanelec.com", "fn": search_javan,
     "page": lambda q: f"https://www.javanelec.com/shop?searchfilter={quote(q)}"},
    {"key": "eca", "name": "ECA", "home": "https://eshop.eca.ir", "fn": search_eca,
     "page": lambda q: f"https://eshop.eca.ir/search?controller=search&s={quote(q)}"},
    {"key": "caferobot", "name": "کافه ربات", "home": "https://thecaferobot.com", "fn": search_caferobot,
     "page": lambda q: f"https://thecaferobot.com/store/catalogsearch/result/?q={quote(q)}"},
    {"key": "roboeq", "name": "روبوایکیو", "home": "https://roboeq.ir", "fn": search_roboeq, "strict": True,
     "page": lambda q: f"https://roboeq.ir/search/q/{quote(q, safe='')}/"},
    {"key": "merqc", "name": "مرک‌کیو", "home": "https://www.merqc.com", "fn": search_merqc,
     "page": lambda q: f"https://www.merqc.com/site/search?param={quote(q)}"},
    {"key": "voltatech", "name": "ولتاتک", "home": "https://voltatech.ir", "fn": search_voltatech,
     "page": lambda q: f"https://voltatech.ir/?s={quote(q)}&post_type=product"},
    {"key": "ickala", "name": "آی‌سی کالا", "home": "https://ickala.com", "fn": search_ickala,
     "page": lambda q: f"https://ickala.com/search?search_query={quote(q)}"},
    {"key": "buybest", "name": "بای بست", "home": "https://buybestelectronic.ir", "fn": search_buybest,
     "page": lambda q: f"https://buybestelectronic.ir/shop/part-search?keyword={quote(q)}"},
    {"key": "kavir", "name": "کویر الکترونیک", "home": "https://kavirelectronic.ir/eshop", "fn": search_kavir, "strict": True,
     "page": lambda q: f"https://kavirelectronic.ir/eshop/search?controller=search&s={quote(q)}"},
    {"key": "lcsc", "name": "LCSC", "group": "intl", "home": "https://www.lcsc.com", "fn": search_lcsc,
     "page": lambda q: f"https://www.lcsc.com/search?q={quote(q)}"},
]
SITE_BY_KEY = {s["key"]: s for s in SITES}

_cache = {}   # (site, query) -> (time, results)


def _token_re(tok):
    """یک کلمه‌ی جستجو به‌صورت کلمه‌ی کامل: «2.8» در «2.8V» هست ولی در «12.8» و «2.85» نه؛
    «lcd» در «LCD,» هست ولی وسط پارت نامبری مثل «TLCDWTW» نه."""
    e = re.escape(tok)
    if re.fullmatch(r"[a-z]+", tok):
        return re.compile(rf"(?<![a-z]){e}(?![a-z])")
    if re.fullmatch(r"[\d.]+", tok):
        return re.compile(rf"(?<![\d.]){e}(?![\d])(?!\.\d)")
    if re.search(r"[a-z\d]", tok):
        return re.compile(rf"(?<![a-z\d]){e}")
    return re.compile(e)   # فارسی: همان زیررشته


# هم‌معنی‌ها: «lcd 2.8» نمایشگر TFT ۲.۸ اینچ با عنوان فارسی را هم پیدا کند و برعکس
_SYNONYM_GROUPS = [
    ["lcd", "tft", "display", "نمایشگر", "ال سی دی", "السیدی", "ال‌سی‌دی"],
    ["oled", "او ال ای دی"],
    ["led", "ال ای دی", "ال‌ای‌دی"],
    ["resistor", "res", "مقاومت"],
    ["capacitor", "cap", "خازن"],
    ["diode", "دیود"],
    ["transistor", "ترانزیستور"],
    ["mosfet", "ماسفت"],
    ["relay", "رله"],
    ["sensor", "سنسور"],
    ["module", "ماژول"],
    ["crystal", "کریستال"],
    ["inductor", "سلف"],
    ["fuse", "فیوز"],
    ["connector", "کانکتور"],
    ["buzzer", "بازر"],
    ["switch", "کلید", "سوئیچ"],
    ["battery", "باتری"],
    ["motor", "موتور"],
    ["inch", "اینچ"],
]
SYNONYMS = {w: g for g in _SYNONYM_GROUPS for w in g}


def query_tokens(query):
    return to_en_digits(clean(query)).lower().split()


# مقدار قطعه‌های پسیو: «10k» = «10kΩ» = «10K OHM» = «10 کیلو اهم» ، «100nf» = «100 نانو» ، «100uf» = «100µF»
_PREFIX = {"p": ["p", "پیکو"], "n": ["n", "نانو"], "u": ["u", "µ", "μ", "میکرو"], "µ": ["u", "µ", "μ", "میکرو"],
           "m": ["m", "میلی"], "k": ["k", "کیلو"]}
_UNIT = r"(?:\s*(?:f|h|ohm|ohms|r|Ω|v|a|w|فاراد|هانری|اهم|ولت|آمپر|وات))?"
_VALUE = re.compile(r"(\d+(?:\.\d+)?)(p|n|u|µ|m|k)(f|h|ohm|ohms|r|Ω)?")


def _value_re(tok):
    m = _VALUE.fullmatch(tok)
    if not m:
        return None
    num, pre = re.escape(m.group(1)), "|".join(re.escape(x) for x in _PREFIX[m.group(2)])
    return re.compile(rf"(?<![\d.]){num}\s*(?:{pre}){_UNIT}(?![a-z])")


def _token_hit(tok, hay):
    rx = _value_re(tok)
    if rx is not None and rx.search(hay):
        return True
    return any(_token_re(w).search(hay) for w in SYNONYMS.get(tok, [tok]))


def all_tokens_in(query, text):
    toks = query_tokens(query)
    hay = to_en_digits(text or "").lower()
    return bool(toks) and all(_token_hit(t, hay) for t in toks)


def relevance(query, part_number, text=""):
    """۰ = پارت نامبر دقیقاً همان، ۱ = با آن شروع می‌شود، ۲ = داخلش هست، ۳ = بقیه"""
    q, pn = norm(query), norm(part_number)
    multi = len(query_tokens(query)) > 1
    if not q:   # عبارت فارسی (مثلاً «اسپری»): همه‌ی کلمه‌ها در عنوان باشند
        return 2 if all_tokens_in(query, f"{part_number} {text}") else 3
    if pn == q:
        return 0
    if pn.startswith(q):
        return 1
    if multi:   # «lcd 2.8»: همه‌ی کلمه‌ها جدا و کامل، نه چسباندن‌شان به هم
        return 2 if all_tokens_in(query, f"{part_number} {text}") else 3
    if q in pn or q in norm(text):
        return 2
    return 3


_MODULE = re.compile(r"(?:^|\s)(?:ماژول|برد|کیت)(?:\s|$)|\b(?:module|board|kit)\b", re.I)


def rank(query, r):
    """ترتیب نمایش: اول خود قطعه، بعد ماژول/بردی که آن قطعه را دارد."""
    text = " ".join(r.get(k) or "" for k in ("description", "package", "manufacturer", "note"))
    v = relevance(query, r["part_number"], text)
    if v < 2 and _MODULE.search(f"{r['part_number']} {r['description']}"):
        v = 2
    return v


_ARABIC = str.maketrans({"ي": "ی", "ى": "ی", "ك": "ک", "ۀ": "ه", "\u200f": "", "\u200e": "", "\xa0": " "})


def normalize_query(query):
    """یکدست کردن عبارت جستجو: ی/ک عربی ← فارسی، ارقام فارسی ← لاتین، فاصله‌ها و گیومه‌ها."""
    q = to_en_digits((query or "").translate(_ARABIC))
    q = q.strip().strip("\"'«»“”")
    return clean(q)


def _transient(e):
    """خطایی که با یک تلاش دوباره ممکن است برطرف شود (قطعی لحظه‌ای، تأخیر، خطای ۵xx/۴۲۹ سرور)."""
    if isinstance(e, (requests.ConnectionError, requests.Timeout)):
        return True
    if isinstance(e, requests.HTTPError) and e.response is not None:
        return e.response.status_code >= 500 or e.response.status_code == 429
    return False


def _fetch(key, query, retries=1):
    for attempt in range(retries + 1):
        try:
            return SITE_BY_KEY[key]["fn"](query, _session())
        except Exception as e:  # noqa: BLE001
            if attempt < retries and _transient(e) and not isinstance(e, requests.ReadTimeout):
                time.sleep(1.5)
                continue
            raise


def search_site(key, query, use_cache=True):
    """نتیجه‌های یک سایت؛ خطا به فراخواننده می‌رسد."""
    query = normalize_query(query)
    if not query:
        return []
    ck = (key, query.lower())
    hit = _cache.get(ck)
    if use_cache and hit and time.time() - hit[0] < CACHE_SECONDS:
        return hit[1]
    results = _ranked(query, _fetch(key, query))
    anchor = _anchor_token(query)
    if anchor and not any(r["rank"] < 3 for r in results):
        # «TL431 SOT-23» یا «LM7805 TO-220»: جستجوی خیلی از سایت‌ها کلمه‌ی اضافه را نمی‌فهمد؛
        # با خود پارت نامبر می‌گردیم و فقط آن‌هایی را نگه می‌داریم که همه‌ی کلمه‌ها را دارند
        extra = _safe(lambda: _ranked(query, _fetch(key, anchor)))
        results = _dedupe(results + [r for r in extra or [] if r["rank"] < 3])
    if SITE_BY_KEY[key].get("strict"):   # جستجوی خود سایت خیلی آزاد است: نتیجه‌ی بی‌ربط حذف شود
        results = [r for r in results if r["rank"] < 3]
    results = results[:MAX_RESULTS]
    _cache[ck] = (time.time(), results)
    return results


def _dedupe(rows):
    """بعضی سایت‌ها (مثلاً آی‌سی کالا) یک محصول را چند بار در نتیجه تکرار می‌کنند."""
    seen, out = set(), []
    for r in rows:
        # آدرس کامل (با ?…)، چون در بعضی سایت‌ها شناسه‌ی محصول همان‌جاست (اسکای‌تک: ?ID_Parts=…)
        key = r["url"].rstrip("/").lower() or id(r)
        if key not in seen:
            seen.add(key)
            out.append(r)
    return out


def _ranked(query, rows):
    rows = _dedupe(rows)
    for r in rows:
        r["rank"] = rank(query, r)
    return rows


def _anchor_token(query):
    """در عبارت چندکلمه‌ای، کلمه‌ای که شبیه پارت نامبر است (حرف + عدد، حداقل ۴ نویسه) — یا None."""
    toks = query_tokens(query)
    if len(toks) < 2:
        return None
    cands = [t for t in toks if len(t) >= 4 and re.search(r"[a-z]", t) and re.search(r"\d", t)
             and not _VALUE.fullmatch(t) and not _PACKAGE.fullmatch(t)]
    return max(cands, key=len) if cands else None


# نام پکیج (SOT-23، TO-220، SOP-8، 0603 …) پارت نامبر نیست
_PACKAGE = re.compile(r"(?:sot|to|sop|soic|dip|pdip|spdip|qfn|dfn|tqfp|lqfp|qfp|sod|sma|smb|smc|tssop|msop|ssop|"
                      r"bga|dpak|d2pak|ipak|smd|sip|zip|so|lga|wson|vson|son|hc|sc)-?\d+[a-z0-9-]*|\d{4}")
