"""Right pane: metadata strip + Markdown editor + 'Mentioned in' backlinks."""

from __future__ import annotations

from datetime import date, datetime

from PySide6.QtCore import QDate, QDateTime, Qt, QTime, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDateEdit,
    QDateTimeEdit,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from .editor_widget import EditorWidget
from .icons import status_icon
from .lists import ITEM_ROLE, KIND_NAMES
from .vault import STATUSES, Item, Kind, format_datetime

STATUS_LABELS = {"todo": "Todo", "in-progress": "In progress", "waiting": "Waiting", "done": "Done"}


class DetailPane(QStackedWidget):
    metaChanged = Signal(object)  # item
    titleEditFinished = Signal(object, str)  # item, title before editing
    deleteRequested = Signal(object)
    addUpdateRequested = Signal()
    openItemRequested = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.item: Item | None = None
        self._title_before_edit = ""

        # ---- empty state
        empty = QLabel(
            "Select an item, or create one:\n\n"
            "Ctrl+T  new task\nCtrl+Shift+D  new daily note\nCtrl+N  new item in current section\n"
            "Ctrl+P  quick switcher\nCtrl+Shift+F  search"
        )
        empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty.setStyleSheet("color: gray;")
        self.addWidget(empty)

        # ---- detail page
        page = QWidget()
        self.addWidget(page)

        self.title = QLineEdit()
        self.title.setPlaceholderText("Title")
        f = self.title.font()
        f.setPointSizeF(f.pointSizeF() * 1.5)
        f.setBold(True)
        self.title.setFont(f)
        self.title.setFrame(False)
        self.title.textEdited.connect(self._on_title)
        self.title.editingFinished.connect(self._on_title_finished)
        self.title.returnPressed.connect(lambda: self.editor.focus_editor())

        # task fields
        self.status = QComboBox()
        for s in STATUSES:
            self.status.addItem(status_icon(s), STATUS_LABELS[s], s)
        self.status.activated.connect(self._on_status)
        self.has_deadline = QCheckBox("Deadline")
        self.deadline = QDateEdit()
        self.deadline.setCalendarPopup(True)
        self.deadline.setDisplayFormat("ddd yyyy-MM-dd")
        self.deadline.calendarWidget().setFirstDayOfWeek(Qt.DayOfWeek.Monday)
        self.has_deadline.toggled.connect(self._on_deadline)
        self.deadline.dateChanged.connect(self._on_deadline)
        self.project = QComboBox()
        self.project.setEditable(True)
        self.project.setMinimumContentsLength(12)
        self.project.lineEdit().setPlaceholderText("Project")
        self.project.currentTextChanged.connect(self._on_project)
        self.add_update = QPushButton("+ Add update")
        self.add_update.setToolTip("Jump to today's ## date section (Ctrl+U)")
        self.add_update.clicked.connect(self.addUpdateRequested)

        # daily fields
        self.created = QDateTimeEdit()
        self.created.setCalendarPopup(True)
        self.created.setDisplayFormat("ddd yyyy-MM-dd  HH:mm")
        self.created.calendarWidget().setFirstDayOfWeek(Qt.DayOfWeek.Monday)
        self.created.dateTimeChanged.connect(self._on_created)

        # page fields
        self.pinned = QCheckBox("📌 Pinned")
        self.pinned.toggled.connect(self._on_pinned)

        self.kind_label = QLabel()
        self.kind_label.setStyleSheet("color: gray;")
        self.delete_btn = QToolButton()
        self.delete_btn.setText("🗑")
        self.delete_btn.setToolTip("Move to trash")
        self.delete_btn.clicked.connect(lambda: self.item and self.deleteRequested.emit(self.item))

        meta = QHBoxLayout()
        meta.setContentsMargins(0, 0, 0, 0)
        for w in (
            self.kind_label,
            self.status,
            self.has_deadline,
            self.deadline,
            self.project,
            self.created,
            self.pinned,
        ):
            meta.addWidget(w)
        meta.addStretch(1)
        meta.addWidget(self.add_update)
        meta.addWidget(self.delete_btn)

        self.editor = EditorWidget()
        self.editor.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        # backlinks
        self.backlinks_toggle = QToolButton()
        self.backlinks_toggle.setCheckable(True)
        self.backlinks_toggle.setChecked(True)
        self.backlinks_toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.backlinks_toggle.setArrowType(Qt.ArrowType.DownArrow)
        self.backlinks_toggle.setAutoRaise(True)
        self.backlinks_toggle.toggled.connect(self._toggle_backlinks)
        self.backlinks = QListWidget()
        self.backlinks.itemActivated.connect(self._open_backlink)
        self.backlinks.itemClicked.connect(self._open_backlink)

        lay = QVBoxLayout(page)
        lay.setContentsMargins(8, 6, 8, 6)
        lay.setSpacing(4)
        lay.addWidget(self.title)
        lay.addLayout(meta)
        lay.addWidget(self.editor, 1)
        lay.addWidget(self.backlinks_toggle)
        lay.addWidget(self.backlinks)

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
            self.has_deadline,
            self.deadline,
            self.project,
            self.created,
            self.pinned,
        )
        for w in widgets:
            w.blockSignals(True)
        if not self.title.hasFocus():
            self.title.setText(item.title)
        is_task, is_daily, is_page = (item.kind is k for k in (Kind.TASK, Kind.DAILY, Kind.PAGE))
        for w in (self.status, self.has_deadline, self.deadline, self.project, self.add_update):
            w.setVisible(is_task)
        self.created.setVisible(is_daily)
        self.pinned.setVisible(is_page)
        self.kind_label.setText(KIND_NAMES[item.kind])
        if is_task:
            self.status.setCurrentIndex(STATUSES.index(item.status))
            dl = item.deadline
            self.has_deadline.setChecked(dl is not None)
            self.deadline.setEnabled(dl is not None)
            self.deadline.setDate(QDate(dl.year, dl.month, dl.day) if dl else QDate.currentDate())
            if not self.project.hasFocus():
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
        for w in widgets:
            w.blockSignals(False)

    def set_backlinks(self, links: list[tuple[Item, str]]) -> None:
        self.backlinks.clear()
        for item, snippet in links:
            when = item.created.strftime("%Y-%m-%d")
            row = QListWidgetItem(f"{item.title}  ·  {when}   —   {snippet}")
            row.setData(ITEM_ROLE, item)
            row.setToolTip(snippet)
            self.backlinks.addItem(row)
        rows = min(len(links), 5)
        row_h = self.backlinks.sizeHintForRow(0) if links else 0
        self.backlinks.setFixedHeight(rows * row_h + 2 * self.backlinks.frameWidth() + 2)
        self.backlinks_toggle.setText(f"Mentioned in ({len(links)})")
        self.backlinks_toggle.setVisible(True)
        self.backlinks.setVisible(self.backlinks_toggle.isChecked() and bool(links))

    def _toggle_backlinks(self, on: bool) -> None:
        self.backlinks_toggle.setArrowType(
            Qt.ArrowType.DownArrow if on else Qt.ArrowType.RightArrow
        )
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

    def _on_deadline(self, *_):
        if self.item is None:
            return
        on = self.has_deadline.isChecked()
        self.deadline.setEnabled(on)
        self.item.meta["deadline"] = self.deadline.date().toPython() if on else None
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

    def _on_pinned(self, on: bool) -> None:
        if self.item is None:
            return
        self.item.meta["pinned"] = True if on else None
        self._changed()
