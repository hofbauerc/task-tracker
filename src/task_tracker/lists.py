"""Middle-pane views: task list, daily notes, pages, search results."""

from __future__ import annotations

import html
from collections import defaultdict
from datetime import date, datetime

from PySide6.QtCore import QDate, Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QPalette, QTextCharFormat
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCalendarWidget,
    QCheckBox,
    QComboBox,
    QDateEdit,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from . import tasks as T
from .icons import status_icon
from .search import HL_END, HL_START, full_text_search
from .vault import Item, Kind, Vault

ITEM_ROLE = Qt.ItemDataRole.UserRole + 1
RED = QColor("#cf222e")
ACCENT = QColor("#2f81f7")

ALL_PROJECTS = "All projects"
NO_PROJECT = "(No project)"


def muted_color(widget: QWidget) -> QColor:
    return widget.palette().color(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text)


def format_due(d: date, today: date) -> str:
    if d.year == today.year:
        return d.strftime("%a %m-%d")
    return d.isoformat()


def _header_button(text: str) -> QPushButton:
    b = QPushButton(text)
    b.setFlat(False)
    return b


class _ListBase(QWidget):
    itemActivated = Signal(object)
    newRequested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.vault: Vault | None = None
        self._current: Item | None = None

    def set_vault(self, vault: Vault) -> None:
        self.vault = vault

    def set_current(self, item: Item | None) -> None:
        self._current = item
        self._select(item)

    def _select(self, item: Item | None) -> None:  # pragma: no cover - overridden
        pass


# ============================================================================ tasks


class TaskList(_ListBase):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.today_fn = date.today
        self._expanded = {T.WAITING: False, T.DONE: False}

        self.new_btn = _header_button("+ New task")
        self.new_btn.setToolTip("New task (Ctrl+T)")
        self.new_btn.clicked.connect(self.newRequested)
        self.project = QComboBox()
        self.project.setMinimumContentsLength(10)
        self.project.currentIndexChanged.connect(self.refresh)
        self.filter = QLineEdit()
        self.filter.setPlaceholderText("Filter by title…")
        self.filter.setClearButtonEnabled(True)
        self.filter.textChanged.connect(self.refresh)
        self.show_all_done = QCheckBox("Show all done")
        self.show_all_done.setToolTip(
            f"Otherwise only tasks done in the last {T.DONE_WINDOW_DAYS} days"
        )
        self.show_all_done.toggled.connect(self.refresh)

        self.tree = QTreeWidget()
        self.tree.setColumnCount(3)
        self.tree.setHeaderHidden(True)
        self.tree.setIndentation(12)
        self.tree.setUniformRowHeights(True)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        hdr = self.tree.header()
        hdr.setStretchLastSection(False)
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.tree.itemSelectionChanged.connect(self._on_selection)
        self.tree.itemExpanded.connect(lambda it: self._remember(it, True))
        self.tree.itemCollapsed.connect(lambda it: self._remember(it, False))

        top = QHBoxLayout()
        top.addWidget(self.project, 1)
        top.addWidget(self.new_btn)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        lay.addLayout(top)
        lay.addWidget(self.filter)
        lay.addWidget(self.tree, 1)
        lay.addWidget(self.show_all_done)

    def _remember(self, it: QTreeWidgetItem, expanded: bool) -> None:
        name = it.data(0, ITEM_ROLE + 1)
        if name:
            self._expanded[name] = expanded

    def _refresh_projects(self) -> None:
        current = self.project.currentText() or ALL_PROJECTS
        names = [ALL_PROJECTS, *self.vault.projects(), NO_PROJECT]
        if [self.project.itemText(i) for i in range(self.project.count())] != names:
            self.project.blockSignals(True)
            self.project.clear()
            self.project.addItems(names)
            idx = self.project.findText(current)
            self.project.setCurrentIndex(max(idx, 0))
            self.project.blockSignals(False)

    def refresh(self) -> None:
        if self.vault is None:
            return
        self._refresh_projects()
        today = self.today_fn()
        tasks = self.vault.of_kind(Kind.TASK)
        proj = self.project.currentText()
        if proj == NO_PROJECT:
            tasks = [t for t in tasks if not t.project]
        elif proj and proj != ALL_PROJECTS:
            tasks = [t for t in tasks if t.project == proj]
        needle = self.filter.text().strip().lower()
        if needle:
            tasks = [t for t in tasks if needle in t.title.lower()]

        muted = muted_color(self)
        scroll = self.tree.verticalScrollBar().value()
        self.tree.blockSignals(True)
        self.tree.clear()
        for name, group in T.group_tasks(tasks, today, self.show_all_done.isChecked()):
            head = QTreeWidgetItem([f"{name.upper()}  ({len(group)})"])
            head.setData(0, ITEM_ROLE + 1, name)
            head.setFlags(Qt.ItemFlag.ItemIsEnabled)
            f = head.font(0)
            f.setBold(True)
            f.setPointSizeF(f.pointSizeF() * 0.85)
            head.setFont(0, f)
            if name == T.OVERDUE:
                head.setForeground(0, QBrush(RED))
            elif name == T.TODAY:
                head.setForeground(0, QBrush(ACCENT))
            else:
                head.setForeground(0, QBrush(muted))
            self.tree.addTopLevelItem(head)
            head.setFirstColumnSpanned(True)
            for task in group:
                due = format_due(task.deadline, today) if task.deadline else ""
                row = QTreeWidgetItem([task.title, task.project, due])
                row.setData(0, ITEM_ROLE, task)
                row.setIcon(0, status_icon(task.status))
                row.setToolTip(0, f"{task.title}\nStatus: {task.status}")
                row.setForeground(1, QBrush(muted))
                if T.is_overdue(task, today):
                    row.setForeground(2, QBrush(RED))
                    if task.status == "waiting":
                        row.setForeground(0, QBrush(RED))
                if task.status == "done":
                    font = row.font(0)
                    font.setStrikeOut(True)
                    row.setFont(0, font)
                    for c in range(3):
                        row.setForeground(c, QBrush(muted))
                    if task.completed:
                        row.setText(2, f"✓ {format_due(task.completed, today)}")
                head.addChild(row)
            head.setExpanded(self._expanded.get(name, True))
        self.tree.blockSignals(False)
        self._select(self._current)
        self.tree.verticalScrollBar().setValue(scroll)

    def _select(self, item: Item | None) -> None:
        self.tree.blockSignals(True)
        self.tree.clearSelection()
        for i in range(self.tree.topLevelItemCount()):
            head = self.tree.topLevelItem(i)
            for j in range(head.childCount()):
                row = head.child(j)
                if item is not None and row.data(0, ITEM_ROLE) is item:
                    head.setExpanded(True)
                    row.setSelected(True)
                    self.tree.setCurrentItem(row)
                    self.tree.scrollToItem(row)
        self.tree.blockSignals(False)

    def _on_selection(self) -> None:
        sel = self.tree.selectedItems()
        if sel and (item := sel[0].data(0, ITEM_ROLE)) is not None:
            self.itemActivated.emit(item)

    def visible_titles(self) -> list[str]:
        """Titles in display order (for tests)."""
        out = []
        for i in range(self.tree.topLevelItemCount()):
            head = self.tree.topLevelItem(i)
            out += [head.child(j).text(0) for j in range(head.childCount())]
        return out


# ============================================================================ daily


class DailyList(_ListBase):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.new_btn = _header_button("+ New daily note")
        self.new_btn.setToolTip("New daily note (Ctrl+Shift+D)")
        self.new_btn.clicked.connect(self.newRequested)

        self.calendar = QCalendarWidget()
        self.calendar.setFirstDayOfWeek(Qt.DayOfWeek.Monday)
        self.calendar.setGridVisible(False)
        self.calendar.setVerticalHeaderFormat(QCalendarWidget.VerticalHeaderFormat.NoVerticalHeader)
        self.calendar.clicked.connect(self._on_date_clicked)
        self.calendar.setMaximumHeight(230)

        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setIndentation(12)
        self.tree.setUniformRowHeights(True)
        self.tree.itemSelectionChanged.connect(self._on_selection)

        self.hint = QLabel()
        self.hint.setStyleSheet("color: gray;")

        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        lay.addWidget(self.new_btn)
        lay.addWidget(self.calendar)
        lay.addWidget(self.hint)
        lay.addWidget(self.tree, 1)
        self.hint.hide()
        self._day_items: dict[date, QTreeWidgetItem] = {}

    def refresh(self) -> None:
        if self.vault is None:
            return
        by_day: dict[date, list[Item]] = defaultdict(list)
        for note in self.vault.of_kind(Kind.DAILY):
            by_day[note.created.date()].append(note)

        # calendar markers
        self.calendar.setDateTextFormat(QDate(), QTextCharFormat())
        fmt = QTextCharFormat()
        fmt.setFontWeight(QFont.Weight.Bold)
        fmt.setForeground(QBrush(ACCENT))
        fmt.setFontUnderline(True)
        for d in by_day:
            self.calendar.setDateTextFormat(QDate(d.year, d.month, d.day), fmt)

        muted = muted_color(self)
        scroll = self.tree.verticalScrollBar().value()
        self.tree.blockSignals(True)
        self.tree.clear()
        self._day_items.clear()
        for d in sorted(by_day, reverse=True):
            head = QTreeWidgetItem([d.strftime("%a %Y-%m-%d")])
            head.setFlags(Qt.ItemFlag.ItemIsEnabled)
            f = head.font(0)
            f.setBold(True)
            head.setFont(0, f)
            if d == date.today():
                head.setForeground(0, QBrush(ACCENT))
            self.tree.addTopLevelItem(head)
            self._day_items[d] = head
            for note in sorted(by_day[d], key=lambda n: n.created):
                row = QTreeWidgetItem([f"{note.created:%H:%M}   {note.title}"])
                row.setData(0, ITEM_ROLE, note)
                row.setToolTip(0, note.title)
                head.addChild(row)
            head.setExpanded(True)
            if not by_day[d]:
                head.setForeground(0, QBrush(muted))
        self.tree.blockSignals(False)
        self._select(self._current)
        self.tree.verticalScrollBar().setValue(scroll)

    def _select(self, item: Item | None) -> None:
        self.tree.blockSignals(True)
        self.tree.clearSelection()
        if item is not None and item.kind is Kind.DAILY:
            d = item.created.date()
            head = self._day_items.get(d)
            if head:
                for j in range(head.childCount()):
                    row = head.child(j)
                    if row.data(0, ITEM_ROLE) is item:
                        row.setSelected(True)
                        self.tree.setCurrentItem(row)
                        self.tree.scrollToItem(row)
            self.calendar.blockSignals(True)
            self.calendar.setSelectedDate(QDate(d.year, d.month, d.day))
            self.calendar.blockSignals(False)
        self.tree.blockSignals(False)

    def _on_date_clicked(self, qd: QDate) -> None:
        d = date(qd.year(), qd.month(), qd.day())
        head = self._day_items.get(d)
        if head is None or head.childCount() == 0:
            self.hint.setText(f"No notes on {d:%a %Y-%m-%d}")
            self.hint.show()
            QTimer.singleShot(2500, self.hint.hide)
            return
        self.hint.hide()
        self.tree.scrollToItem(head, QAbstractItemView.ScrollHint.PositionAtTop)
        head.child(0).setSelected(True)  # triggers itemActivated

    def _on_selection(self) -> None:
        sel = self.tree.selectedItems()
        if sel and (item := sel[0].data(0, ITEM_ROLE)) is not None:
            self.itemActivated.emit(item)


# ============================================================================ pages


class NotesList(_ListBase):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.new_btn = _header_button("+ New note")
        self.new_btn.setToolTip("New note (Ctrl+N)")
        self.new_btn.clicked.connect(self.newRequested)
        self.list = QListWidget()
        self.list.itemSelectionChanged.connect(self._on_selection)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        lay.addWidget(self.new_btn)
        lay.addWidget(self.list, 1)

    def refresh(self) -> None:
        if self.vault is None:
            return
        pages = sorted(self.vault.of_kind(Kind.PAGE), key=lambda p: (not p.pinned, -p.mtime))
        self.list.blockSignals(True)
        self.list.clear()
        for page in pages:
            row = QListWidgetItem(("📌 " if page.pinned else "") + page.title)
            row.setData(ITEM_ROLE, page)
            row.setToolTip(f"Last edited {datetime.fromtimestamp(page.mtime):%Y-%m-%d %H:%M}")
            self.list.addItem(row)
        self.list.blockSignals(False)
        self._select(self._current)

    def _select(self, item: Item | None) -> None:
        self.list.blockSignals(True)
        self.list.clearSelection()
        for i in range(self.list.count()):
            row = self.list.item(i)
            if item is not None and row.data(ITEM_ROLE) is item:
                row.setSelected(True)
                self.list.setCurrentItem(row)
                self.list.scrollToItem(row)
        self.list.blockSignals(False)

    def _on_selection(self) -> None:
        sel = self.list.selectedItems()
        if sel and (item := sel[0].data(ITEM_ROLE)) is not None:
            self.itemActivated.emit(item)


# ============================================================================ search


KIND_NAMES = {Kind.TASK: "Task", Kind.DAILY: "Daily", Kind.PAGE: "Note"}


class SearchView(QWidget):
    hitActivated = Signal(object, int, int)  # item, offset, length

    def __init__(self, parent=None):
        super().__init__(parent)
        self.vault: Vault | None = None
        self.query = QLineEdit()
        self.query.setPlaceholderText("Search all content…  (all words must match)")
        self.query.setClearButtonEnabled(True)
        self.kind_boxes = {}
        kinds = QHBoxLayout()
        for kind, label in ((Kind.TASK, "Tasks"), (Kind.DAILY, "Daily"), (Kind.PAGE, "Notes")):
            cb = QCheckBox(label)
            cb.setChecked(True)
            cb.toggled.connect(self._schedule)
            self.kind_boxes[kind] = cb
            kinds.addWidget(cb)
        kinds.addStretch(1)

        self.use_dates = QCheckBox("Date range")
        self.date_from = QDateEdit(QDate.currentDate().addMonths(-1))
        self.date_to = QDateEdit(QDate.currentDate())
        for de in (self.date_from, self.date_to):
            de.setCalendarPopup(True)
            de.setDisplayFormat("yyyy-MM-dd")
            de.setEnabled(False)
            de.dateChanged.connect(self._schedule)
        self.use_dates.toggled.connect(self.date_from.setEnabled)
        self.use_dates.toggled.connect(self.date_to.setEnabled)
        self.use_dates.toggled.connect(self._schedule)
        dates = QHBoxLayout()
        dates.addWidget(self.use_dates)
        dates.addWidget(self.date_from)
        dates.addWidget(QLabel("–"))
        dates.addWidget(self.date_to)
        dates.addStretch(1)

        self.status = QLabel()
        self.status.setStyleSheet("color: gray;")
        self.results = QListWidget()
        self.results.setWordWrap(True)
        self.results.itemActivated.connect(self._open)
        self.results.itemClicked.connect(self._open)

        self._timer = QTimer(self, singleShot=True, interval=200)
        self._timer.timeout.connect(self.run)
        self.query.textChanged.connect(self._schedule)
        self.query.returnPressed.connect(self.run)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        lay.addWidget(self.query)
        lay.addLayout(kinds)
        lay.addLayout(dates)
        lay.addWidget(self.status)
        lay.addWidget(self.results, 1)

    def set_vault(self, vault: Vault) -> None:
        self.vault = vault

    def _schedule(self, *_):
        self._timer.start()

    def focus_query(self) -> None:
        self.query.setFocus()
        self.query.selectAll()

    def run(self) -> None:
        self.results.clear()
        q = self.query.text().strip()
        if self.vault is None or not q:
            self.status.setText("")
            return
        kinds = {k for k, cb in self.kind_boxes.items() if cb.isChecked()}
        d_from = d_to = None
        if self.use_dates.isChecked():
            d_from = self.date_from.date().toPython()
            d_to = self.date_to.date().toPython()
        hits = full_text_search(self.vault.all_items(), q, kinds or None, d_from, d_to)
        self.status.setText(f"{len(hits)} result{'s' if len(hits) != 1 else ''}")
        first_word = q.split()[0]
        muted = muted_color(self).name()
        for hit in hits:
            snippet = html.escape(hit.snippet)
            snippet = snippet.replace(HL_START, "<b style='background:#fff3a3;color:#000'>")
            snippet = snippet.replace(HL_END, "</b>")
            when = hit.item.created.strftime("%Y-%m-%d")
            text = (
                f"<b>{html.escape(hit.item.title)}</b>"
                f" <span style='color:{muted}'>· {KIND_NAMES[hit.item.kind]} · {when}</span>"
                f"<br><span>{snippet}</span>"
            )
            row = QListWidgetItem()
            row.setData(ITEM_ROLE, (hit.item, hit.offset, len(first_word)))
            label = QLabel(text)
            label.setWordWrap(True)
            label.setTextFormat(Qt.TextFormat.RichText)
            label.setContentsMargins(4, 4, 4, 4)
            label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            row.setSizeHint(label.sizeHint())
            self.results.addItem(row)
            self.results.setItemWidget(row, label)

    def _open(self, row: QListWidgetItem) -> None:
        item, offset, length = row.data(ITEM_ROLE)
        self.hitActivated.emit(item, offset, length if offset >= 0 else 0)
