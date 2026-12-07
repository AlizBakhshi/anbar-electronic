"""فروشنده‌های آنلاین (لیون، اسکای‌تک، جوان الکترونیک) با یک رابط مشترک.

هر ماژول فروشنده این‌ها را دارد: search_product، fetch_product_info، product_id_from_link، search_url، CART_URL
و یک کلاس اتصال (ورود، fetch_order_list، fetch_order_items، add_to_cart، cart_product_ids).
دسته‌بندی قطعه‌ها فقط از لیون می‌آید.
"""
import javan_client
import lion_client
import skytech_client

ORDER = ["lion", "skytech", "javan"]
MODULES = {"lion": lion_client, "skytech": skytech_client, "javan": javan_client}
NAMES = {"lion": "لیون الکترونیک", "skytech": "اسکای‌تک", "javan": "جوان الکترونیک"}
SHORT = {"lion": "لیون", "skytech": "اسکای‌تک", "javan": "جوان"}
DOMAINS = {"lion": "lionelectronic.ir", "skytech": "skytech.ir", "javan": "javanelec.com"}
SITES = {"lion": "lionelectronic.ir", "skytech": "skytech.ir", "javan": "javanelec.com"}
USER_HINT = {"lion": "نام کاربری لیون", "skytech": "شماره موبایل", "javan": "ایمیل یا موبایل"}
LoginError = lion_client.LoginError


def module(key):
    return MODULES[key]


def is_enabled(db, key):
    """همه‌ی فروشنده‌ها اختیاری‌اند و پیش‌فرض خاموش."""
    return db.get_setting(f"{key}_enabled", "0") == "1"


def enabled(db):
    return [k for k in ORDER if is_enabled(db, k)]


def creds(db, key):
    return db.get_setting(f"{key}_user"), db.get_setting(f"{key}_pass")


def of_link(link):
    """فروشنده‌ی یک لینک خرید (یا None)."""
    low = (link or "").lower()
    return next((k for k in ORDER if DOMAINS[k] in low), None)


def product_id(link):
    key = of_link(link)
    return MODULES[key].product_id_from_link(link) if key else None


def client(key, user, pwd, captcha_callback=None, log=print):
    if key == "lion":
        return lion_client.LionClient(user, pwd, captcha_callback=captcha_callback, log=log)
    return MODULES[key].Client(user, pwd, captcha_callback=captcha_callback, log=log)


def order_link(order):
    """لینک دیدن سفارش در سایت (اسکای‌تک صفحه‌ی جداگانه برای هر سفارش ندارد)."""
    return order["url"] or ""


def best_offer(offers, keys, qty):
    """ارزان‌ترین خرید qty عدد از بین قیمت‌های فروشگاه‌ها (part_offers) -> (فروشگاه، قیمت واحد، موجود کافی؟) یا None.
    فقط تطابق دقیق و غیرناموجود؛ قیمت پلکانی و حداقل سفارش حساب می‌شود؛ موجودی کافی مقدم است."""
    from db import Database
    cands = []
    for k, o in (offers or {}).items():
        if k not in keys or not o["exact"] or o["stock"] == 0:
            continue
        price = Database.offer_price(o, max(qty, o["moq"] or 1))
        if price:
            enough = o["stock"] is None or o["stock"] < 0 or o["stock"] >= qty
            cands.append((not enough, price, k))
    if not cands:
        return None
    short, price, k = min(cands)
    return k, price, not short


def preferred_offer(offers, keys, qty, link):
    """خرید از فروشگاهِ «لینک خرید» قطعه در انبار، اگر آن‌جا قیمت دارد و ناموجود نیست؛ وگرنه ارزان‌ترین."""
    own = of_link(link)
    if own in keys and own in (offers or {}):
        hit = best_offer({own: offers[own]}, [own], qty)
        if hit:
            return hit
    return best_offer(offers, keys, qty)
