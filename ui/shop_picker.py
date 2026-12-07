"""انتخاب فروشگاه برای خرید کمبودِ یک ردیف BOM (فقط برای همان پروژه)."""
import webbrowser

from PySide6.QtCore import Qt

import suppliers
from db import Database
from .widgets import BaseDialog, Button, Col, DataTable, fmt_int, fmt_money, label


def shop_options(offers, keys, qty):
    """گزینه‌های خرید qty عدد: [{key, unit, total, stock, enough, url}] فقط تطابق دقیقِ قیمت‌دار، ارزان‌ترین اول."""
    out = []
    for k in keys:
        o = (offers or {}).get(k)
        if not o or not o["exact"]:
            continue
        unit = Database.offer_price(o, max(qty, o["moq"] or 1))
        if not unit:
            continue
        stock = o["stock"]
        enough = stock is None or stock < 0 or stock >= qty
        out.append({"key": k, "unit": unit, "total": unit * qty, "stock": stock, "moq": o["moq"],
                    "enough": enough and stock != 0, "url": o["url"] or ""})
    out.sort(key=lambda r: (r["stock"] == 0, r["unit"]))
    return out


class ShopPickerDialog(BaseDialog):
    """result: کلید فروشگاه انتخاب‌شده، یا "" برای برگشت به پیش‌فرض، یا None اگر انصراف."""

    def __init__(self, parent, part_number, qty, options, current, default_key, default_from_link, project_name):
        super().__init__(parent, f"خرید {part_number}",
                         f"کمبود {fmt_int(qty)} عدد — انتخاب فقط برای پروژه‌ی «{project_name}» ذخیره می‌شود", width=780)
        self.result_key = None
        cheapest = min((o for o in options if o["stock"] != 0), key=lambda o: o["unit"], default=None)
        rows = []
        for i, o in enumerate(options):
            tags = []
            if o["key"] == current:
                tags.append("انتخاب شما")
            if o["key"] == default_key:
                tags.append("پیش‌فرض (لینک خرید)" if default_from_link else "پیش‌فرض")
            if cheapest is not None and o is cheapest:
                tags.append("ارزان‌ترین")
            rows.append(dict(o, id=i, shop=suppliers.NAMES.get(o["key"], o["key"]), tags=" · ".join(tags),
                             stock_txt=("ناموجود" if o["stock"] == 0 else "نامشخص" if o["stock"] is None or o["stock"] < 0
                                        else fmt_int(o["stock"]))))

        def style(r, k):
            if k == "stock_txt" and r["stock"] == 0:
                return "danger"
            if k == "stock_txt" and not r["enough"]:
                return "warning"
            if k == "tags":
                return "accent"
            return None
        self.table = DataTable([Col("shop", "فروشگاه", 130),
                                Col("unit", "قیمت واحد (ریال)", 120, "center", "money"),
                                Col("total", "جمع (ریال)", 120, "center", "money"),
                                Col("stock_txt", "موجودی", 80, "center"),
                                Col("tags", "", 220, stretch=True)], style, multi=False,
                               empty_text="هیچ فروشگاهی این قطعه را با قیمت ندارد")
        self.table.set_rows(rows)
        self.table.sortByColumn(-1, Qt.AscendingOrder)
        self.table.setFixedHeight(min(48 + 38 * max(len(rows), 1), 330))   # بدون فضای خالی زیر ردیف‌ها
        self.table.activated_row.connect(lambda r: self._pick(r["key"]))
        sel = next((i for i, r in enumerate(rows) if r["key"] == (current or default_key)), 0)
        self.table.select_row(sel)
        self.body.addWidget(self.table)
        self.body.addWidget(label("قیمت واحد با قیمت پلکانی و حداقل سفارش همان فروشگاه برای همین تعداد حساب شده است. "
                                  "دوبار کلیک = انتخاب.", "Faint", wrap=True))
        reset = Button("برگشت به پیش‌فرض", "refresh", tip="مثل بقیه‌ی قطعه‌ها: فروشگاه لینک خرید، وگرنه ارزان‌ترین")
        reset.clicked.connect(lambda: self._pick(""))
        reset.setEnabled(bool(current))
        page = Button("صفحه‌ی محصول", "external", tip="باز کردن صفحه‌ی همین قطعه در فروشگاه انتخاب‌شده")
        page.clicked.connect(self._open)
        self.footer_left.addWidget(reset)
        self.footer_left.addWidget(page)
        self.add_buttons("انتخاب این فروشگاه", ok_icon="check")
        self.ok_btn.setEnabled(bool(rows))

    def _open(self):
        r = self.table.current_row()
        if r and r["url"]:
            webbrowser.open(r["url"])

    def on_ok(self):
        r = self.table.current_row()
        if r:
            self._pick(r["key"])

    def _pick(self, key):
        self.result_key = key
        self.accept()
