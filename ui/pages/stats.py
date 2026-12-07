"""صفحه‌ی آمار: نمای کلی، خرید به تفکیک فروشگاه، پیش‌بینی تمام شدن، موجودی راکد، تغییر قیمت و ارزش روز انبار."""
import math

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QGridLayout, QHBoxLayout, QScrollArea, QVBoxLayout, QWidget

import suppliers
from ..charts import HBarList, MonthlyBarChart
from ..theme import Theme
from ..widgets import (Button, Card, Col, DataTable, PageHeader, Segment, StatCard, first_part, fmt_compact, fmt_int,
                       label, toast)

STORE_COLORS = {"lion": "chart", "skytech": "success", "javan": "warning"}
COVER_MONTHS = 2   # پیشنهاد خرید: موجودی برای ۲ ماه مصرف


def days_pill(r):
    d = r["days_left"]
    if r["quantity"] <= 0:
        return ("تمام شده", "danger")
    if d < 14:
        return (f"~{fmt_int(d)} روز", "danger")
    if d < 45:
        return (f"~{fmt_int(d)} روز", "warning")
    if d > 730:
        return ("بیش از ۲ سال", "muted")
    return (f"~{fmt_int(d / 30)} ماه" if d >= 60 else f"~{fmt_int(d)} روز", "muted")


class StatsPage(QWidget):
    def __init__(self, app):
        super().__init__()
        self.app, self.db = app, app.db
        self.age = 0
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        outer.addWidget(scroll)
        body = QWidget()
        body.setObjectName("ScrollBody")
        scroll.setWidget(body)
        root = QVBoxLayout(body)
        root.setContentsMargins(0, 0, 8, 0)
        root.setSpacing(16)
        root.addWidget(PageHeader("آمار", "نمای کلی انبار و خریدها"))

        grid = QGridLayout()
        grid.setSpacing(12)
        self.k_parts = StatCard("اقلام انبار", "box")
        self.k_value = StatCard("ارزش انبار (قیمت خرید)", "tag", "success")
        self.k_market = StatCard("ارزش روز انبار", "sparkle", "accent")
        self.k_low = StatCard("کم‌موجود / ناموجود", "alert", "danger")
        self.k_spent = StatCard("خرید از فروشگاه‌ها", "cart", "warning")
        for i, w in enumerate((self.k_parts, self.k_value, self.k_market, self.k_low, self.k_spent)):
            grid.addWidget(w, 0, i)
        root.addLayout(grid)
        mrow = QHBoxLayout()
        self.market_note = label("", "Faint")
        mrow.addWidget(self.market_note)
        self.market_btn = Button("به‌روزرسانی قیمت روز", "refresh",
                                 tip="قیمت امروز همه‌ی قطعه‌های موجود در فروشگاه‌های روشن (چند دقیقه، در پس‌زمینه)")
        self.market_btn.clicked.connect(self.update_market)
        mrow.addWidget(self.market_btn)
        mrow.addStretch(1)
        root.addLayout(mrow)

        # خرید ماهانه (به تفکیک فروشگاه)
        c = Card(padding=18)
        h = QHBoxLayout()
        tl = QVBoxLayout()
        tl.setSpacing(2)
        self.month_title = label("خرید ماهانه", "H2")
        tl.addWidget(self.month_title)
        self.month_sub = label("", "Muted")
        self.month_sub.setTextFormat(Qt.RichText)
        tl.addWidget(self.month_sub)
        h.addLayout(tl, 1)
        self.range = Segment([("6", "۶ ماه"), ("12", "۱۲ ماه"), ("24", "۲۴ ماه")], "12")
        self.range.changed.connect(lambda _: self.refresh())
        h.addWidget(self.range, 0, Qt.AlignTop)
        c.lay.addLayout(h)
        c.lay.addSpacing(10)
        self.month_chart = MonthlyBarChart(unit="تومان")
        c.lay.addWidget(self.month_chart)
        root.addWidget(c)

        # پیش‌بینی تمام شدن موجودی
        c = Card(padding=18)
        h = QHBoxLayout()
        tl = QVBoxLayout()
        tl.setSpacing(2)
        tl.addWidget(label("پیش‌بینی تمام شدن موجودی", "H2"))
        self.fc_sub = label("", "Muted")
        tl.addWidget(self.fc_sub)
        h.addLayout(tl, 1)
        self.fc_btn = Button("افزودن به لیست خرید", "cart", "Primary",
                             tip=f"انتخاب‌شده‌ها (یا همه‌ی آن‌هایی که کمتر از ۳۰ روز مانده) با تعداد کافی برای {COVER_MONTHS} ماه مصرف")
        self.fc_btn.clicked.connect(self.forecast_to_shopping)
        h.addWidget(self.fc_btn, 0, Qt.AlignTop)
        c.lay.addLayout(h)
        c.lay.addSpacing(6)
        cols = [Col("part_number", "پارت نامبر", 190),
                Col("desc", "توضیحات", 220, stretch=True),
                Col("quantity", "موجودی", 75, "center", "int"),
                Col("per_month", "مصرف ماهانه", 95, "center", "num",
                    fmt=lambda r: fmt_int(r["per_month"]) if r["per_month"] >= 1 else f"{r['per_month']:.1f}"),
                Col("days_left", "تمام می‌شود", 120, "center", "num", pill=days_pill),
                Col("suggest", f"خرید برای {COVER_MONTHS} ماه", 110, "center", "int", hide=1)]
        self.fc = DataTable(cols, empty_text="هنوز خروجی از انبار ثبت نشده — بعد از چند خروج، این‌جا پیش‌بینی می‌شود")
        self.fc.setFixedHeight(38 * 10 + 40)
        self.fc.sortByColumn(4, Qt.AscendingOrder)   # زودتر تمام‌شونده بالا
        self.fc.activated_row.connect(lambda r: self.app.show_part(r["id"]))
        c.lay.addWidget(self.fc)
        root.addWidget(c)

        # موجودی راکد + تغییر قیمت
        row = QHBoxLayout()
        row.setSpacing(12)
        c1 = Card(padding=18)
        h = QHBoxLayout()
        tl = QVBoxLayout()
        tl.setSpacing(2)
        tl.addWidget(label("موجودی راکد (پول خوابیده)", "H2"))
        self.dead_sub = label("", "Muted", wrap=True)
        tl.addWidget(self.dead_sub)
        h.addLayout(tl, 1)
        self.dead_range = Segment([("3", "۳ ماه"), ("6", "۶ ماه"), ("12", "۱۲ ماه")], "6")
        self.dead_range.changed.connect(lambda _: self.refresh_dead())
        h.addWidget(self.dead_range, 0, Qt.AlignTop)
        c1.lay.addLayout(h)
        c1.lay.addSpacing(8)
        self.dead_chart = HBarList(unit="تومان")
        c1.lay.addWidget(self.dead_chart)
        c1.lay.addStretch(1)
        row.addWidget(c1, 1)
        c2 = Card(padding=18)
        c2.lay.addWidget(label("بیشترین افزایش قیمت خرید", "H2"))
        self.rise_sub = label("", "Muted", wrap=True)
        c2.lay.addWidget(self.rise_sub)
        c2.lay.addSpacing(8)
        self.rise_chart = HBarList(value_fmt=lambda v: f"+{v:.0f}٪", unit="٪")
        c2.lay.addWidget(self.rise_chart)
        c2.lay.addStretch(1)
        row.addWidget(c2, 1)
        root.addLayout(row)

        row = QHBoxLayout()
        row.setSpacing(12)
        c1 = Card(padding=18)
        c1.lay.addWidget(label("ارزش موجودی به تفکیک دسته", "H2"))
        c1.lay.addWidget(label("تومان — دسته‌های اصلی", "Muted"))
        c1.lay.addSpacing(8)
        self.cat_chart = HBarList(unit="تومان")
        c1.lay.addWidget(self.cat_chart)
        c1.lay.addStretch(1)
        row.addWidget(c1, 1)
        c2 = Card(padding=18)
        c2.lay.addWidget(label("پرمصرف‌ترین قطعه‌ها", "H2"))
        c2.lay.addWidget(label("خروج از انبار در ۱۲ ماه گذشته (عدد)", "Muted"))
        c2.lay.addSpacing(8)
        self.used_chart = HBarList(value_fmt=lambda v: f"{fmt_int(v)} عدد", unit="عدد")
        c2.lay.addWidget(self.used_chart)
        c2.lay.addStretch(1)
        row.addWidget(c2, 1)
        root.addLayout(row)

        c3 = Card(padding=18)
        c3.lay.addWidget(label("باارزش‌ترین موجودی‌ها", "H2"))
        c3.lay.addWidget(label("موجودی × قیمت واحد", "Muted"))
        c3.lay.addSpacing(8)
        self.value_chart = HBarList(unit="تومان")
        c3.lay.addWidget(self.value_chart)
        root.addWidget(c3)
        root.addStretch(1)

    # ------------------------------------------------------------------ refresh
    def refresh(self):
        keys = suppliers.enabled(self.db)
        shops = bool(keys)
        s = self.db.stats()
        inn, out = self.db.movement_since(30)
        self.age = self.db.data_age_days()
        self.k_parts.set(fmt_int(s["n"]), f"{fmt_int(s['qty'])} عدد قطعه")
        self.k_value.set(fmt_compact(s["value"] / 10), "تومان")
        self.k_low.set(f"{fmt_int(s['low'])} / {fmt_int(s['empty'])}", "زیر حداقل / موجودی صفر")
        self.refresh_market(keys)

        months = int(self.range.value)
        tail = f"در ۳۰ روز اخیر {fmt_int(inn)} عدد ورود و {fmt_int(out)} عدد خروج"
        if shops:
            totals = self.db.store_totals()
            n_orders = sum(n for n, _ in totals.values())
            spent = sum(t for _, t in totals.values())
            self.k_spent.title_lbl.setText("خرید از " + ("لیون" if keys == ["lion"] else "فروشگاه‌ها"))
            self.k_spent.set(fmt_compact(spent / 10), f"تومان در {fmt_int(n_orders)} سفارش")
            raw = self.db.monthly_purchases_by_store(months)
            used = [k for k in suppliers.ORDER if any(v.get(k) for _, v in raw)]
            data = [(m, {k: v / 10 for k, v in d.items()}) for m, d in raw]   # ریال -> تومان
            series = [(k, suppliers.NAMES[k], STORE_COLORS[k]) for k in used]
            self.month_chart.set_data(data, series if len(used) > 1 else None)
            self.month_title.setText("خرید ماهانه" + (" به تفکیک فروشگاه" if len(used) > 1 else
                                                      f" از {suppliers.SHORT[used[0]]}" if used else ""))
            per = {k: sum(d.get(k, 0) for _, d in data) for k in used}
            legend = "   ".join(f"<span style='color:{Theme.c[STORE_COLORS[k]]}'>●</span> {suppliers.SHORT[k]}: "
                               f"{fmt_int(per[k])} تومان ({totals.get(k, (0, 0))[0]} سفارش)" for k in used)
            total = sum(per.values())
            self.month_sub.setText((legend + "<br>" if len(used) > 1 else "") +
                                   f"جمع {months} ماه اخیر: {fmt_int(total)} تومان   ·   {tail}")
        else:
            data = [(k, v / 10) for k, v in self.db.monthly_inflow(months)]
            self.k_spent.title_lbl.setText("ورودی ۳۰ روز اخیر")
            self.k_spent.set(fmt_int(inn), "عدد قطعه وارد انبار شده")
            self.month_title.setText("ارزش ورودی ماهانه به انبار")
            self.month_chart.set_data(data)
            self.month_sub.setText(f"جمع {months} ماه اخیر: {fmt_int(sum(v for _, v in data))} تومان   ·   {tail}")

        self.refresh_forecast()
        self.refresh_dead()
        self.refresh_rises()

        cats = self.db.value_by_top_category()
        top = cats[:8]
        if len(cats) > 8:
            top.append(("سایر", sum(v for _, v, _ in cats[8:]), sum(n for _, _, n in cats[8:])))
        self.cat_chart.set_data([(name, v / 10, f"{n} قلم") for name, v, n in top if v > 0])
        self.used_chart.set_data([(r["part_number"], r["used"], first_part(r["description"]))
                                  for r in self.db.top_consumed()])
        self.value_chart.set_data([(r["part_number"], r["value"] / 10,
                                    f"{fmt_int(r['quantity'])} عدد × {fmt_int((r['unit_price'] or 0) / 10)} تومان")
                                   for r in self.db.top_value() if r["value"] > 0])

    def refresh_market(self, keys):
        for w in (self.k_market, self.market_btn, self.market_note):
            w.setVisible(bool(keys))
        if not keys:
            return
        buy, day, priced, n = self.db.market_value(keys)
        diff = (day - buy) / buy * 100 if buy else 0
        trend = (f"{abs(diff):.0f}٪ بیشتر از قیمت خرید" if diff >= 0.5 else
                 f"{abs(diff):.0f}٪ کمتر از قیمت خرید" if diff <= -0.5 else "هم‌اندازه‌ی قیمت خرید")
        self.k_market.set(fmt_compact(day / 10), f"تومان  ·  {trend}" if priced else "تومان")
        self.market_note.setText(
            f"ارزش روز: ارزان‌ترین قیمت امروز فروشگاه‌ها برای {fmt_int(priced)} از {fmt_int(n)} قطعه‌ی موجود؛ "
            "بقیه با قیمت خرید حساب شده‌اند.")

    def update_market(self):
        ids = [r["id"] for r in self.db.q("SELECT id FROM parts WHERE quantity > 0")]
        if self.app.compare_prices(ids, quiet=True):
            toast(self, f"قیمت روز {fmt_int(len(ids))} قطعه در پس‌زمینه گرفته می‌شود؛ بعد از پایان، این صفحه به‌روز می‌شود")
        else:
            toast(self, "یک قیمت‌گیری دیگر در جریان است؛ بعد از پایان دوباره بزنید")

    def refresh_forecast(self):
        rows = []
        for d in self.db.consumption_forecast():
            d["desc"] = first_part(d["description"])
            d["suggest"] = max(0, math.ceil(d["per_month"] * COVER_MONTHS - max(d["quantity"], 0)))
            rows.append(d)
        self.fc.set_rows(rows[:40])
        soon = sum(1 for r in rows if r["days_left"] < 30)
        basis = min(self.age, 180)
        self.fc_sub.setText(f"بر اساس خروج‌های {fmt_int(basis)} روز اخیر   ·   {soon} قطعه کمتر از ۳۰ روز دیگر تمام می‌شود"
                            + ("   ·   با گذشت زمان دقیق‌تر می‌شود" if basis < 60 else ""))
        self.fc_btn.setEnabled(bool(rows))

    def forecast_to_shopping(self):
        rows = self.fc.selected_rows() or [r for r in self.fc.model_.rows if r["days_left"] < 30]
        rows = [r for r in rows if r["suggest"] > 0]
        for r in rows:
            self.db.add_shopping(r["part_number"], r["suggest"], "پیش‌بینی مصرف")
        self.app.data_changed()
        toast(self, f"{len(rows)} قطعه به لیست خرید اضافه شد" if rows else "قطعه‌ای برای خرید نیست")

    def refresh_dead(self):
        months = int(self.dead_range.value)
        if self.age < months * 30:
            self.dead_chart.set_data([])
            self.dead_sub.setText(f"اطلاعات انبار از {fmt_int(self.age)} روز پیش ثبت شده؛ این بخش بعد از {months} ماه "
                                  "معنا پیدا می‌کند (قطعه‌هایی که در این مدت هیچ خروجی نداشته‌اند).")
            return
        rows = self.db.dead_stock(months)
        total = sum(r["value"] or 0 for r in rows)
        self.dead_sub.setText(f"{fmt_int(len(rows))} قطعه با موجودی که {months} ماه هیچ خروجی نداشته‌اند   ·   "
                              f"{fmt_int(total / 10)} تومان")
        self.dead_chart.set_data([(r["part_number"], (r["value"] or 0) / 10,
                                   f"{fmt_int(r['quantity'])} عدد   ·   آخرین خروج: "
                                   + ((r["last_out"] or "")[:10] or "هرگز")) for r in rows[:10] if r["value"]])

    def refresh_rises(self):
        rows, avg = self.db.price_rises(12)
        if not rows:
            self.rise_chart.set_data([])
            self.rise_sub.setText("هنوز تاریخچه‌ی قیمت کافی نیست؛ بعد از چند خرید یا به‌روزرسانی قیمت در هفته‌های مختلف، "
                                  "تغییر قیمت هر قطعه این‌جا نمایش داده می‌شود.")
            return
        self.rise_sub.setText(f"۱۲ ماه اخیر   ·   میانگین تغییر قیمت (وزن‌دار با ارزش): {avg:+.1f}٪   ·   "
                              f"{fmt_int(len(rows))} قطعه با دو قیمت یا بیشتر")
        self.rise_chart.set_data([(pn, ch, f"{fmt_int(a / 10)} → {fmt_int(b / 10)} تومان   ·   {first_part(desc)}")
                                  for pn, desc, a, b, ch in rows[:10] if ch > 0])
