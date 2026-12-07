"""لیست خرید: کم‌موجودها و کمبود پروژه‌ها، قیمت هر قلم در هر فروشگاه، انتخاب فروشگاه و افزودن به سبد خرید.

هر فروشگاه روشن یک ستون دارد: قیمت واحد برای همان تعداد (با قیمت پلکانی). ارزان‌ترینِ موجود سبز است و
«فروشگاه انتخابی» هر ردیف با ● مشخص می‌شود (پیش‌فرض همان ارزان‌ترین؛ با کلیک روی خانه عوض می‌شود).
«افزودن به سبد خرید» هر قلم را به سبد فروشگاه انتخابی خودش می‌فرستد.
"""
import csv
import json
import webbrowser
from datetime import datetime

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QFileDialog, QHBoxLayout, QMenu, QVBoxLayout, QWidget

import suppliers
from ..dialogs import PartSearchInput, FormDialog, line, spin
from ..theme import icon
from ..widgets import Button, Card, Col, DataTable, PageHeader, confirm, first_part, fmt_int, fmt_money, label, shortcut, toast

BUYABLE = ("ok", "low", "link")   # حالت‌هایی از خانه که می‌شود از آن فروشگاه خرید


def buy_url(r):
    """لینک خرید قطعه: صفحه‌ی محصول در فروشگاه انتخابی، یا هر لینکی که برای قطعه ثبت شده."""
    k = r.get("chosen")
    if k and r["cells"].get(k, {}).get("url"):
        return r["cells"][k]["url"]
    link = (r.get("purchase_link") or "").strip()
    return link if link.startswith("http") else None


def store_pill(key):
    def pill(r):
        c = r["cells"].get(key)
        if c is None:
            return ("—" if r["checked"] else "", "muted")
        chosen = r.get("chosen") == key
        mark = "● " if chosen else ""
        st = c["state"]
        if st == "near":
            return (f"مشابه · {fmt_money(c['price'])}" if c["price"] else "مشابه", "warning")
        if st == "out":
            return ("ناموجود", "muted")
        if st == "link":
            return (f"{mark}قیمت؟", "accent" if chosen else "plain")
        text = mark + fmt_money(c["price"]) + (" ⚠" if st == "low" else "")
        if chosen and r.get("in_cart"):
            text += " ✓"
        kind = "success" if r.get("cheapest") == key else "accent" if chosen else "plain"
        return (text, kind)
    return pill


def cell_tip(r, key):
    c = r["cells"].get(key)
    name = suppliers.NAMES[key]
    if c is None:
        return f"{name}: پیدا نشد" if r["checked"] else f"{name}: هنوز بررسی نشده («به‌روزرسانی قیمت‌ها»)"
    lines = [name]
    if c["state"] == "near":
        lines.append(f"پارت نامبر دقیقاً یکی نیست: {c['pn']}")
    if c["tiers"]:
        lines.append("قیمت پلکانی: " + "  ·  ".join(f"{q}+: {fmt_money(p)}" for q, p in c["tiers"]))
    if c.get("moq") and c["moq"] > r["quantity"]:
        lines.append(f"حداقل سفارش {fmt_int(c['moq'])} عدد (قیمت برای همین تعداد حساب شده)")
    stock = c.get("stock")
    if stock is not None:
        lines.append("ناموجود" if stock == 0 else "موجود" if stock < 0 else f"موجودی: {fmt_int(stock)}"
                     + ("  ⚠ کمتر از تعداد خرید" if 0 < stock < r["quantity"] else ""))
    if c["state"] in BUYABLE:
        lines.append("کلیک = خرید از این فروشگاه   ·   دابل‌کلیک = باز کردن صفحه‌ی محصول")
    elif c.get("url"):
        lines.append("دابل‌کلیک = باز کردن صفحه‌ی محصول")
    return "\n".join(lines)


class ShoppingPage(QWidget):
    def __init__(self, app):
        super().__init__()
        self.app, self.db = app, app.db
        self._auto_tried = set()
        self._results, self._queue = [], []
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(14)
        self.header = PageHeader("لیست خرید", "قطعه‌هایی که باید سفارش داده شوند")
        b_low = Button("افزودن کم‌موجودها", "alert", tip="قطعه‌هایی که از حداقل موجودی کمترند")
        b_low.clicked.connect(self.add_low)
        self.cart_btn = Button("افزودن به سبد خرید", "cart", "Primary",
                               tip="قلم‌های انتخاب‌شده (یا همه)، هر کدام به سبد خرید فروشگاه انتخابی خودش (●)")
        self.cart_btn.clicked.connect(self.add_all_to_carts)
        self.compare_btn = Button("به‌روزرسانی قیمت‌ها", "refresh",
                                  tip="قیمت و موجودی قلم‌های انتخاب‌شده (یا همه) در فروشگاه‌های روشن، دوباره از سایت‌ها")
        self.compare_btn.clicked.connect(lambda: self.compare_prices())
        b_add = Button("افزودن قطعه", "plus", tip="Enter")
        b_add.clicked.connect(self.add)
        self.header.add(b_low, b_add, self.compare_btn, self.cart_btn)
        root.addWidget(self.header)
        from PySide6.QtWidgets import QProgressBar
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(6)
        self.progress.hide()
        root.addWidget(self.progress)

        bar = QHBoxLayout()
        bar.setSpacing(8)
        for text, ic, fn, tip in [("باز کردن لینک‌ها", "external", self.open_links, "Ctrl+O"),
                                  ("کپی لیست", "copy", self.copy, "Ctrl+C"),
                                  ("خروجی اکسل", "file", self.export, None)]:
            b = Button(text, ic, tip=tip)
            b.clicked.connect(fn)
            bar.addWidget(b)
        bar.addStretch(1)
        self.summary = label("", "Muted")
        bar.addWidget(self.summary)
        done = Button("خریده شد / حذف", "check", "Danger", "Delete")
        done.clicked.connect(self.remove)
        bar.addWidget(done)
        root.addLayout(bar)

        cols = [Col("part_number", "پارت نامبر", 190),
                Col("desc", "توضیحات", 220, stretch=True),
                Col("quantity", "تعداد خرید", 85, "center", "int"),
                Col("stock", "موجودی", 70, "center", "int", hide=3),
                Col("min_quantity", "حداقل", 60, "center", "int", hide=1)]
        cols += [Col(f"s_{k}", suppliers.SHORT[k], 135, "center", "money", pill=store_pill(k)) for k in suppliers.ORDER]
        cols += [Col("est", "برآورد (ریال)", 115, "center", "money", hide=2),
                 Col("source", "دلیل", 120, "center", hide=4,
                     pill=lambda r: (r["source"] or "", "accent" if "پروژه" in (r["source"] or "")
                                     else "warning" if r["source"] == "کم‌موجود" else "muted"))]
        self.table = DataTable(cols, empty_text="لیست خرید خالی است 🎉")
        self.table.doubleClicked.disconnect()
        self.table.doubleClicked.connect(self.on_double)
        self.table.clicked.connect(self.on_click)
        self.table.entered.connect(self.on_hover)
        self.table.context_menu.connect(self.menu)
        c = Card()
        c.lay.setContentsMargins(1, 4, 1, 1)
        c.lay.addWidget(self.table)
        root.addWidget(c, 1)
        self.totals = label("", "Muted")
        self.totals.setTextFormat(Qt.RichText)
        root.addWidget(self.totals)
        self.note = label("● = فروشگاهی که از آن می‌خرید (کلیک روی خانه‌ی دیگر عوضش می‌کند)   ·   سبز = ارزان‌ترینِ موجود   ·   "
                          "قیمت = قیمت واحد برای همین تعداد   ·   ⚠ = موجودی کمتر از تعداد خرید", "Faint")
        root.addWidget(self.note)
        shortcut(self, "Ctrl+C", self.copy)
        shortcut(self, "Ctrl+O", self.open_links)

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Return, Qt.Key_Enter) and not e.modifiers():
            self.add()
        elif e.key() == Qt.Key_Delete:
            self.remove()
        else:
            super().keyPressEvent(e)

    # ------------------------------------------------------------------ data
    def _cells(self, s, offs, keys):
        """{فروشگاه: {state, price, url, pid, stock, moq, tiers, pn}} برای یک قلم."""
        cells = {}
        q = s["quantity"]
        for k in keys:
            o = offs.get(k)
            if o is None:
                continue
            try:
                tiers = [(int(a), b) for a, b in json.loads(o["tiers"] or "[]")]
            except ValueError:
                tiers = []
            price = self.db.offer_price(o, max(q, o["moq"] or 1))
            stock = o["stock"]
            if not o["exact"]:
                state = "near"
            elif stock == 0:
                state = "out"
            elif not price:
                state = "link"
            else:
                state = "low" if stock is not None and 0 < stock < q else "ok"
            cells[k] = {"state": state, "price": price, "url": o["url"], "stock": stock, "moq": o["moq"],
                        "tiers": tiers, "pn": o["supplier_pn"],
                        "pid": suppliers.module(k).product_id_from_link(o["url"])}
        # لینک خرید خود قطعه (اگر برای آن فروشگاه هنوز قیمتی نیست)
        own = suppliers.of_link(s["purchase_link"])
        pid = suppliers.product_id(s["purchase_link"]) if own else None
        if own in keys and pid and own not in cells:
            cells[own] = {"state": "link", "price": None, "url": s["purchase_link"], "stock": None, "moq": None,
                          "tiers": [], "pn": s["part_number"], "pid": pid}
        return cells

    def refresh(self):
        keys = suppliers.enabled(self.db)
        self.table.set_off({f"s_{k}" for k in suppliers.ORDER if k not in keys})
        for w in (self.cart_btn, self.compare_btn, self.note):
            w.setVisible(bool(keys))
        offers = self.db.offers_map()
        rows, unchecked = [], []
        total = 0
        per_store = {}
        for s in self.db.shopping_list():
            r = dict(s)
            r["desc"] = first_part(s["description"])
            r["stock"] = s["stock"] or 0
            offs = offers.get(s["part_id"], {}) if s["part_id"] else {}
            r["checked"] = bool(offs)
            r["cells"] = cells = self._cells(s, offs, keys)
            priced = sorted((c["price"], k) for k, c in cells.items() if c["state"] in ("ok", "low") and c["price"])
            full = [x for x in priced if cells[x[1]]["state"] == "ok"]
            r["cheapest"] = (full or priced)[0][1] if priced else None
            want = s["supplier"]
            if want in cells and cells[want]["state"] in BUYABLE:
                r["chosen"], r["chosen_auto"] = want, False
            else:
                buyable = [k for k in keys if k in cells and cells[k]["state"] in BUYABLE]
                r["chosen"] = r["cheapest"] or (buyable[0] if buyable else None)
                r["chosen_auto"] = True
            r["in_cart"] = bool(s["cart_at"])
            ch = cells.get(r["chosen"]) if r["chosen"] else None
            unit = ch["price"] if ch and ch["price"] else (s["unit_price"] or 0)
            r["est"] = unit * s["quantity"]
            if r["chosen"]:
                st = per_store.setdefault(r["chosen"], [0, 0])
                st[0] += 1
                st[1] += r["est"]
            if s["part_id"] and not offs and keys:
                unchecked.append(s["part_id"])
            total += r["est"]
            for k in suppliers.ORDER:   # برای مرتب‌سازی ستون فروشگاه‌ها بر اساس قیمت
                c = cells.get(k)
                r[f"s_{k}"] = c["price"] if c and c["price"] else None
            rows.append(r)
        self.table.set_rows(rows)
        self.summary.setText(f"{len(rows)} قلم  ·  برآورد {fmt_money(total)} ریال" if rows else "")
        self.totals.setText("   |   ".join(
            f"<b>{suppliers.SHORT[k]}</b>: {per_store[k][0]} قلم · {fmt_money(per_store[k][1])} ریال"
            for k in suppliers.ORDER if k in per_store))
        self.totals.setVisible(bool(per_store))
        # قلم‌های تازه‌ای که هنوز قیمت ندارند: خودکار و بی‌صدا
        todo = [i for i in unchecked if i not in self._auto_tried]
        if todo:
            self._auto_tried.update(todo)
            self.compare_prices(todo, quiet=True)

    def _search(self, part_number):
        keys = suppliers.enabled(self.db) or ["lion"]
        return suppliers.module(keys[0]).search_url(part_number)

    def _pn_input(self, text=""):
        return PartSearchInput(self.db, text, "پارت نامبر یا بخشی از توضیحات")

    # ------------------------------------------------------------------ rows
    def add(self):
        f = FormDialog(self, "افزودن به لیست خرید", [
            ("pn", "پارت نامبر", self._pn_input()), ("qty", "تعداد", spin(1, 1000000, 1)),
            ("note", "یادداشت", line("", "اختیاری"))])
        f.validator = lambda v: "پارت نامبر را بنویسید" if not v["pn"] else None
        if f.exec():
            v = f.values()
            self.db.add_shopping(v["pn"], v["qty"], "دستی", v["note"])
            self.app.data_changed()

    def edit(self, row):
        f = FormDialog(self, "ویرایش", [("qty", "تعداد خرید", spin(row["quantity"], 1000000, 1)),
                                        ("note", "یادداشت", line(row["note"] or ""))], subtitle=row["part_number"])
        if f.exec():
            v = f.values()
            self.db.update_shopping(row["id"], quantity=v["qty"], note=v["note"])
            self.app.data_changed()

    def add_low(self):
        low = self.db.low_stock_parts()
        for p in low:
            self.db.add_shopping(p["part_number"], p["min_quantity"] - p["quantity"], "کم‌موجود")
        self.app.data_changed()
        toast(self, f"{len(low)} قطعه‌ی کم‌موجود اضافه شد" if low else
              "قطعه‌ی کم‌موجودی نیست (حداقل موجودی را در ویرایش قطعه تعیین کنید)")

    def remove(self):
        rows = self.table.selected_rows()
        if rows:
            self.db.delete_shopping([r["id"] for r in rows])
            self.app.data_changed()
            toast(self, f"{len(rows)} قلم از لیست خرید حذف شد")

    def _rows(self):
        return self.table.selected_rows() or self.table.model_.rows

    # ------------------------------------------------------------------ store cells
    def _store_at(self, index):
        key = self.table.cols[index.column()].key
        return key[2:] if key.startswith("s_") else None

    def on_click(self, index):
        """کلیک روی خانه‌ی یک فروشگاه = خرید این قلم از همان فروشگاه (کلیک دوباره = برگشت به ارزان‌ترین)."""
        from ..widgets import RowRole
        k = self._store_at(index)
        r = index.data(RowRole)
        if not k or not r:
            return
        c = r["cells"].get(k)
        if not c or c["state"] not in BUYABLE:
            return
        if r["chosen"] == k and not r["chosen_auto"]:
            self.db.update_shopping(r["id"], supplier=None)
            toast(self, f"{r['part_number']}: برگشت به ارزان‌ترین فروشگاه")
        elif r["chosen"] != k:
            self.db.update_shopping(r["id"], supplier=k)
        else:
            return
        self.refresh()

    def on_double(self, index):
        from ..widgets import RowRole
        r = index.data(RowRole)
        if not r:
            return
        k = self._store_at(index)
        if k:
            c = r["cells"].get(k)
            webbrowser.open(c["url"] if c and c.get("url") else suppliers.module(k).search_url(r["part_number"]))
        else:
            self.edit(r)

    def on_hover(self, index):
        from ..widgets import RowRole
        r = index.data(RowRole)
        k = self._store_at(index)
        tip = cell_tip(r, k) if k and r else ""
        clickable = bool(k and r and r["cells"].get(k) and r["cells"][k]["state"] in BUYABLE)
        self.table.viewport().setCursor(Qt.PointingHandCursor if clickable else Qt.ArrowCursor)
        self.table.setToolTip(tip)

    # ------------------------------------------------------------------ export
    def open_links(self):
        rows = self._rows()
        if len(rows) > 8 and not confirm(self, "باز کردن لینک‌ها", f"{len(rows)} صفحه در مرورگر باز شود؟"):
            return
        for r in rows:
            webbrowser.open(buy_url(r) or self._search(r["part_number"]))

    def copy(self):
        rows = self._rows()
        QApplication.clipboard().setText("\n".join(f"{r['part_number']}\t{r['quantity']}" for r in rows))
        toast(self, f"{len(rows)} ردیف کپی شد")

    def export(self):
        path, _ = QFileDialog.getSaveFileName(self, "ذخیره", f"shopping_{datetime.now():%Y%m%d}.csv", "CSV (*.csv)")
        if not path:
            return
        keys = suppliers.enabled(self.db)
        with open(path, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(["پارت نامبر", "تعداد", "توضیحات", "موجودی", "فروشگاه", "برآورد (ریال)", "دلیل", "لینک"]
                       + [f"قیمت {suppliers.SHORT[k]}" for k in keys])
            for r in self._rows():
                w.writerow([r["part_number"], r["quantity"], r["description"], r["stock"],
                            suppliers.SHORT.get(r["chosen"], ""), int(r["est"]), r["source"],
                            buy_url(r) or self._search(r["part_number"])]
                           + [int(r["cells"][k]["price"]) if k in r["cells"] and r["cells"][k]["price"] else ""
                              for k in keys])
        toast(self, "فایل ذخیره شد")

    # ------------------------------------------------------------------ قیمت فروشگاه‌ها
    def compare_prices(self, part_ids=None, quiet=False):
        from ..workers import PriceCompareWorker
        keys = suppliers.enabled(self.db)
        if part_ids is None:
            part_ids = [r["part_id"] for r in self._rows() if r.get("part_id")]
        if not keys or not part_ids:
            if not quiet:
                toast(self, "قطعه‌ای که در انبار تعریف شده باشد در لیست نیست" if keys else
                      "هیچ فروشگاهی روشن نیست — در تنظیمات روشن کنید")
            return
        if getattr(self, "compare_worker", None) and self.compare_worker.isRunning():
            return
        w = PriceCompareWorker(part_ids, keys)
        self.compare_worker = w
        self.compare_btn.setEnabled(False)
        self.progress.setRange(0, 0)
        self.progress.show()

        def on_progress(i, n, text):
            self.progress.setRange(0, max(n, 1))
            self.progress.setValue(i)

        def on_done(found, err):
            self.progress.hide()
            self.compare_btn.setEnabled(True)
            self.app.data_changed()
            if err:
                toast(self, f"خطا: {err}")
            elif not quiet:
                toast(self, f"قیمت {len(part_ids)} قلم در {len(keys)} فروشگاه به‌روز شد")
        w.progress.connect(on_progress)
        w.done.connect(on_done)
        w.start()

    # ------------------------------------------------------------------ سبد خرید
    def add_all_to_carts(self):
        """هر قلم به سبد فروشگاه انتخابی خودش؛ فروشگاه‌ها یکی‌یکی."""
        rows = self._rows()
        groups, skipped = {}, []
        for r in rows:
            k = r.get("chosen")
            if k and r["cells"].get(k, {}).get("pid"):
                groups.setdefault(k, []).append(r)
            else:
                skipped.append(r["part_number"])
        if not groups:
            toast(self, "هیچ قلمی فروشگاه ندارد — «به‌روزرسانی قیمت‌ها» را بزنید")
            return
        missing = [k for k in groups if not all(suppliers.creds(self.db, k))]
        if missing:
            toast(self, "ابتدا نام کاربری و رمز " + "، ".join(suppliers.NAMES[k] for k in missing) + " را در تنظیمات وارد کنید")
            return
        order = sorted(groups.items(), key=lambda kv: suppliers.ORDER.index(kv[0]))
        lines = [f"{suppliers.NAMES[k]}: {len(v)} قلم · برآورد {fmt_money(sum(r['est'] for r in v))} ریال" for k, v in order]
        again = [r for v in groups.values() for r in v if r.get("in_cart")]
        msg = "این قلم‌ها به سبد خرید حساب شما در هر فروشگاه اضافه شوند؟\n\n" + "\n".join(lines)
        if again:
            msg += f"\n\n⚠ {len(again)} قلم قبلاً به سبد اضافه شده‌اند و تعدادشان دوباره اضافه می‌شود."
        if skipped:
            msg += f"\n\n{len(skipped)} قلم در هیچ فروشگاهی پیدا نشده‌اند و رد می‌شوند."
        msg += "\n\nخرید انجام نمی‌شود؛ فقط سبدها پر می‌شوند و پرداخت را خودتان در هر سایت انجام می‌دهید."
        if not confirm(self, "افزودن به سبد خرید", msg, "افزودن به سبدها"):
            return
        self._queue = order
        self._results = []
        self._next_store()

    def _next_store(self):
        if self._queue:
            k, rows = self._queue.pop(0)
            self.add_to_cart(k, rows, ask=False, then=self._next_store)
        else:
            self._show_results()

    def add_to_cart(self, key, rows=None, ask=True, then=None):
        """قلم‌ها را به سبد یک فروشگاه اضافه می‌کند (از صف همه‌ی فروشگاه‌ها)."""
        from ..dialogs import CaptchaDialog
        from ..widgets import info
        from ..workers import CartWorker
        name = suppliers.NAMES[key]
        rows = rows if rows is not None else self._rows()
        ready = [r for r in rows if r["cells"].get(key, {}).get("pid") and r["cells"][key]["state"] in BUYABLE]
        missing = [r["part_number"] for r in rows if r not in ready]
        if not ready:
            info(self, f"سبد خرید {name}", f"هیچ‌کدام از این قلم‌ها در {name} موجود یا پیدا نشده‌اند.")
            return
        user, pwd = suppliers.creds(self.db, key)
        if not user or not pwd:
            toast(self, f"ابتدا نام کاربری و رمز {name} را در تنظیمات وارد کنید")
            return
        if ask:
            msg = (f"{len(ready)} قلم با تعداد لیست خرید به سبد خرید حساب {name} شما اضافه شود؟\n"
                   f"برآورد: {fmt_money(sum(r['est'] for r in ready))} ریال")
            if missing:
                msg += f"\n\n{len(missing)} قلم در {name} موجود یا پیدا نشده‌اند و رد می‌شوند."
            msg += "\n\nخرید انجام نمی‌شود؛ فقط سبد پر می‌شود و پرداخت را خودتان در سایت انجام می‌دهید."
            if not confirm(self, f"افزودن به سبد خرید {name}", msg, "افزودن به سبد"):
                return
            self._results = []
        items = [(r["id"], r["part_number"], r["cells"][key]["pid"], int(r["quantity"]), r["cells"][key]["url"])
                 for r in ready]
        w = CartWorker(user, pwd, items, key)
        self.worker = w
        self.cart_btn.setEnabled(False)
        self.progress.setRange(0, len(items))
        self.progress.setValue(0)
        self.progress.show()

        def on_progress(i, n, text):
            self.progress.setValue(i)
            if text:
                self.summary.setText(f"{suppliers.SHORT[key]}: {text}")

        def on_captcha(img):
            d = CaptchaDialog(self, img)
            w.provide_captcha(d.code.text().strip() if d.exec() else "")

        def on_done(results, error):
            self.progress.hide()
            self.cart_btn.setEnabled(True)
            self._results.append((key, results, error, missing))
            self.app.data_changed()
            (then or self._show_results)()

        w.progress.connect(on_progress)
        w.need_captcha.connect(on_captcha)
        w.done.connect(on_done)
        w.start()

    def _show_results(self):
        from ..widgets import BaseDialog
        if not self._results:
            return
        d = BaseDialog(self, "سبد خرید", "", 560)
        btns = QHBoxLayout()
        for key, res, error, missing in self._results:
            ok = [r for r in res if r[2]]
            bad = [r for r in res if not r[2]]
            lines = [f"<b>{suppliers.NAMES[key]}</b>"]
            if error:
                lines.append(f"✗ {error}")
            if ok:
                lines.append(f"✓ {len(ok)} قلم به سبد خرید اضافه شد.")
            lines += [f"✗ {pn}: {m}" for _, pn, _, m in bad]
            if missing:
                lines.append(f"— {len(missing)} قلم رد شد: " + "، ".join(missing[:8]) + ("…" if len(missing) > 8 else ""))
            lb = label("<br>".join(lines), "Muted", wrap=True)
            lb.setTextFormat(Qt.RichText)
            d.body.addWidget(lb)
            if ok:
                b = Button(f"سبد {suppliers.SHORT[key]}", "external", "Primary")
                b.clicked.connect(lambda _=False, k=key: webbrowser.open(suppliers.module(k).CART_URL))
                btns.addWidget(b)
        btns.addStretch(1)
        d.body.addLayout(btns)
        d.add_buttons("بستن", None)
        self._results = []
        d.exec()

    # ------------------------------------------------------------------ menu
    def _choose(self, rows, key):
        n = 0
        for r in rows:
            if key is None or r["cells"].get(key, {}).get("state") in BUYABLE:
                self.db.update_shopping(r["id"], supplier=key)
                n += 1
        self.refresh()
        if key and n < len(rows):
            toast(self, f"{n} قلم از {suppliers.NAMES[key]} — {len(rows) - n} قلم آنجا موجود نیست")

    def menu(self, pos):
        rows = self.table.selected_rows()
        if not rows:
            return
        m = QMenu(self)
        keys = suppliers.enabled(self.db)
        if len(rows) == 1:
            r = rows[0]
            m.addAction(icon("edit", size=16), "ویرایش تعداد", lambda: self.edit(r))
            if r.get("part_id"):
                m.addAction(icon("box", size=16), "نمایش در انبار", lambda: self.app.show_part(r["part_id"]))
        if keys:
            sub = m.addMenu(icon("cart", size=16), "خرید از…")
            for k in keys:
                a = sub.addAction(suppliers.NAMES[k], lambda k=k: self._choose(rows, k))
                a.setCheckable(True)
                a.setChecked(all(r["chosen"] == k for r in rows))
                a.setEnabled(any(r["cells"].get(k, {}).get("state") in BUYABLE for r in rows))
            sub.addSeparator()
            sub.addAction("ارزان‌ترین (خودکار)", lambda: self._choose(rows, None))
            m.addAction(icon("cart", size=16), "افزودن به سبد خرید", self.add_all_to_carts)
            m.addAction(icon("refresh", size=16), "به‌روزرسانی قیمت‌ها", lambda: self.compare_prices())
        m.addAction(icon("external", size=16), "باز کردن لینک خرید", self.open_links)
        m.addAction(icon("copy", size=16), "کپی", self.copy)
        m.addSeparator()
        m.addAction(icon("check", size=16), "خریده شد / حذف\tDelete", self.remove)
        m.exec(pos)
