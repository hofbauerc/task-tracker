"""Middle-pane views: task list, daily notes, pages, search results."""

from __future__ import annotations

import html
from collections import defaultdict
from datetime import date, datetime

from PySide6.QtCore import QDate, QMimeData, QModelIndex, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QFontMetrics, QPainter, QTextCharFormat
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCalendarWidget,
    QCheckBox,
    QDateEdit,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QToolButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from . import tasks as T
from . import theme
from .icons import icon, paint_status
from .search import HL_END, HL_START, full_text_search
from .vault import Item, Kind, Vault

TASK_MIME = "application/x-task-tracker-task"
ITEM_ROLE = Qt.ItemDataRole.UserRole + 1
GROUP_ROLE = Qt.ItemDataRole.UserRole + 2  # group name on header rows
ROW_ROLE = Qt.ItemDataRole.UserRole + 3  # dict with display data
NOTES_GROUP = "Notes"  # a project's notes, shown above its tasks


KIND_NAMES = {Kind.TASK: "Task", Kind.DAILY: "Daily", Kind.PAGE: "Note", Kind.TEMPLATE: "Template"}


def format_due(d: date, today: date) -> str:
    if d.year == today.year:
        return d.strftime("%a %m-%d")
    return d.isoformat()


def relative_time(ts: float) -> str:
    dt = datetime.fromtimestamp(ts)
    delta = datetime.now() - dt
    if delta.total_seconds() < 60:
        return "just now"
    if delta.total_seconds() < 3600:
        return f"{int(delta.total_seconds() // 60)} min ago"
    if delta.days == 0:
        return f"{int(delta.total_seconds() // 3600)} h ago"
    if delta.days == 1:
        return "yesterday"
    if delta.days < 7:
        return dt.strftime("%a")
    return dt.strftime("%Y-%m-%d")


# ============================================================================ painting helpers


def _font(base: QFont, scale: float = 1.0, weight: QFont.Weight | None = None) -> QFont:
    f = QFont(base)
    f.setPointSizeF(base.pointSizeF() * scale)
    if weight is not None:
        f.setWeight(weight)
    return f


def paint_chip(
    p: QPainter, right: float, cy: float, text: str, fg: str, bg: str | None, base_font: QFont
) -> float:
    """Draw a pill right-aligned at `right`; returns its left x."""
    f = _font(base_font, 0.85, QFont.Weight.DemiBold)
    fm = QFontMetrics(f)
    w = fm.horizontalAdvance(text) + 14
    h = fm.height() + 4
    rect = QRectF(right - w, cy - h / 2, w, h)
    if bg:
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(bg))
        p.drawRoundedRect(rect, h / 2, h / 2)
    p.setFont(f)
    p.setPen(QColor(fg))
    p.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)
    return rect.left()


def paint_row_background(p: QPainter, option: QStyleOptionViewItem) -> QRectF:
    t = theme.current()
    r = QRectF(option.rect).adjusted(6, 1, -6, -1)
    selected = bool(option.state & QStyle.StateFlag.State_Selected)
    hover = bool(option.state & QStyle.StateFlag.State_MouseOver)
    if selected or hover:
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(t.accent_soft if selected else t.hover))
        p.drawRoundedRect(r, 7, 7)
    return r


def paint_group_header(
    p: QPainter,
    option: QStyleOptionViewItem,
    text: str,
    count: int | None,
    color: str,
    expandable: bool = True,
) -> None:
    t = theme.current()
    r = QRectF(option.rect).adjusted(10, 0, -10, 0)
    x = r.left()
    if expandable:
        open_ = bool(option.state & QStyle.StateFlag.State_Open)
        ic = icon("chevron-down" if open_ else "chevron-right", t.faint, 12)
        ic.paint(p, int(x), int(r.center().y() - 6), 12, 12)
        x += 17
    f = _font(option.font, 0.8, QFont.Weight.Bold)
    f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 0.6)
    p.setFont(f)
    p.setPen(QColor(color))
    fm = QFontMetrics(f)
    label = text.upper()
    p.drawText(
        QRectF(x, r.top(), r.width(), r.height()),
        Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
        label,
    )
    if count is not None:
        x2 = x + fm.horizontalAdvance(label) + 8
        p.setPen(QColor(t.faint))
        p.drawText(
            QRectF(x2, r.top(), 60, r.height()),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            str(count),
        )


# ============================================================================ delegates


class TaskDelegate(QStyledItemDelegate):
    def __init__(self, today_fn, parent=None):
        super().__init__(parent)
        self.today_fn = today_fn
        self.show_project = True

    def sizeHint(self, option, index):  # noqa: N802
        return QSize(100, 30 if index.data(GROUP_ROLE) else 34)

    def paint(self, p: QPainter, option, index: QModelIndex):
        t = theme.current()
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        group = index.data(GROUP_ROLE)
        if group:
            color = {T.URGENT: t.danger, T.OVERDUE: t.danger, T.TODAY: t.accent}.get(
                group, t.muted
            )
            paint_group_header(p, option, group, index.data(ROW_ROLE), color)
            p.restore()
            return

        task: Item = index.data(ITEM_ROLE)
        if task.kind is Kind.PAGE:
            self._paint_note(p, option, task)
            p.restore()
            return
        today = self.today_fn()
        r = paint_row_background(p, option)
        cy = r.center().y()
        paint_status(p, QRectF(r.left() + 8, cy - 8, 16, 16), task.status)

        right = r.right() - 8
        done = task.status == "done" or task.archived
        if done and task.completed:
            right = (
                paint_chip(
                    p,
                    right,
                    cy,
                    f"✓ {format_due(task.completed, today)}",
                    t.faint,
                    None,
                    option.font,
                )
                - 6
            )
        elif task.deadline:
            text = format_due(task.deadline, today)
            if T.is_overdue(task, today):
                fg, bg = t.danger, t.danger_soft
            elif task.deadline == today:
                fg, bg = t.accent_text, t.accent_soft
            else:
                fg, bg = t.muted, t.hover
            right = paint_chip(p, right, cy, text, fg, bg, option.font) - 6
        checked, total = task.checklist
        if total and not done:
            complete = checked == total
            right = (
                paint_chip(
                    p,
                    right,
                    cy,
                    f"✓ {checked}/{total}",
                    t.success if complete else t.muted,
                    t.success_soft if complete else None,
                    option.font,
                )
                - 4
            )
        if task.project and self.show_project:
            f = _font(option.font, 0.85)
            fm = QFontMetrics(f)
            proj = fm.elidedText(task.project, Qt.TextElideMode.ElideRight, 90)
            w = fm.horizontalAdvance(proj)
            p.setFont(f)
            p.setPen(QColor(t.faint))
            p.drawText(
                QRectF(right - w, r.top(), w, r.height()), Qt.AlignmentFlag.AlignVCenter, proj
            )
            right -= w + 10

        left = r.left() + 32
        if task.urgent and not done:
            icon("flag", t.danger, 14).paint(p, int(left), int(cy - 7), 14, 14)
            left += 19
        f = QFont(option.font)
        if done:
            f.setStrikeOut(True)
        p.setFont(f)
        p.setPen(QColor(t.faint if done else t.text))
        title_rect = QRectF(left, r.top(), max(10, right - left - 2), r.height())
        title = QFontMetrics(f).elidedText(
            task.title, Qt.TextElideMode.ElideRight, int(title_rect.width())
        )
        p.drawText(title_rect, Qt.AlignmentFlag.AlignVCenter, title)
        p.restore()

    def _paint_note(self, p: QPainter, option, page: Item) -> None:
        """A note row inside a project view: note icon, title, last edit."""
        t = theme.current()
        r = paint_row_background(p, option)
        cy = r.center().y()
        icon("pin" if page.pinned else "notes", t.accent if page.pinned else t.muted, 16).paint(
            p, int(r.left() + 8), int(cy - 8), 16, 16
        )
        f_when = _font(option.font, 0.85)
        when = relative_time(page.mtime)
        w = QFontMetrics(f_when).horizontalAdvance(when)
        right = r.right() - 8
        p.setFont(f_when)
        p.setPen(QColor(t.faint))
        p.drawText(QRectF(right - w, r.top(), w, r.height()), Qt.AlignmentFlag.AlignVCenter, when)
        right -= w + 10
        p.setFont(option.font)
        p.setPen(QColor(t.text))
        title_rect = QRectF(r.left() + 32, r.top(), max(10, right - r.left() - 34), r.height())
        p.drawText(
            title_rect,
            Qt.AlignmentFlag.AlignVCenter,
            QFontMetrics(option.font).elidedText(
                page.title, Qt.TextElideMode.ElideRight, int(title_rect.width())
            ),
        )


class DailyDelegate(QStyledItemDelegate):
    def sizeHint(self, option, index):  # noqa: N802
        return QSize(100, 30 if index.data(GROUP_ROLE) else 32)

    def paint(self, p: QPainter, option, index):
        t = theme.current()
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        day = index.data(GROUP_ROLE)
        if day:
            is_today = day == date.today()
            label = index.data(Qt.ItemDataRole.DisplayRole)
            paint_group_header(
                p,
                option,
                label + ("  · today" if is_today else ""),
                None,
                t.accent if is_today else t.muted,
            )
            p.restore()
            return
        note: Item = index.data(ITEM_ROLE)
        r = paint_row_background(p, option)
        f_time = _font(option.font, 0.88)
        p.setFont(f_time)
        p.setPen(QColor(t.faint))
        p.drawText(
            QRectF(r.left() + 12, r.top(), 44, r.height()),
            Qt.AlignmentFlag.AlignVCenter,
            note.created.strftime("%H:%M"),
        )
        p.setFont(option.font)
        p.setPen(QColor(t.text))
        rect = QRectF(r.left() + 60, r.top(), r.width() - 68, r.height())
        p.drawText(
            rect,
            Qt.AlignmentFlag.AlignVCenter,
            QFontMetrics(option.font).elidedText(
                note.title, Qt.TextElideMode.ElideRight, int(rect.width())
            ),
        )
        p.restore()


class NoteDelegate(QStyledItemDelegate):
    def sizeHint(self, option, index):  # noqa: N802
        return QSize(100, 48)

    def paint(self, p: QPainter, option, index):
        t = theme.current()
        page: Item = index.data(ITEM_ROLE)
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = paint_row_background(p, option)
        x = r.left() + 12
        if page.pinned:
            icon("pin", t.accent, 14).paint(p, int(x), int(r.top() + 9), 14, 14)
            x += 20
        f_title = _font(option.font, 1.0, QFont.Weight.DemiBold)
        p.setFont(f_title)
        p.setPen(QColor(t.text))
        p.drawText(
            QRectF(x, r.top() + 5, r.right() - x - 8, 20),
            Qt.AlignmentFlag.AlignVCenter,
            QFontMetrics(f_title).elidedText(
                page.title, Qt.TextElideMode.ElideRight, int(r.right() - x - 8)
            ),
        )
        f_sub = _font(option.font, 0.85)
        p.setFont(f_sub)
        p.setPen(QColor(t.faint))
        preview = " ".join(page.body.split())[:120] or "Empty note"
        where = f"{page.project}  ·  " if page.project else ""
        sub = f"{relative_time(page.mtime)}  ·  {where}{preview}"
        p.drawText(
            QRectF(r.left() + 12, r.top() + 24, r.width() - 20, 18),
            Qt.AlignmentFlag.AlignVCenter,
            QFontMetrics(f_sub).elidedText(sub, Qt.TextElideMode.ElideRight, int(r.width() - 20)),
        )
        p.restore()


# ============================================================================ shared bits


def section_header(title: str, button_tip: str) -> tuple[QWidget, QToolButton]:
    w = QWidget()
    lay = QHBoxLayout(w)
    lay.setContentsMargins(4, 2, 0, 2)
    label = QLabel(title)
    label.setObjectName("SectionTitle")
    w.title_label = label
    btn = QToolButton()
    btn.setObjectName("IconButton")
    btn.setToolTip(button_tip)
    btn.setIconSize(QSize(18, 18))
    lay.addWidget(label)
    lay.addStretch(1)
    lay.addWidget(btn)
    return w, btn


def _setup_view(view: QAbstractItemView) -> None:
    view.setMouseTracking(True)
    view.viewport().setAttribute(Qt.WidgetAttribute.WA_Hover)
    view.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    view.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
    view.setFrameShape(QListWidget.Shape.NoFrame)


class _ListBase(QWidget):
    itemActivated = Signal(object)
    newRequested = Signal()

    def __init__(self, title: str, tip: str, parent=None):
        super().__init__(parent)
        self.setObjectName("ListPane")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.vault: Vault | None = None
        self._current: Item | None = None
        self.header, self.new_btn = section_header(title, tip)
        self.new_btn.clicked.connect(self.newRequested)
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(10, 12, 10, 10)
        self.lay.setSpacing(8)
        self.lay.addWidget(self.header)

    def set_vault(self, vault: Vault) -> None:
        self.vault = vault

    def set_current(self, item: Item | None) -> None:
        self._current = item
        self._select(item)

    def apply_theme(self) -> None:
        self.new_btn.setIcon(icon("plus", theme.current().text))

    def _select(self, item: Item | None) -> None:  # pragma: no cover - overridden
        pass


class _GroupTree(QTreeWidget):
    """Single-column tree whose group rows toggle on click."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setHeaderHidden(True)
        self.setIndentation(0)
        self.setRootIsDecorated(False)
        self.setExpandsOnDoubleClick(False)
        self.setUniformRowHeights(False)
        _setup_view(self)
        self.itemClicked.connect(self._toggle)

    def _toggle(self, item: QTreeWidgetItem, _col: int) -> None:
        if item.data(0, GROUP_ROLE):
            item.setExpanded(not item.isExpanded())


class _TaskTree(_GroupTree):
    """Task rows can be dragged onto a project (or the Inbox) in the sidebar."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setDragEnabled(True)
        self.setDragDropMode(QAbstractItemView.DragDropMode.DragOnly)

    def mimeTypes(self):  # noqa: N802
        return [TASK_MIME]

    def mimeData(self, items):  # noqa: N802
        paths = [
            str(i.data(0, ITEM_ROLE).path) for i in items if i.data(0, ITEM_ROLE)
        ]  # tasks, notes
        mime = QMimeData()
        mime.setData(TASK_MIME, "\n".join(paths).encode())
        mime.setText("\n".join(i.text(0) for i in items))
        return mime


def _header_item(text: str, group, count: int | None = None) -> QTreeWidgetItem:
    head = QTreeWidgetItem([text])
    head.setData(0, GROUP_ROLE, group)
    head.setData(0, ROW_ROLE, count)
    head.setFlags(Qt.ItemFlag.ItemIsEnabled)  # not selectable, not draggable
    return head


# ============================================================================ tasks


class TaskList(_ListBase):
    archiveDoneRequested = Signal(list)  # done, not yet archived tasks in this list
    newNoteRequested = Signal()  # a new note in the open project

    def __init__(self, parent=None):
        super().__init__("All tasks", "New task (Ctrl+T)", parent)
        self.today_fn = date.today
        self.scope: str | None = None  # None = all tasks, "" = Inbox, else project name
        self._expanded = {T.WAITING: False, T.DONE: False, T.ARCHIVED: False}
        self._done_tasks: list[Item] = []

        # "…" menu next to "+"
        self.more_btn = QToolButton()
        self.more_btn.setObjectName("IconButton")
        self.more_btn.setToolTip("More")
        self.more_btn.setIconSize(QSize(18, 18))
        self.more_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.more_menu = QMenu(self.more_btn)
        self.new_note_action = self.more_menu.addAction("New note in this project")
        self.new_note_action.triggered.connect(self.newNoteRequested)
        self.archive_done_action = self.more_menu.addAction("Archive done tasks")
        self.archive_done_action.triggered.connect(
            lambda: self.archiveDoneRequested.emit(list(self._done_tasks))
        )
        self.more_btn.setMenu(self.more_menu)
        self.header.layout().insertWidget(self.header.layout().count() - 1, self.more_btn)

        self.subtitle = QLabel()
        self.subtitle.setObjectName("SectionSubtitle")
        self.subtitle.setContentsMargins(5, 0, 0, 0)
        self.filter = QLineEdit()
        self.filter.setObjectName("SearchField")
        self.filter.setPlaceholderText("Filter tasks…")
        self.filter.setClearButtonEnabled(True)
        self._filter_icon = self.filter.addAction(
            icon("search"), QLineEdit.ActionPosition.LeadingPosition
        )
        self.filter.textChanged.connect(self.refresh)
        self.show_all_done = QCheckBox("Show all done tasks")
        self.show_all_done.setToolTip(
            f"Otherwise only tasks done in the last {T.DONE_WINDOW_DAYS} days"
        )
        self.show_all_done.toggled.connect(self.refresh)

        self.tree = _TaskTree()
        self.delegate = TaskDelegate(lambda: self.today_fn(), self.tree)
        self.tree.setItemDelegate(self.delegate)
        self.tree.itemSelectionChanged.connect(self._on_selection)
        self.tree.itemExpanded.connect(lambda it: self._remember(it, True))
        self.tree.itemCollapsed.connect(lambda it: self._remember(it, False))

        self.lay.setSpacing(6)
        self.lay.addWidget(self.subtitle)
        self.lay.addWidget(self.filter)
        self.lay.addWidget(self.tree, 1)
        self.lay.addWidget(self.show_all_done)

    def apply_theme(self) -> None:
        super().apply_theme()
        self._filter_icon.setIcon(icon("search"))
        self.more_btn.setIcon(icon("more", theme.current().text))

    def _remember(self, it: QTreeWidgetItem, expanded: bool) -> None:
        name = it.data(0, GROUP_ROLE)
        if name:
            self._expanded[name] = expanded

    def set_scope(self, scope: str | None) -> None:
        self.scope = scope
        self.refresh()

    def scope_title(self) -> str:
        if self.scope is None:
            return "All tasks"
        return self.scope or "Inbox"

    def refresh(self) -> None:
        if self.vault is None:
            return
        today = self.today_fn()
        if self.scope and self.scope not in self.vault.projects():
            self.scope = None  # project vanished (deleted/renamed elsewhere)
        tasks = self.vault.visible_tasks(self.scope)
        title = self.scope_title()
        if self.scope and self.vault.is_project_archived(self.scope):
            title += "  (archived)"
        self.header.title_label.setText(title)
        self.new_btn.setToolTip(f"New task in {self.scope_title()} (Ctrl+T)")
        self.new_note_action.setVisible(bool(self.scope))
        self.delegate.show_project = not self.scope
        open_tasks = [t for t in tasks if T.is_open(t)]
        self._done_tasks = [t for t in tasks if t.status == "done" and not t.archived]
        self.archive_done_action.setText(f"Archive done tasks ({len(self._done_tasks)})")
        self.archive_done_action.setEnabled(bool(self._done_tasks))
        overdue = sum(1 for t in tasks if T.is_overdue(t, today))
        summary = f"{len(open_tasks)} open"
        if overdue:
            summary += f"  ·  {overdue} overdue"
        self.subtitle.setText(summary)
        needle = self.filter.text().strip().lower()
        if needle:
            tasks = [t for t in tasks if needle in t.title.lower()]
        notes = []
        if self.scope:  # a real project (not All tasks / Inbox)
            notes = sorted(self.vault.notes_in(self.scope), key=lambda p: (not p.pinned, -p.mtime))
            notes = [n for n in notes if needle in n.title.lower()]

        scroll = self.tree.verticalScrollBar().value()
        self.tree.blockSignals(True)
        self.tree.clear()
        groups = T.group_tasks(tasks, today, self.show_all_done.isChecked())
        if notes:
            groups.insert(0, (NOTES_GROUP, notes))
        archived = sorted((t for t in tasks if t.archived), key=lambda t: -t.mtime)
        if archived:
            groups.append((T.ARCHIVED, archived))
        for name, group in groups:
            head = _header_item(name, name, len(group))
            self.tree.addTopLevelItem(head)
            for task in group:
                row = QTreeWidgetItem([task.title])
                row.setData(0, ITEM_ROLE, task)
                tip = f"Status: {task.status}" if task.kind is Kind.TASK else "Note"
                if task.kind is Kind.TASK and task.urgent:
                    tip += "  ·  urgent"
                row.setToolTip(0, f"{task.title}\n{tip}")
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
        out = []
        for i in range(self.tree.topLevelItemCount()):
            head = self.tree.topLevelItem(i)
            out += [head.child(j).text(0) for j in range(head.childCount())]
        return out


# ============================================================================ daily


class DailyList(_ListBase):
    newFromTemplate = Signal(object)  # template Item, or None for a blank note
    editTemplate = Signal(object)
    newTemplate = Signal()

    def __init__(self, parent=None):
        super().__init__("Daily notes", "New daily note (Ctrl+Shift+D)", parent)
        self.new_btn.setObjectName("SplitButton")
        self.new_btn.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)
        self.template_menu = QMenu(self.new_btn)
        self.new_btn.setMenu(self.template_menu)
        self._menu_key = None
        self.calendar = QCalendarWidget()
        self.calendar.setFirstDayOfWeek(Qt.DayOfWeek.Monday)
        self.calendar.setGridVisible(False)
        self.calendar.setVerticalHeaderFormat(QCalendarWidget.VerticalHeaderFormat.NoVerticalHeader)
        self.calendar.setHorizontalHeaderFormat(
            QCalendarWidget.HorizontalHeaderFormat.ShortDayNames
        )
        self.calendar.clicked.connect(self._on_date_clicked)
        self.calendar.setFixedHeight(230)

        self.tree = _GroupTree()
        self.tree.setItemDelegate(DailyDelegate(self.tree))
        self.tree.itemSelectionChanged.connect(self._on_selection)

        self.hint = QLabel()
        self.hint.setObjectName("Hint")
        self.hint.hide()
        self.lay.addWidget(self.calendar)
        self.lay.addWidget(self.hint)
        self.lay.addWidget(self.tree, 1)
        self._day_items: dict[date, QTreeWidgetItem] = {}

    def _rebuild_template_menu(self) -> None:
        templates = self.vault.templates()
        default = self.vault.default_template()
        key = tuple((tpl.title, tpl is default) for tpl in templates)
        if key == self._menu_key:
            return
        self._menu_key = key
        m = self.template_menu
        m.clear()
        blank = m.addAction("Blank note" + ("" if default else "   (default)"))
        blank.triggered.connect(lambda: self.newFromTemplate.emit(None))
        if templates:
            m.addSeparator()
            for tpl in templates:
                label = tpl.title + ("   (default)" if tpl is default else "")
                m.addAction(icon("notes"), label).triggered.connect(
                    lambda _=False, t=tpl: self.newFromTemplate.emit(t)
                )
        m.addSeparator()
        edit = m.addMenu("Edit template")
        edit.setEnabled(bool(templates))
        for tpl in templates:
            edit.addAction(tpl.title).triggered.connect(
                lambda _=False, t=tpl: self.editTemplate.emit(t)
            )
        m.addAction("New template…").triggered.connect(self.newTemplate)
        name = default.title if default else "blank"
        self.new_btn.setToolTip(f"New daily note ({name}) — Ctrl+Shift+D\nArrow: choose a template")

    def refresh(self) -> None:
        if self.vault is None:
            return
        self._rebuild_template_menu()
        t = theme.current()
        by_day: dict[date, list[Item]] = defaultdict(list)
        for note in self.vault.of_kind(Kind.DAILY):
            by_day[note.created.date()].append(note)

        self.calendar.setDateTextFormat(QDate(), QTextCharFormat())
        weekend = QTextCharFormat()
        weekend.setForeground(QBrush(QColor(t.muted)))
        for day in (Qt.DayOfWeek.Saturday, Qt.DayOfWeek.Sunday):
            self.calendar.setWeekdayTextFormat(day, weekend)
        header = QTextCharFormat()
        header.setForeground(QBrush(QColor(t.faint)))
        header.setFontWeight(QFont.Weight.DemiBold)
        self.calendar.setHeaderTextFormat(header)
        marked = QTextCharFormat()
        marked.setFontWeight(QFont.Weight.Bold)
        marked.setForeground(QBrush(QColor(t.accent)))
        for d in by_day:
            self.calendar.setDateTextFormat(QDate(d.year, d.month, d.day), marked)

        scroll = self.tree.verticalScrollBar().value()
        self.tree.blockSignals(True)
        self.tree.clear()
        self._day_items.clear()
        for d in sorted(by_day, reverse=True):
            head = _header_item(d.strftime("%a %Y-%m-%d"), d)
            self.tree.addTopLevelItem(head)
            self._day_items[d] = head
            for note in sorted(by_day[d], key=lambda n: n.created):
                row = QTreeWidgetItem([f"{note.created:%H:%M}   {note.title}"])
                row.setData(0, ITEM_ROLE, note)
                row.setToolTip(0, note.title)
                head.addChild(row)
            head.setExpanded(True)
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
        head.child(0).setSelected(True)

    def _on_selection(self) -> None:
        sel = self.tree.selectedItems()
        if sel and (item := sel[0].data(0, ITEM_ROLE)) is not None:
            self.itemActivated.emit(item)


# ============================================================================ pages


class NotesList(_ListBase):
    def __init__(self, parent=None):
        super().__init__("Notes", "New note (Ctrl+Shift+N)", parent)
        self.list = QListWidget()
        _setup_view(self.list)
        self.list.setItemDelegate(NoteDelegate(self.list))
        self.list.itemSelectionChanged.connect(self._on_selection)
        self.lay.addWidget(self.list, 1)

    def refresh(self) -> None:
        if self.vault is None:
            return
        pages = sorted(self.vault.of_kind(Kind.PAGE), key=lambda p: (not p.pinned, -p.mtime))
        self.list.blockSignals(True)
        self.list.clear()
        for page in pages:
            row = QListWidgetItem(page.title)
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


class SearchView(QWidget):
    hitActivated = Signal(object, int, int)  # item, offset, length

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("ListPane")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.vault: Vault | None = None

        title = QLabel("Search")
        title.setObjectName("SectionTitle")
        self.query = QLineEdit()
        self.query.setObjectName("SearchField")
        self.query.setPlaceholderText("Search everything…")
        self.query.setClearButtonEnabled(True)
        self._query_icon = self.query.addAction(
            icon("search"), QLineEdit.ActionPosition.LeadingPosition
        )

        self.kind_boxes: dict[Kind, QToolButton] = {}
        kinds = QHBoxLayout()
        kinds.setSpacing(6)
        for kind, label in ((Kind.TASK, "Tasks"), (Kind.DAILY, "Daily"), (Kind.PAGE, "Notes")):
            b = QToolButton()
            b.setObjectName("ChipButton")
            b.setText(label)
            b.setCheckable(True)
            b.setChecked(True)
            b.toggled.connect(self._schedule)
            self.kind_boxes[kind] = b
            kinds.addWidget(b)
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
        dates.addWidget(self.date_to)
        dates.addStretch(1)

        self.status = QLabel()
        self.status.setObjectName("Muted")
        self.results = QListWidget()
        self.results.setObjectName("SearchResults")
        _setup_view(self.results)
        self.results.setWordWrap(True)
        self.results.itemActivated.connect(self._open)
        self.results.itemClicked.connect(self._open)

        self._timer = QTimer(self, singleShot=True, interval=200)
        self._timer.timeout.connect(self.run)
        self.query.textChanged.connect(self._schedule)
        self.query.returnPressed.connect(self.run)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 12, 10, 10)
        lay.setSpacing(8)
        title_row = QHBoxLayout()
        title_row.setContentsMargins(4, 2, 0, 2)
        title_row.addWidget(title)
        lay.addLayout(title_row)
        lay.addWidget(self.query)
        lay.addLayout(kinds)
        lay.addLayout(dates)
        lay.addWidget(self.status)
        lay.addWidget(self.results, 1)

    def set_vault(self, vault: Vault) -> None:
        self.vault = vault

    def apply_theme(self) -> None:
        self._query_icon.setIcon(icon("search"))
        self.run()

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
        t = theme.current()
        kinds = {k for k, cb in self.kind_boxes.items() if cb.isChecked()}
        d_from = d_to = None
        if self.use_dates.isChecked():
            d_from = self.date_from.date().toPython()
            d_to = self.date_to.date().toPython()
        hits = full_text_search(self.vault.all_items(), q, kinds or None, d_from, d_to)
        self.status.setText(f"{len(hits)} result{'s' if len(hits) != 1 else ''}")
        first_word = q.split()[0]
        for hit in hits:
            snippet = html.escape(hit.snippet)
            snippet = snippet.replace(
                HL_START,
                f"<span style='background:{t.search_hl};color:{t.text};font-weight:600'>",
            ).replace(HL_END, "</span>")
            when = hit.item.created.strftime("%Y-%m-%d")
            text = (
                f"<div style='font-weight:600'>{html.escape(hit.item.title)}"
                f" <span style='color:{t.faint};font-weight:400'>"
                f"&nbsp;{KIND_NAMES[hit.item.kind]} · {when}</span></div>"
                f"<div style='color:{t.muted}'>{snippet}</div>"
            )
            row = QListWidgetItem()
            row.setData(ITEM_ROLE, (hit.item, hit.offset, len(first_word)))
            label = QLabel(text)
            label.setWordWrap(True)
            label.setTextFormat(Qt.TextFormat.RichText)
            label.setContentsMargins(10, 7, 10, 7)
            label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            label.setStyleSheet("background: transparent;")
            row.setSizeHint(label.sizeHint())
            self.results.addItem(row)
            self.results.setItemWidget(row, label)

    def _open(self, row: QListWidgetItem) -> None:
        item, offset, length = row.data(ITEM_ROLE)
        self.hitActivated.emit(item, offset, length if offset >= 0 else 0)
