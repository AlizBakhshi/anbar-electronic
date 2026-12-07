"""جستجوی یک قطعه در سایت‌های فروش؛ مستقل از انبار (چیزی در دیتابیس ذخیره نمی‌شود)."""
import threading
import webbrowser

from PySide6.QtCore import QObject, QSize, Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QApplication, QHBoxLayout, QLabel, QMenu, QPushButton, QScrollArea, QVBoxLayout, QWidget

import images
import site_search as ss
from ..theme import Theme, icon
from ..widgets import Button, Card, Col, DataTable, Divider, FlowLayout, PageHeader, SearchBox, Segment, label, shortcut, toast


class SiteSearchWorker(QObject):
    """همه‌ی سایت‌ها هم‌زمان؛ نتیجه‌ی هر سایت همان لحظه که برسد فرستاده می‌شود.
    thread پایتونیِ daemon است تا بستن برنامه وسط جستجو مشکلی نسازد."""
    site_done = Signal(int, str, list, str)   # token, site, results, error

    def __init__(self, token, query, sites, use_cache=True, parent=None):
        super().__init__(parent)
        self.token, self.query, self.sites, self.use_cache = token, query, sites, use_cache

    def start(self):
        for key in self.sites:
            threading.Thread(target=self._one, args=(key,), daemon=True).start()

    def _one(self, key):
        try:
            rows, err = ss.search_site(key, self.query, self.use_cache), ""
        except Exception as e:  # noqa: BLE001
            rows, err = [], _error_text(e)
        try:
            self.site_done.emit(self.token, key, rows, err)
        except RuntimeError:   # صفحه بسته شده
            pass


class ImageFetcher(QObject):
    done = Signal(str, bytes)   # row id, jpeg

    def fetch(self, rid, url):
        def run():
            try:
                data = images.to_jpeg(images.fetch(url, timeout=20), 320)
            except Exception:  # noqa: BLE001
                data = b""
            try:
                self.done.emit(rid, data)
            except RuntimeError:
                pass
        threading.Thread(target=run, daemon=True).start()


def _error_text(e):
    import json
    import requests
    if isinstance(e, requests.Timeout):
        return "سایت در زمان مقرر جواب نداد (کند است یا در دسترس نیست)"
    if isinstance(e, requests.exceptions.SSLError):
        return "مشکل گواهی امنیتی (SSL) سایت"
    if isinstance(e, requests.ConnectionError):
        return "اتصال به سایت برقرار نشد (اینترنت یا خود سایت)"
    if isinstance(e, requests.HTTPError) and e.response is not None:
        code = e.response.status_code
        if code in (403, 429):
            return f"سایت درخواست را رد کرد ({code}) — شاید موقتاً محدود کرده؛ کمی بعد دوباره امتحان کنید"
        return f"خطای سرور سایت ({code})"
    if isinstance(e, (json.JSONDecodeError, ValueError, KeyError, AttributeError, TypeError)):
        return "پاسخ سایت قابل خواندن نبود — احتمالاً ساختار سایت عوض شده"
    return str(e) or type(e).__name__


def fmt_price(v, currency):
    if v is None:
        return "—"
    if currency == "usd":
        return f"${v:,.4f}".rstrip("0").rstrip(".") if v < 1 else f"${v:,.2f}"
    return f"{int(v):,} تومان"


class SiteChip(QPushButton):
    """دکمه‌ی روشن/خاموش یک سایت: تیک، نام و نشان وضعیت (در حال جستجو / تعداد نتیجه / خطا)."""
    solo = Signal(str)

    def __init__(self, site):
        super().__init__()
        self.key, self.home = site["key"], site["home"]
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(32)
        self.state, self.badge_text = "idle", ""
        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 0, 8, 0)
        lay.setSpacing(6)
        self.ico = QLabel()
        self.ico.setFixedSize(14, 14)
        self.txt = QLabel(site["name"])
        self.badge = QLabel()
        self.badge.setAlignment(Qt.AlignCenter)
        self.badge.setMinimumWidth(22)
        self.badge.setFixedHeight(18)
        for w in (self.ico, self.txt, self.badge):
            w.setAttribute(Qt.WA_TransparentForMouseEvents)
            lay.addWidget(w)
        self.badge.hide()
        self.toggled.connect(lambda _: self.restyle())
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._menu)
        Theme.listeners.append(self.restyle)
        self.restyle()

    def sizeHint(self):
        # دکمه با چیدمان داخلی اندازه‌ی واقعی‌اش را خودش گزارش نمی‌کند
        return QSize(self.layout().sizeHint().width(), 32)

    def minimumSizeHint(self):
        return self.sizeHint()

    def _menu(self, pos):
        m = QMenu(self)
        m.addAction("فقط همین سایت", lambda: self.solo.emit(self.key))
        m.addAction(icon("external", size=16), "باز کردن سایت", lambda: webbrowser.open(self.home))
        m.exec(self.mapToGlobal(pos))

    def set_status(self, state, text="", tip=""):
        """state: idle | busy | done | error"""
        self.state, self.badge_text = state, text
        self.setToolTip(tip or self.home)
        self.restyle()

    def restyle(self):
        try:
            c, on = Theme.c, self.isChecked()
        except RuntimeError:
            return
        bg, border, fg = (c["accent_soft"], c["accent"], c["accent_text"]) if on else (c["surface"], c["border2"], c["muted"])
        self.setStyleSheet(f"QPushButton {{ background:{bg}; border:1px solid {border}; border-radius:16px; padding:0;"
                           " min-height:30px; max-height:30px; }}"   # قانون عمومی دکمه (min-height: 34px) را خنثی می‌کند
                           f"QPushButton:hover {{ border-color:{c['accent']}; }}")
        self.txt.setStyleSheet(f"color:{fg}; background:transparent; font-weight:{600 if on else 400};")
        self.ico.setPixmap(icon("check" if on else "x", color=fg, size=14).pixmap(14, 14))
        st = self.state if on else "idle"
        if st == "idle" or (st == "done" and not self.badge_text):
            self.badge.hide()
        else:
            bbg, bfg = {"busy": (c["surface2"], c["faint"]), "error": (c["danger_soft"], c["danger"]),
                        "done": (c["success_soft"], c["success"]) if self.badge_text != "0" else (c["surface2"], c["faint"])}[st]
            self.badge.setText({"busy": "…", "error": "!"}.get(st, self.badge_text))
            self.badge.setStyleSheet(f"background:{bbg}; color:{bfg}; border-radius:9px; padding:0 6px; font-size:8.5pt;"
                                     f" font-weight:600;")
            self.badge.show()
        self.updateGeometry()


def stock_pill(r):
    if r["available"] is False:
        return ("ناموجود", "danger")
    if r["stock"]:
        return (f"{r['stock']:,}", "success")
    if r["available"]:
        return ("موجود", "success")
    return ("نامشخص", "muted")


class SiteSearchPage(QWidget):
    def __init__(self, app):
        super().__init__()
        self.app, self.db = app, app.db
        self.token = 0
        self.results = {}       # site -> [rows]
        self.status = {}        # site -> متن وضعیت
        self.errors = {}        # site -> متن خطا
        self.query = ""
        self.images = ImageFetcher(self)
        self.images.done.connect(self._set_image)
        self.shown_id = None

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(14)
        root.addWidget(PageHeader("جستجو در سایت‌ها", f"قیمت و موجودی یک قطعه هم‌زمان در {len(ss.SITES)} فروشگاه ایرانی و خارجی"))

        bar = QHBoxLayout()
        bar.setSpacing(8)
        self.search = SearchBox("پارت نامبر یا نام قطعه، مثلاً NE555 یا ATMEGA328P-AU… و Enter")
        self.search.setMinimumWidth(360)
        self.search.returnPressed.connect(self.start)
        self.go = Button("جستجو", "search", "Primary")
        self.go.clicked.connect(self.start)
        self.again = Button("", "refresh", "Icon", tip="جستجوی دوباره (نتیجه‌ی تازه از سایت‌ها، بدون حافظه‌ی موقت)")
        self.again.clicked.connect(lambda: self.start(use_cache=False))
        bar.addWidget(self.search, 1)
        bar.addWidget(self.go)
        bar.addWidget(self.again)
        root.addLayout(bar)

        # سایت‌های خاموش ذخیره می‌شوند تا سایت تازه‌اضافه‌شده خودکار روشن باشد
        off = self.db.get_setting("site_search_off", None)
        if off is None:   # تنظیم نسخه‌ی قبلی: فهرست سایت‌های روشن
            old = self.db.get_setting("site_search_sites")
            old_keys = ("lion", "skytech", "javan", "eca", "lcsc")
            off = ",".join(k for k in old_keys if old and k not in old.split(",")) if old else ""
        off = set(off.split(","))
        # --- پنل انتخاب فروشگاه‌ها
        panel = Card(padding=12)
        panel.lay.setSpacing(10)
        head = QHBoxLayout()
        head.setSpacing(8)
        head.addWidget(label("فروشگاه‌ها", "H2"))
        self.sites_info = label("", "Muted")
        head.addWidget(self.sites_info)
        head.addStretch(1)
        all_btn = Button("همه", "check", "Ghost", tip="روشن کردن همه‌ی فروشگاه‌ها")
        all_btn.clicked.connect(lambda: self.set_sites(set(self.checks)))
        none_btn = Button("هیچ‌کدام", "x", "Ghost", tip="خاموش کردن همه؛ بعد فروشگاه‌های دلخواه را روشن کنید")
        none_btn.clicked.connect(lambda: self.set_sites(set()))
        head.addWidget(all_btn)
        head.addWidget(none_btn)
        panel.lay.addLayout(head)
        sites_box = QWidget()
        flow = FlowLayout(sites_box, spacing=8)
        self.checks = {}
        for group, title in (("ir", ""), ("intl", "خارجی:")):
            if title:
                g = label(title, "Faint")
                g.setFixedHeight(32)
                g.setAlignment(Qt.AlignVCenter)
                flow.addWidget(g)
            for s in [s for s in ss.SITES if s.get("group", "ir") == group]:
                chip = SiteChip(s)
                chip.setChecked(s["key"] not in off)
                chip.toggled.connect(self.on_site_toggled)
                chip.solo.connect(self.solo_site)
                flow.addWidget(chip)
                self.checks[s["key"]] = chip
        panel.lay.addWidget(sites_box)
        root.addWidget(panel)

        # --- نوار بالای نتیجه‌ها
        opts = QHBoxLayout()
        opts.setSpacing(12)
        self.count = label("", "Muted")
        self.seg = Segment([("all", "همه"), ("stock", "فقط موجود")])
        self.seg.changed.connect(lambda _: self.apply_filter())
        # نتیجه‌هایی که عبارت جستجو را ندارند (جستجوی آزادِ خود سایت) پیش‌فرض پنهان‌اند
        self.show_weak = False
        self.weak_btn = Button("", kind="Ghost", tip="نتیجه‌هایی که سایت برگردانده ولی عبارت جستجو در آن‌ها پیدا نشد")
        self.weak_btn.clicked.connect(self.toggle_weak)
        self.weak_btn.hide()
        opts.addWidget(self.count)
        opts.addWidget(self.weak_btn)
        opts.addStretch(1)
        opts.addWidget(self.seg)
        root.addLayout(opts)

        def style(row, key):
            if key in ("note", "manufacturer", "package"):
                return "muted"
            if key == "price_sort" and row["price"] is None:
                return "muted"
            return None
        cols = [Col("site_name", "سایت", 92, "center", pill=lambda r: (r["site_name"], "accent" if r["rank"] == 0 else "muted")),
                Col("part_number", "پارت نامبر", 190),
                Col("description", "توضیحات", 200, stretch=True),
                Col("manufacturer", "سازنده", 130, hide=3),
                Col("package", "پکیج", 105, "center", hide=4),
                Col("price_sort", "قیمت (۱ عدد)", 140, "center", "num", fmt=lambda r: fmt_price(r["price"], r["currency"])),
                Col("stock_sort", "موجودی", 96, "center", "num", pill=stock_pill),
                Col("note", "توضیح سایت", 170, hide=1)]
        self.table = DataTable(cols, style, multi=False, empty_text="پارت نامبر را بنویسید و Enter بزنید")
        self.table.activated_row.connect(lambda r: self.open_url(r["url"]))
        self.table.context_menu.connect(self.menu)
        self.table.selection_changed.connect(self.show_detail)
        self.table.typed.connect(lambda ch: (self.search.setFocus(), self.search.setText(self.search.text() + ch)))
        tcard = Card()
        tcard.lay.setContentsMargins(1, 4, 1, 1)
        tcard.lay.addWidget(self.table)

        body = QHBoxLayout()
        body.setSpacing(14)
        body.addWidget(tcard, 1)
        body.addWidget(self._detail_panel())
        root.addLayout(body, 1)
        root.addWidget(label("قیمت سایت‌های ایرانی به تومان و LCSC به دلار است. دوبار کلیک = باز کردن صفحه‌ی محصول در مرورگر.",
                             "Faint"))

        shortcut(self, "Ctrl+C", self.copy_part)
        shortcut(self, "Ctrl+O", lambda: self._cur() and self.open_url(self._cur()["url"]))
        self.update_counts()

    # ------------------------------------------------------------------ detail panel
    def _detail_panel(self):
        c = Card(padding=16)
        c.setFixedWidth(300)
        c.lay.setSpacing(8)
        self.d_img = QLabel()
        self.d_img.setObjectName("Photo")
        self.d_img.setFixedHeight(130)
        self.d_img.setAlignment(Qt.AlignCenter)
        self.d_title = label("", "H2", wrap=True)
        self.d_title.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.d_site = label("", "Muted", wrap=True)
        self.d_desc = label("", None, wrap=True)
        self.d_tiers = label("", None, wrap=True)
        self.d_note = label("", "Muted", wrap=True)
        self.d_open = Button("باز کردن در سایت", "external", "Primary")
        self.d_open.clicked.connect(lambda: self._cur() and self.open_url(self._cur()["url"]))
        self.d_copy = Button("کپی پارت نامبر", "copy")
        self.d_copy.clicked.connect(self.copy_part)
        # محتوا در ناحیه‌ی اسکرول تا در پنجره‌ی کوتاه روی هم نیفتد؛ دکمه‌ها همیشه پایین دیده می‌شوند
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        body = QWidget()
        body.setObjectName("ScrollBody")
        bl = QVBoxLayout(body)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.setSpacing(8)
        for w in (self.d_img, self.d_title, self.d_site, Divider(), self.d_desc, self.d_tiers, self.d_note):
            bl.addWidget(w)
        bl.addStretch(1)
        scroll.setWidget(body)
        c.lay.addWidget(scroll, 1)
        c.lay.addSpacing(8)
        c.lay.addWidget(self.d_open)
        c.lay.addWidget(self.d_copy)
        self.detail = c
        self.show_detail()
        return c

    def _cur(self):
        return self.table.current_row()

    def show_detail(self):
        r = self._cur()
        rid = r["id"] if r else None
        if rid == self.shown_id and rid is not None:
            return
        self.shown_id = rid
        for w in (self.d_open, self.d_copy, self.d_img):
            w.setVisible(bool(r))
        if not r:
            self.d_title.setText("")
            self.d_site.setText("")
            self.d_desc.setText("یک ردیف را انتخاب کنید تا جزئیات و قیمت پلکانی آن این‌جا دیده شود.")
            self.d_tiers.setText("")
            self.d_note.setText("")
            return
        self.d_title.setText(r["part_number"])
        self.d_site.setText(" · ".join(x for x in (r["site_name"], r["manufacturer"], r["package"]) if x))
        self.d_desc.setText(r["description"])
        self.d_desc.setVisible(bool(r["description"]))
        if r["tiers"]:
            lines = [f"<tr><td style='padding:2px 0 2px 14px'>{q:,}+</td><td>{fmt_price(p, r['currency'])}</td></tr>"
                     for q, p in r["tiers"]]
            self.d_tiers.setText("<b>قیمت پلکانی</b><table>" + "".join(lines) + "</table>")
        else:
            self.d_tiers.setText(f"<b>قیمت:</b> {fmt_price(r['price'], r['currency'])}")
        st = stock_pill(r)[0]
        self.d_note.setText(" · ".join(x for x in (f"موجودی: {st}", r["note"]) if x))
        self.d_img.setPixmap(QPixmap())
        self.d_img.setText("…")
        if r["image"]:
            self.images.fetch(r["id"], r["image"])
        else:
            self.d_img.setText("بدون عکس")

    def _set_image(self, want, data):
        r = self._cur()
        if not r or r["id"] != want:
            return
        pm = QPixmap()
        if data and pm.loadFromData(data):
            self.d_img.setPixmap(pm.scaled(260, 120, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        else:
            self.d_img.setText("بدون عکس")

    # ------------------------------------------------------------------ search
    def selected_sites(self):
        return [k for k, cb in self.checks.items() if cb.isChecked()]

    def set_sites(self, keys):
        """روشن کردن دسته‌جمعی؛ یک بار ذخیره و یک بار جستجو."""
        for k, chip in self.checks.items():
            chip.blockSignals(True)
            chip.setChecked(k in keys)
            chip.blockSignals(False)
            chip.restyle()
        self.on_site_toggled()

    def solo_site(self, key):
        self.set_sites({key})

    def on_site_toggled(self):
        self.db.set_setting("site_search_off", ",".join(k for k, cb in self.checks.items() if not cb.isChecked()))
        self.apply_filter()
        missing = [k for k in self.selected_sites() if k not in self.results]
        if self.query and missing:
            self._run(missing, True)

    def start(self, use_cache=True):
        q = self.search.text().strip()
        if not q:
            self.search.setFocus()
            return
        sites = self.selected_sites()
        if not sites:
            toast(self, "حداقل یک سایت را انتخاب کنید", "error")
            return
        self.query = q
        self.token += 1
        self.results, self.status, self.errors = {}, {}, {}
        self.shown_id = None
        self.table.set_rows([], keep_selection=False)
        self.table.empty_text = "در حال جستجو…"
        self._run(sites, use_cache)

    def _run(self, sites, use_cache):
        for k in sites:
            self.status[k] = "…"
        self.update_counts()
        w = SiteSearchWorker(self.token, self.query, sites, use_cache, self)
        w.site_done.connect(self.on_site_done)
        w.start()

    def on_site_done(self, token, key, rows, error):
        if token != self.token:
            return   # نتیجه‌ی جستجوی قبلی
        name = ss.SITE_BY_KEY[key]["name"]
        for i, r in enumerate(rows):
            r.update(id=f"{key}:{i}", site_name=name,
                     price_sort=(r["price"] if r["currency"] == "toman" else 1e12 + r["price"]) if r["price"] else 2e12,
                     stock_sort=r["stock"] if r["stock"] else (0.5 if r["available"] else (0 if r["available"] is False else 0.25)))
        self.results[key] = rows
        self.status[key] = "خطا" if error else str(sum(1 for r in rows if r["rank"] < 3))
        self.errors[key] = error
        self.refresh_table()

    def refresh_table(self):
        # تا وقتی سایت‌ها در حال پاسخ‌اند، بهترین ردیف (اولی) انتخاب می‌ماند
        cur = self._cur() if self.table.hasFocus() else None
        rows = [r for k, rs in self.results.items() for r in rs]
        rows.sort(key=lambda r: (r["rank"], r["available"] is False, r["price_sort"]))
        self.table.set_rows(rows, keep_selection=False)
        self.table.sortByColumn(-1, Qt.AscendingOrder)   # ترتیب پیش‌فرض: مرتبط‌ترین و ارزان‌ترین
        if cur:
            self.table.select_ids({cur["id"]}, cur["id"])
        self.apply_filter()

    def apply_filter(self):
        sites = set(self.selected_sites())
        only_stock = self.seg.value == "stock"
        weak = self.show_weak
        self.table.set_filter(lambda r: r["site"] in sites and (not only_stock or r["available"] is not False)
                              and (weak or r["rank"] < 3))
        if self.table.visible_count() and not self.table.selected_rows():
            self.table.select_first()
        self.update_counts()
        self.table.viewport().update()

    def update_counts(self):
        on = len(self.selected_sites())
        self.sites_info.setText(f"{on} از {len(self.checks)} روشن  ·  کلیک = روشن/خاموش، راست‌کلیک = فقط همین فروشگاه")
        for k, chip in self.checks.items():
            st, home = self.status.get(k), ss.SITE_BY_KEY[k]["home"]
            if st is None:
                chip.set_status("idle")
            elif st == "…":
                chip.set_status("busy", tip=f"در حال جستجو در {home}…")
            elif st == "خطا":
                chip.set_status("error", tip=f"{home}\nخطا: {self.errors.get(k) or 'نامشخص'}")
            else:
                weak_n = sum(1 for r in self.results.get(k, []) if r["rank"] == 3)
                chip.set_status("done", st, f"{home}\n{st} نتیجه‌ی مرتبط" + (f" · {weak_n} کم‌ربط" if weak_n else ""))
        busy = sum(1 for v in self.status.values() if v == "…")
        n = self.table.visible_count()
        sites, only_stock = set(self.selected_sites()), self.seg.value == "stock"
        weak = sum(1 for k, rs in self.results.items() if k in sites for r in rs
                   if r["rank"] == 3 and (not only_stock or r["available"] is not False))
        self.weak_btn.setVisible(bool(weak))
        self.weak_btn.setText(f"پنهان کردن {weak} نتیجه‌ی کم‌ربط" if self.show_weak
                              else f"+ نمایش {weak} نتیجه‌ی کم‌ربط")
        if busy:
            self.count.setText(f"{n} نتیجه — منتظر {busy} سایت…")
            self.table.empty_text = "در حال جستجو…"
        elif self.query:
            self.count.setText(f"{n} نتیجه")
            self.table.empty_text = (f"نتیجه‌ی مرتبطی برای «{self.query}» پیدا نشد — {weak} نتیجه‌ی کم‌ربط پنهان است"
                                     if weak and not n else f"برای «{self.query}» نتیجه‌ای پیدا نشد")
        else:
            self.count.setText("")

    def toggle_weak(self):
        self.show_weak = not self.show_weak
        self.apply_filter()

    # ------------------------------------------------------------------ actions
    def open_url(self, url):
        if url:
            webbrowser.open(url)

    def copy_part(self):
        r = self._cur()
        if r:
            QApplication.clipboard().setText(r["part_number"])
            toast(self, f"{r['part_number']} کپی شد")

    def menu(self, pos):
        r = self._cur()
        if not r:
            return
        m = QMenu(self)
        m.addAction(icon("external", size=16), "باز کردن صفحه‌ی محصول\tCtrl+O", lambda: self.open_url(r["url"]))
        m.addAction(icon("search", size=16), f"نتایج جستجو در سایت {r['site_name']}",
                    lambda: self.open_url(ss.SITE_BY_KEY[r["site"]]["page"](self.query)))
        m.addSeparator()
        m.addAction(icon("copy", size=16), "کپی پارت نامبر\tCtrl+C", self.copy_part)
        m.addAction(icon("copy", size=16), "کپی لینک", lambda: (QApplication.clipboard().setText(r["url"]),
                                                               toast(self, "لینک کپی شد")))
        m.exec(pos)

    def refresh(self):
        pass   # به دیتابیس انبار وابسته نیست

    def showEvent(self, e):
        super().showEvent(e)
        if not self.query:
            self.search.setFocus()
