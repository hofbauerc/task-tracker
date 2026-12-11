"""Right pane: header + metadata chips + Markdown editor + 'Mentioned in' backlinks."""

from __future__ import annotations

from datetime import date, datetime, timedelta

from PySide6.QtCore import (
    QDate,
    QDateTime,
    QPoint,
    QRectF,
    QSize,
    Qt,
    QTime,
    QVariantAnimation,
    Signal,
)
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QCalendarWidget,
    QCheckBox,
    QComboBox,
    QDateTimeEdit,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QToolButton,
    QToolTip,
    QVBoxLayout,
    QWidget,
    QWidgetAction,
)

from . import theme
from .editor_widget import EditorWidget
from .icons import icon, status_icon
from .lists import ITEM_ROLE, KIND_NAMES
from .vault import STATUSES, Item, Kind, format_datetime

STATUS_LABELS = {"todo": "Todo", "in-progress": "In progress", "waiting": "Waiting", "done": "Done"}


def _repolish(w: QWidget) -> None:
    w.style().unpolish(w)
    w.style().polish(w)


class DeadlineButton(QToolButton):
    """Chip showing the deadline; click opens a calendar with quick picks."""

    dateChanged = Signal(object)  # date | None

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("ChipButton")
        self.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.setIconSize(QSize(14, 14))
        self.today_fn = date.today
        self._date: date | None = None

        menu = QMenu(self)
        for label, fn in (
            ("Today", lambda t: t),
            ("Tomorrow", lambda t: t + timedelta(days=1)),
            ("Friday", lambda t: t + timedelta(days=(4 - t.weekday()) % 7)),
            ("Next Monday", lambda t: t + timedelta(days=7 - t.weekday())),
        ):
            menu.addAction(label).triggered.connect(
                lambda _=False, f=fn: self.set_date(f(self.today_fn()), emit=True)
            )
        menu.addSeparator()
        self.calendar = QCalendarWidget()
        self.calendar.setFirstDayOfWeek(Qt.DayOfWeek.Monday)
        self.calendar.setVerticalHeaderFormat(QCalendarWidget.VerticalHeaderFormat.NoVerticalHeader)
        self.calendar.setGridVisible(False)
        self.calendar.setMinimumSize(280, 220)
        self.calendar.clicked.connect(self._picked)
        wa = QWidgetAction(menu)
        wa.setDefaultWidget(self.calendar)
        menu.addAction(wa)
        menu.addSeparator()
        self.clear_action = menu.addAction("Clear deadline")
        self.clear_action.triggered.connect(lambda: self.set_date(None, emit=True))
        self.setMenu(menu)
        self._update()

    def _picked(self, qd: QDate) -> None:
        self.menu().close()
        self.set_date(qd.toPython(), emit=True)

    def date(self) -> date | None:
        return self._date

    def set_date(self, d: date | None, emit: bool = False) -> None:
        self._date = d
        self._update()
        if emit:
            self.dateChanged.emit(d)

    def _update(self) -> None:
        t = theme.current()
        d = self._date
        today = self.today_fn()
        overdue = d is not None and d < today
        if d is None:
            self.setText("Set deadline")
        elif d == today:
            self.setText("Due today")
        else:
            self.setText(f"Due {d:%a %Y-%m-%d}")
        self.setProperty("active", d is not None and not overdue)
        self.setProperty("danger", overdue)
        color = t.danger if overdue else (t.accent_text if d else t.muted)
        self.setIcon(icon("calendar", color, 14))
        self.clear_action.setEnabled(d is not None)
        if d:
            self.calendar.setSelectedDate(QDate(d.year, d.month, d.day))
        _repolish(self)


class HoldToDeleteButton(QToolButton):
    """Trash button that must be held down (1 s): a red ring fills, then `confirmed` fires."""

    confirmed = Signal()
    HOLD_MS = 1000
    REWIND_MS = 250
    HINT = "Hold for 1 second to move to trash"

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("HoldButton")
        self.setFixedSize(34, 34)
        self.setToolTip(self.HINT)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        self.progress = 0.0
        self._holding = False
        self._anim = QVariantAnimation(self)
        self._anim.valueChanged.connect(self._on_value)
        self._anim.finished.connect(self._on_finished)

    def _animate(self, target: float, full_ms: int) -> None:
        start = self.progress
        self._anim.stop()
        # Reconfiguring a used animation makes Qt re-emit valueChanged at its old
        # currentTime, which would clobber `progress` (e.g. jump straight to 1.0 and
        # delete instantly). Keep those spurious updates out.
        self._anim.blockSignals(True)
        self._anim.setStartValue(start)
        self._anim.setEndValue(target)
        self._anim.setDuration(max(1, int(full_ms * abs(target - start))))
        self._anim.blockSignals(False)
        self._anim.start()

    def _on_value(self, v) -> None:
        self.progress = float(v)
        self.update()

    def _on_finished(self) -> None:
        if self._holding and self.progress >= 1.0:
            self._holding = False
            self.progress = 0.0
            self.update()
            self.confirmed.emit()

    def mousePressEvent(self, e):  # noqa: N802
        if e.button() == Qt.MouseButton.LeftButton:
            # Always start from an empty ring, even if a previous hold is still rewinding.
            self.progress = 0.0
            self._holding = True
            self._animate(1.0, self.HOLD_MS)
            e.accept()
        else:
            super().mousePressEvent(e)

    def mouseReleaseEvent(self, e):  # noqa: N802
        if e.button() == Qt.MouseButton.LeftButton and self._holding:
            self._holding = False
            if self.progress < 0.1:  # a plain click: explain the gesture
                QToolTip.showText(self.mapToGlobal(QPoint(0, self.height() + 4)), self.HINT, self)
            self._animate(0.0, self.REWIND_MS * 4)
            e.accept()
        else:
            super().mouseReleaseEvent(e)

    def leaveEvent(self, e):  # noqa: N802
        self.update()
        super().leaveEvent(e)

    def paintEvent(self, _event):  # noqa: N802
        t = theme.current()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(2, 2, -2, -2)
        active = self.progress > 0
        if active or self.underMouse():
            bg = QColor(t.danger_soft if active else t.hover)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(bg)
            p.drawEllipse(r)
        if active:
            # faint full track, then the filling arc from 12 o'clock clockwise
            ring = r.adjusted(1.5, 1.5, -1.5, -1.5)
            track = QColor(t.danger)
            track.setAlphaF(0.18)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(track, 2.5))
            p.drawEllipse(ring)
            pen = QPen(QColor(t.danger), 2.5)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            p.drawArc(ring, 90 * 16, int(-self.progress * 360 * 16))
        color = t.danger if (active or self.underMouse()) else t.muted
        size = 18 - 2 * self.progress  # icon shrinks slightly while holding
        ic = icon("trash", color, 18)
        ic.paint(
            p, int(r.center().x() - size / 2), int(r.center().y() - size / 2), int(size), int(size)
        )
        p.end()


class DetailPane(QStackedWidget):
    metaChanged = Signal(object)  # item
    titleEditFinished = Signal(object, str)  # item, title before editing
    deleteRequested = Signal(object)
    defaultTemplateToggled = Signal(object, bool)  # template item, on
    archiveToggled = Signal(object, bool)  # task, archived
    urgentToggled = Signal(object, bool)  # task, urgent
    addUpdateRequested = Signal()
    openItemRequested = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.item: Item | None = None
        self._title_before_edit = ""

        # ---- empty state
        empty = QWidget()
        empty.setObjectName("EmptyState")
        empty.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        e_lay = QVBoxLayout(empty)
        e_lay.addStretch(1)
        e_title = QLabel("Nothing selected")
        e_title.setObjectName("EmptyTitle")
        e_text = QLabel(
            "<table cellspacing=6>"
            "<tr><td align=right><b>Ctrl+T</b></td><td>New task</td></tr>"
            "<tr><td align=right><b>Ctrl+Shift+D</b></td><td>New daily note</td></tr>"
            "<tr><td align=right><b>Ctrl+Shift+N</b></td><td>New note</td></tr>"
            "<tr><td align=right><b>Ctrl+P</b></td><td>Go to anything</td></tr>"
            "<tr><td align=right><b>Ctrl+Shift+F</b></td><td>Search</td></tr>"
            "</table>"
        )
        e_text.setObjectName("EmptyText")
        for w in (e_title, e_text):
            w.setAlignment(Qt.AlignmentFlag.AlignCenter)
            e_lay.addWidget(w)
        e_lay.addStretch(2)
        self.addWidget(empty)

        # ---- detail page
        page = QWidget()
        page.setObjectName("DetailPage")
        page.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.addWidget(page)

        self.kind_label = QLabel()
        self.kind_label.setObjectName("KindLabel")
        self.add_update = QPushButton("Add update")
        self.add_update.setObjectName("Primary")
        self.add_update.setToolTip("Jump to today's ## date section (Ctrl+U)")
        self.add_update.clicked.connect(self.addUpdateRequested)
        self.pinned = QToolButton()
        self.pinned.setCheckable(True)
        self.pinned.setObjectName("IconButton")
        self.pinned.setToolTip("Pin to top")
        self.pinned.toggled.connect(self._on_pinned)
        self.urgent_btn = QToolButton()
        self.urgent_btn.setObjectName("IconButton")
        self.urgent_btn.setCheckable(True)
        self.urgent_btn.toggled.connect(self._on_urgent)
        self.archive_btn = QToolButton()
        self.archive_btn.setObjectName("IconButton")
        self.archive_btn.setCheckable(True)
        self.archive_btn.toggled.connect(self._on_archive)
        self.delete_btn = HoldToDeleteButton()
        self.delete_btn.confirmed.connect(
            lambda: self.item and self.deleteRequested.emit(self.item)
        )
        top = QHBoxLayout()
        top.setSpacing(6)
        top.addWidget(self.kind_label)
        top.addStretch(1)
        top.addWidget(self.add_update)
        top.addWidget(self.pinned)
        top.addWidget(self.urgent_btn)
        top.addWidget(self.archive_btn)
        top.addWidget(self.delete_btn)

        self.title = QLineEdit()
        self.title.setObjectName("TitleEdit")
        self.title.setPlaceholderText("Untitled")
        self.title.textEdited.connect(self._on_title)
        self.title.editingFinished.connect(self._on_title_finished)
        self.title.returnPressed.connect(lambda: self.editor.focus_editor())

        # task chips
        self.status = QComboBox()
        self.status.setObjectName("Chip")
        for s in STATUSES:
            self.status.addItem(status_icon(s), STATUS_LABELS[s], s)
        self.status.activated.connect(self._on_status)
        self.deadline = DeadlineButton()
        self.deadline.dateChanged.connect(self._on_deadline)
        self.project = QComboBox()
        self.project.setObjectName("Chip")
        self.project.setEditable(True)
        self.project.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.project.setMinimumContentsLength(10)
        self.project.lineEdit().setPlaceholderText("Inbox (no project)")
        self.project.currentTextChanged.connect(self._on_project)

        # daily chip
        self.created = QDateTimeEdit()
        self.created.setObjectName("Chip")
        self.created.setCalendarPopup(True)
        self.created.setDisplayFormat("ddd yyyy-MM-dd  HH:mm")
        self.created.calendarWidget().setFirstDayOfWeek(Qt.DayOfWeek.Monday)
        self.created.dateTimeChanged.connect(self._on_created)

        # template chip
        self.default_template = QCheckBox("Default for new daily notes")
        self.default_template.toggled.connect(self._on_default_template)

        meta = QHBoxLayout()
        meta.setSpacing(6)
        for w in (self.status, self.deadline, self.project, self.created, self.default_template):
            meta.addWidget(w)
        meta.addStretch(1)

        self.editor = EditorWidget()
        self.editor.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        # backlinks
        self.backlinks_toggle = QToolButton()
        self.backlinks_toggle.setObjectName("Disclosure")
        self.backlinks_toggle.setCheckable(True)
        self.backlinks_toggle.setChecked(True)
        self.backlinks_toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.backlinks_toggle.setIconSize(QSize(14, 14))
        self.backlinks_toggle.toggled.connect(self._toggle_backlinks)
        self.backlinks = QListWidget()
        self.backlinks.setObjectName("Backlinks")
        self.backlinks.itemActivated.connect(self._open_backlink)
        self.backlinks.itemClicked.connect(self._open_backlink)

        header = QVBoxLayout()
        header.setContentsMargins(28, 16, 20, 4)
        header.setSpacing(8)
        header.addLayout(top)
        header.addWidget(self.title)
        header.addLayout(meta)
        footer = QVBoxLayout()
        footer.setContentsMargins(20, 0, 20, 12)
        footer.setSpacing(4)
        footer.addWidget(self.backlinks_toggle, 0, Qt.AlignmentFlag.AlignLeft)
        footer.addWidget(self.backlinks)

        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addLayout(header)
        lay.addWidget(self.editor, 1)
        lay.addLayout(footer)
        self.apply_theme()

    # ------------------------------------------------------------------ theme
    def apply_theme(self) -> None:
        t = theme.current()
        self.add_update.setIcon(icon("plus-circle", "#ffffff", 16))
        self.pinned.setIcon(icon("pin", t.accent if self.pinned.isChecked() else t.muted))
        self.delete_btn.update()
        self._update_archive_button()
        self._update_urgent_button()
        self.backlinks_toggle.setIcon(icon("link", t.muted, 14))
        for i, s in enumerate(STATUSES):
            self.status.setItemIcon(i, status_icon(s))
        self.deadline._update()
        self.editor.set_theme(t.dark, theme.css_vars(t))

    # ------------------------------------------------------------------ display
    def show_empty(self) -> None:
        self.item = None
        self.setCurrentIndex(0)

    def show_item(self, item: Item, projects: list[str]) -> None:
        self.item = item
        self.setCurrentIndex(1)
        self.refresh_fields(projects)

    def refresh_fields(self, projects: list[str]) -> None:
        item = self.item
        if item is None:
            return
        widgets = (
            self.title,
            self.status,
            self.deadline,
            self.project,
            self.created,
            self.pinned,
            self.default_template,
            self.archive_btn,
            self.urgent_btn,
        )
        for w in widgets:
            w.blockSignals(True)
        if not self.title.hasFocus():
            self.title.setText(item.title)
        is_task, is_daily, is_page = (item.kind is k for k in (Kind.TASK, Kind.DAILY, Kind.PAGE))
        for w in (self.status, self.deadline, self.add_update):
            w.setVisible(is_task)
        self.project.setVisible(is_task or is_page)
        self.created.setVisible(is_daily)
        self.pinned.setVisible(is_page)
        is_template = item.kind is Kind.TEMPLATE
        self.default_template.setVisible(is_template)
        if is_template:
            self.default_template.setChecked(bool(item.meta.get("default")))
        label = KIND_NAMES[item.kind].upper()
        self.archive_btn.setVisible(is_task)
        self.urgent_btn.setVisible(is_task)
        if is_task:
            self.archive_btn.setChecked(item.archived)
            self._update_archive_button()
            self.urgent_btn.setChecked(item.urgent)
            self._update_urgent_button()
            if item.urgent:
                label += "  ·  URGENT"
            if item.archived:
                label += "  ·  ARCHIVED"
        self.kind_label.setText(label)
        if is_task:
            self.status.setCurrentIndex(STATUSES.index(item.status))
            self.deadline.set_date(item.deadline)
        if (is_task or is_page) and not self.project.hasFocus():
            self.project.lineEdit().setPlaceholderText(
                "Inbox (no project)" if is_task else "No project"
            )
            self.project.clear()
            self.project.addItems(projects)
            self.project.setCurrentText(item.project)
        if is_daily:
            c = item.created
            self.created.setDateTime(
                QDateTime(QDate(c.year, c.month, c.day), QTime(c.hour, c.minute))
            )
        if is_page:
            self.pinned.setChecked(item.pinned)
            self.pinned.setIcon(icon("pin", theme.current().accent if item.pinned else None))
        for w in widgets:
            w.blockSignals(False)

    def set_backlinks(self, links: list[tuple[Item, str]]) -> None:
        self.backlinks.clear()
        for item, snippet in links:
            when = item.created.strftime("%Y-%m-%d")
            row = QListWidgetItem(f"{item.title}   ·   {when}   —   {snippet}")
            row.setData(ITEM_ROLE, item)
            row.setToolTip(snippet)
            self.backlinks.addItem(row)
        rows = min(len(links), 4)
        row_h = self.backlinks.sizeHintForRow(0) if links else 0
        self.backlinks.setFixedHeight(rows * row_h + 2 * self.backlinks.frameWidth() + 8)
        self.backlinks_toggle.setText(
            f"MENTIONED IN  {len(links)}" if links else "NOT MENTIONED ANYWHERE YET"
        )
        self.backlinks.setVisible(self.backlinks_toggle.isChecked() and bool(links))

    def _toggle_backlinks(self, on: bool) -> None:
        self.backlinks.setVisible(on and self.backlinks.count() > 0)

    def _open_backlink(self, row: QListWidgetItem) -> None:
        self.openItemRequested.emit(row.data(ITEM_ROLE))

    def focus_title(self, select_all: bool = True) -> None:
        self.title.setFocus()
        if select_all:
            self.title.selectAll()

    # ------------------------------------------------------------------ edits
    def _changed(self) -> None:
        if self.item is not None:
            self.metaChanged.emit(self.item)

    def _on_title(self, text: str) -> None:
        if self.item is None:
            return
        if not self._title_before_edit:
            self._title_before_edit = self.item.title
        self.item.meta["title"] = text.strip() or "Untitled"
        self._changed()

    def _on_title_finished(self) -> None:
        if self.item is not None and self._title_before_edit:
            old, self._title_before_edit = self._title_before_edit, ""
            if old != self.item.title:
                self.titleEditFinished.emit(self.item, old)

    def _on_status(self, index: int) -> None:
        if self.item is None:
            return
        status = self.status.itemData(index)
        meta = self.item.meta
        meta["status"] = status
        if status == "done":
            meta.setdefault("completed", date.today())
        else:
            meta.pop("completed", None)
        self._changed()

    def _on_deadline(self, d: date | None) -> None:
        if self.item is None:
            return
        self.item.meta["deadline"] = d
        self._changed()

    def _on_project(self, text: str) -> None:
        if self.item is None:
            return
        self.item.meta["project"] = text.strip() or None
        self._changed()

    def _on_created(self, dt: QDateTime) -> None:
        if self.item is None:
            return
        py: datetime = dt.toPython()
        self.item.meta["created"] = format_datetime(py)
        self._changed()

    def _update_archive_button(self) -> None:
        on = self.archive_btn.isChecked()
        t = theme.current()
        self.archive_btn.setIcon(icon("archive", t.accent if on else t.muted))
        self.archive_btn.setToolTip("Unarchive task" if on else "Archive task (Ctrl+E)")

    def _on_archive(self, on: bool) -> None:
        self._update_archive_button()
        if self.item is not None:
            self.archiveToggled.emit(self.item, on)

    def _update_urgent_button(self) -> None:
        on = self.urgent_btn.isChecked()
        t = theme.current()
        self.urgent_btn.setIcon(icon("flag", t.danger if on else t.muted))
        self.urgent_btn.setToolTip(
            "Not urgent (Ctrl+Shift+U)" if on else "Mark urgent — shown on top (Ctrl+Shift+U)"
        )

    def _on_urgent(self, on: bool) -> None:
        self._update_urgent_button()
        if self.item is not None:
            self.urgentToggled.emit(self.item, on)

    def _on_default_template(self, on: bool) -> None:
        if self.item is not None:
            self.defaultTemplateToggled.emit(self.item, on)

    def _on_pinned(self, on: bool) -> None:
        if self.item is None:
            return
        self.item.meta["pinned"] = True if on else None
        self.pinned.setIcon(icon("pin", theme.current().accent if on else None))
        self._changed()
