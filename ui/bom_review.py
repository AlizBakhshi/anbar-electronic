"""بازبینی ایمپورت BOM: هر ردیف فایل به کدام قطعه‌ی انبار وصل شود."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QHBoxLayout, QHeaderView, QTableWidget,
                               QTableWidgetItem, QWidget)

from .dialogs import PartSearchInput
from .widgets import BaseDialog, fmt_int, label


class _Combo(QComboBox):
    """غلتک موس فقط وقتی فیلد فوکوس دارد مقدار را عوض می‌کند (اسکرول جدول امن بماند)."""

    def wheelEvent(self, e):
        if self.hasFocus():
            super().wheelEvent(e)
        else:
            e.ignore()


def _cell(widget, margin=6):
    box = QWidget()
    lay = QHBoxLayout(box)
    lay.setContentsMargins(margin, 2, margin, 2)
    lay.addWidget(widget)
    return box


class BomReviewDialog(BaseDialog):
    """rows: [(fields, match)] از bom_match ؛ نتیجه: self.chosen = [(fields, part_number)]"""

    def __init__(self, parent, db, matcher, rows, project_name):
        super().__init__(parent, f"ایمپورت BOM به «{project_name}»",
                         "قطعه‌ی انبارِ هر ردیف را بررسی کنید؛ با تایپ می‌توانید در انبار جستجو کنید.", 1180)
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
        t.setHorizontalHeaderLabels(["Designator", "در فایل BOM", "تعداد", "قطعه‌ی انبار", "وضعیت"])
        t.verticalHeader().setVisible(False)
        t.setSelectionMode(QAbstractItemView.NoSelection)
        t.setEditTriggers(QAbstractItemView.NoEditTriggers)
        t.setShowGrid(False)
        t.setWordWrap(False)
        t.setTextElideMode(Qt.ElideRight)
        t.verticalHeader().setDefaultSectionSize(42)
        h = t.horizontalHeader()
        for c, w in ((0, 150), (1, 320), (2, 56), (4, 220)):
            h.setSectionResizeMode(c, QHeaderView.Interactive)
            t.setColumnWidth(c, w)
        h.setSectionResizeMode(3, QHeaderView.Stretch)
        t.setMinimumHeight(520)

        self.combos, self.status = [], []
        for i, (f, m) in enumerate(rows):
            des = QTableWidgetItem("‎" + f.get("designators", ""))  # LRM: ترتیب C1, C2 در متن راست‌به‌چپ به‌هم نریزد
            des.setToolTip(f.get("designators", ""))
            des.setTextAlignment(Qt.AlignLeft | Qt.AlignVCenter)
            t.setItem(i, 0, des)
            src = " · ".join(x for x in (f.get("comment"), f.get("value"), f.get("footprint")) if x)
            it = QTableWidgetItem(src)
            it.setToolTip("\n".join(x for x in (src, f.get("desc"), f.get("libref")) if x))
            it.setTextAlignment(Qt.AlignLeft | Qt.AlignVCenter)
            t.setItem(i, 1, it)
            q = QTableWidgetItem(fmt_int(f.get("qty", 1)))
            q.setTextAlignment(Qt.AlignCenter)
            t.setItem(i, 2, q)

            cb = _Combo()
            cb.setEditable(True)
            cb.setLayoutDirection(Qt.LeftToRight)
            cb.setLineEdit(PartSearchInput(db, placeholder="جستجو در انبار…", items=items))
            cb.setCompleter(None)
            cb.setInsertPolicy(QComboBox.NoInsert)
            for pn in m["cands"][:15]:
                p = matcher.in_stock_db(pn)
                cb.addItem(pn)
                if p:
                    cb.setItemData(cb.count() - 1, f"موجودی: {fmt_int(p['quantity'])}", Qt.ToolTipRole)
            if m["label"] and m["label"] not in m["cands"]:
                cb.addItem(m["label"])
            cb.setCurrentText(m["default"] or "")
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
        self.remember = QCheckBox("انتخاب‌ها برای ایمپورت‌های بعدی به خاطر سپرده شود")
        self.remember.setChecked(True)
        foot.addWidget(self.remember)
        foot.addStretch(1)
        foot.addWidget(label("ردیف‌هایی که به یک قطعه وصل شوند، در BOM یکی و تعدادشان جمع می‌شود.", "Faint"))
        self.body.addLayout(foot)
        self.add_buttons("ایمپورت", "انصراف", ok_icon="upload")
        self.update_summary()
        self.chosen = []

    def state(self, i):
        """'ok' | 'check' | 'new' | 'warn'"""
        f, m = self.rows[i]
        pn = self.combos[i].currentText().strip()
        p = self.matcher.in_stock_db(pn)
        if m["warn"] and not p:
            return "warn", m["warn"]
        if p:
            qty = "؟" if p["needs_count"] else fmt_int(p["quantity"])
            if m["strong"] or pn != (m["default"] or ""):
                note = m["note"] if pn == m["default"] and m["note"] else ""
                return ("check" if note == "پارت نامبر مشابه" else "ok"), f"موجودی {qty}" + (f" · {note}" if note else "")
            return "check", f"موجودی {qty} · پیشنهادی"
        if not pn:
            return "warn", "خالی — ایمپورت نمی‌شود"
        return "new", ("در انبار نیست" + (f" · {m['note']}" if m["note"] else ""))

    def refresh(self, i, summary=True):
        kind, text = self.state(i)
        st = self.status[i]
        st.setText(text)
        st.setToolTip(text)
        st.setObjectName({"ok": "PillSuccess", "check": "PillWarning", "new": "Pill", "warn": "PillDanger"}[kind])
        st.style().unpolish(st)
        st.style().polish(st)
        if summary:
            self.update_summary()
            self.apply_filter()

    def update_summary(self):
        counts = {"ok": 0, "check": 0, "new": 0, "warn": 0}
        for i in range(len(self.rows)):
            counts[self.state(i)[0]] += 1
        self.summary.setText(f"{len(self.rows)} ردیف   •   {counts['ok']} پیدا شد   •   {counts['check']} بررسی کنید   •   "
                             f"{counts['new']} در انبار نیست   •   {counts['warn']} مشکل‌دار")

    def apply_filter(self):
        only = self.only_review.isChecked()
        for i in range(len(self.rows)):
            self.table.setRowHidden(i, only and self.state(i)[0] == "ok")

    def on_ok(self):
        self.chosen = []
        for (f, m), cb in zip(self.rows, self.combos):
            pn = cb.currentText().strip()
            if not pn:
                continue
            self.chosen.append((f, pn))
            if self.remember.isChecked() and self.matcher.in_stock_db(pn) and (not m["strong"] or pn != m["cands"][0]
                                                                              or m["alias"]):
                self.matcher.remember(f, self.matcher.in_stock_db(pn)["part_number"])
        self.db.conn.commit()
        self.accept()
