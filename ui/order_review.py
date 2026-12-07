"""بازبینی ورود سفارش به انبار: هر قلم سفارش به کدام قطعه‌ی انبار اضافه شود (یا قطعه‌ی جدید)."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QHBoxLayout, QHeaderView, QTableWidget,
                               QTableWidgetItem)

import suppliers
from order_match import SURE
from .bom_review import _Combo, _cell
from .dialogs import PartSearchInput
from .widgets import BaseDialog, fmt_int, label


class OrderMatchDialog(BaseDialog):
    """rows: [(supplier, order_code, item, match)] ؛ نتیجه: self.mapping = {item_id: part_number}"""

    def __init__(self, parent, db, matcher, rows):
        super().__init__(parent, "ورود سفارش به انبار",
                         "هر فروشگاه اسم قطعه را جور خودش می‌نویسد؛ بررسی کنید هر قلم به کدام قطعه‌ی انبار اضافه شود "
                         "تا قطعه‌ی تکراری ساخته نشود. با تایپ در انبار جستجو کنید.", 1180)
        self.db, self.matcher, self.rows = db, matcher, rows
        items = PartSearchInput.build_items(db)

        top = QHBoxLayout()
        self.summary = label("", "Faint")
        top.addWidget(self.summary)
        top.addStretch(1)
        self.only_review = QCheckBox("فقط مواردی که بررسی لازم دارند")
        self.only_review.toggled.connect(self.apply_filter)
        top.addWidget(self.only_review)
        self.body.addLayout(top)

        t = self.table = QTableWidget(len(rows), 5)
        t.setHorizontalHeaderLabels(["سفارش", "قلم سفارش", "تعداد", "قطعه‌ی انبار", "وضعیت"])
        t.verticalHeader().setVisible(False)
        t.setSelectionMode(QAbstractItemView.NoSelection)
        t.setEditTriggers(QAbstractItemView.NoEditTriggers)
        t.setShowGrid(False)
        t.setWordWrap(False)
        t.setTextElideMode(Qt.ElideRight)
        t.verticalHeader().setDefaultSectionSize(42)
        h = t.horizontalHeader()
        for c, w in ((0, 120), (1, 330), (2, 56), (4, 250)):
            h.setSectionResizeMode(c, QHeaderView.Interactive)
            t.setColumnWidth(c, w)
        h.setSectionResizeMode(3, QHeaderView.Stretch)
        t.setMinimumHeight(min(560, 44 * len(rows) + 44))

        self.combos, self.status = [], []
        for i, (sup, code, it, m) in enumerate(rows):
            o = QTableWidgetItem(f"{suppliers.SHORT.get(sup, sup)} {code}")
            o.setTextAlignment(Qt.AlignCenter)
            t.setItem(i, 0, o)
            src = it["part_number"] + (f"  ·  {it['description'].split(' | ')[0]}" if it["description"] else "")
            cell = QTableWidgetItem(src)
            cell.setToolTip("\n".join(x for x in (it["part_number"], (it["description"] or "").replace(" | ", "\n"),
                                                  it["link"]) if x))
            cell.setTextAlignment(Qt.AlignLeft | Qt.AlignVCenter)
            t.setItem(i, 1, cell)
            q = QTableWidgetItem(fmt_int(it["quantity"]))
            q.setTextAlignment(Qt.AlignCenter)
            t.setItem(i, 2, q)

            cb = _Combo()
            cb.setEditable(True)
            cb.setLayoutDirection(Qt.LeftToRight)
            cb.setLineEdit(PartSearchInput(db, placeholder="جستجو در انبار…", items=items))
            cb.setCompleter(None)
            cb.setInsertPolicy(QComboBox.NoInsert)
            for pn in m["cands"][:12]:
                p = matcher.part(pn)
                cb.addItem(pn)
                if p:
                    cb.setItemData(cb.count() - 1, f"موجودی: {fmt_int(p['quantity'])}", Qt.ToolTipRole)
            if it["part_number"] not in m["cands"]:
                cb.addItem(it["part_number"])
                cb.setItemData(cb.count() - 1, "قطعه‌ی جدید با اسم فروشگاه ساخته شود", Qt.ToolTipRole)
            cb.setCurrentText(m["default"] or it["part_number"])
            cb.lineEdit().setCursorPosition(0)
            t.setCellWidget(i, 3, _cell(cb))
            st = label("")
            t.setCellWidget(i, 4, _cell(st))
            self.combos.append(cb)
            self.status.append(st)
            cb.currentTextChanged.connect(lambda _=None, i=i: self.refresh(i))
            self.refresh(i, summary=False)
        self.body.addWidget(t)

        foot = QHBoxLayout()
        self.remember = QCheckBox("انتخاب‌ها به خاطر سپرده شود (دفعه‌ی بعد همین قلم خودکار به همین قطعه می‌رود)")
        self.remember.setChecked(True)
        foot.addWidget(self.remember)
        foot.addStretch(1)
        self.body.addLayout(foot)
        self.add_buttons("ورود به انبار", "انصراف", ok_icon="download")
        self.update_summary()
        self.only_review.setChecked(any(self.state(i)[0] != "ok" for i in range(len(rows))))
        self.mapping = {}

    def state(self, i):
        """'ok' | 'check' | 'new' | 'warn'"""
        sup, code, it, m = self.rows[i]
        pn = self.combos[i].currentText().strip()
        p = self.matcher.part(pn)
        if not pn:
            return "warn", "خالی — این قلم وارد نمی‌شود"
        if p:
            qty = "؟" if p["needs_count"] else fmt_int(p["quantity"])
            if pn == m["default"] and m["status"] in SURE:
                return "ok", f"موجودی {qty}" + (f" · {m['note']}" if m["note"] else "")
            if pn == m["default"] and m["status"] == "param":
                return "check", f"موجودی {qty} · {m['note']}"
            return "ok", f"موجودی {qty} · انتخاب شما"
        if m["status"] == "fuzzy" and pn == it["part_number"]:
            return "check", "جدید · مشابه در انبار هست"
        return "new", "قطعه‌ی جدید ساخته می‌شود"

    def refresh(self, i, summary=True):
        kind, text = self.state(i)
        st = self.status[i]
        st.setText(text)
        label_ = self.rows[i][3]["label"]
        st.setToolTip(text + (f"\nتشخیص: {label_}" if label_ else ""))
        st.setObjectName({"ok": "PillSuccess", "check": "PillWarning", "new": "PillAccent", "warn": "PillDanger"}[kind])
        st.style().unpolish(st)
        st.style().polish(st)
        if summary:
            self.update_summary()
            self.apply_filter()

    def update_summary(self):
        counts = {"ok": 0, "check": 0, "new": 0, "warn": 0}
        for i in range(len(self.rows)):
            counts[self.state(i)[0]] += 1
        self.summary.setText(f"{len(self.rows)} قلم   •   {counts['ok']} به قطعه‌ی موجود   •   {counts['check']} بررسی کنید   •   "
                             f"{counts['new']} قطعه‌ی جدید" + (f"   •   {counts['warn']} خالی" if counts["warn"] else ""))

    def apply_filter(self):
        only = self.only_review.isChecked()
        for i in range(len(self.rows)):
            self.table.setRowHidden(i, only and self.state(i)[0] == "ok")

    def on_ok(self):
        self.mapping = {}
        for (sup, code, it, m), cb in zip(self.rows, self.combos):
            pn = cb.currentText().strip()
            if not pn:
                self.mapping[it["id"]] = None
                continue
            p = self.matcher.part(pn)
            pn = p["part_number"] if p else pn
            self.mapping[it["id"]] = pn
            if self.remember.isChecked() and p and pn.lower() != it["part_number"].lower() and m["status"] != "same":
                self.matcher.remember(sup, it["part_number"], pn)
        self.accept()
