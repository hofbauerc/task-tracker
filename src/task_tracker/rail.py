"""Left sidebar: brand, navigation (tasks / inbox / projects / daily / notes / search)."""

from __future__ import annotations

import zlib
from dataclasses import dataclass

from PySide6.QtCore import QPoint, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QScrollArea,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from . import theme
from .icons import app_icon, icon

TASKS, DAILY, NOTES, SEARCH = range(4)

PROJECT_COLORS = (
    "#5b5bd6",
    "#e5484d",
    "#2f9e67",
    "#d9822b",
    "#0090ff",
    "#c2298a",
    "#8e4ec6",
    "#12a594",
    "#a18072",
    "#3e63dd",
)


def project_color(name: str) -> str:
    return PROJECT_COLORS[zlib.crc32(name.lower().encode()) % len(PROJECT_COLORS)]


def dot_icon(color: str, size: int = 18) -> QIcon:
    pm = QPixmap(size * 2, size * 2)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(color))
    d = size * 1.1  # canvas is 2*size; ~55% of the icon box
    p.drawRoundedRect(QRectF(size - d / 2, size - d / 2, d, d), d * 0.32, d * 0.32)
    p.end()
    return QIcon(pm)


@dataclass
class ProjectInfo:
    name: str
    open: int
    overdue: int
    archived: bool = False


TASK_MIME = "application/x-task-tracker-task"


class RailButton(QToolButton):
    taskDropped = Signal(list)  # task file paths dropped on this button

    def __init__(self, text: str, icon_name: str | None, parent=None):
        super().__init__(parent)
        self._drop_hover = False
        self.setObjectName("RailButton")
        self.setText(text)
        self.icon_name = icon_name
        self.badge = 0
        self.badge_danger = True
        self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.setIconSize(QSize(18, 18))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumHeight(34)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def apply_theme(self) -> None:
        if self.icon_name is None:
            return
        t = theme.current()
        ic = QIcon()
        ic.addPixmap(
            icon(self.icon_name, t.muted).pixmap(36, 36), QIcon.Mode.Normal, QIcon.State.Off
        )
        ic.addPixmap(
            icon(self.icon_name, t.accent_text).pixmap(36, 36), QIcon.Mode.Normal, QIcon.State.On
        )
        self.setIcon(ic)

    # ---- drop target (projects and Inbox)
    def enable_task_drops(self) -> None:
        self.setAcceptDrops(True)

    def dragEnterEvent(self, e):  # noqa: N802
        if e.mimeData().hasFormat(TASK_MIME):
            e.acceptProposedAction()
            self._drop_hover = True
            self.update()
        else:
            e.ignore()

    def dragLeaveEvent(self, e):  # noqa: N802
        self._drop_hover = False
        self.update()

    def dropEvent(self, e):  # noqa: N802
        self._drop_hover = False
        self.update()
        if e.mimeData().hasFormat(TASK_MIME):
            paths = bytes(e.mimeData().data(TASK_MIME)).decode().split("\n")
            e.acceptProposedAction()
            self.taskDropped.emit([p for p in paths if p])

    def set_badge(self, n: int, danger: bool = True) -> None:
        if (n, danger) != (self.badge, self.badge_danger):
            self.badge, self.badge_danger = n, danger
            self.update()

    def paintEvent(self, event):  # noqa: N802
        super().paintEvent(event)
        t = theme.current()
        if self._drop_hover:
            p = QPainter(self)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(QPen(QColor(t.accent), 2, Qt.PenStyle.DashLine))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 8, 8)
            p.end()
        if not self.badge:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        f = QFont(self.font())
        f.setPointSizeF(f.pointSizeF() * 0.78)
        f.setWeight(QFont.Weight.Bold if self.badge_danger else QFont.Weight.DemiBold)
        text = str(self.badge)
        w = max(18, QFontMetrics(f).horizontalAdvance(text) + 10)
        r = QRectF(self.width() - w - 8, self.height() / 2 - 9, w, 18)
        p.setFont(f)
        if self.badge_danger:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(t.danger))
            p.drawRoundedRect(r, 9, 9)
            p.setPen(QColor("#ffffff"))
        else:
            p.setPen(QColor(t.faint))
        p.drawText(r, Qt.AlignmentFlag.AlignCenter, text)
        p.end()


class Rail(QWidget):
    navigated = Signal(int, object)  # section, task scope (None=all, ""=inbox, name)
    themeToggleRequested = Signal()
    newProjectRequested = Signal()
    renameProjectRequested = Signal(str)
    deleteProjectRequested = Signal(str)
    tasksDropped = Signal(list, str)  # task paths, target project ("" = Inbox)
    archiveProjectRequested = Signal(str, bool)  # name, archive?

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Rail")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setFixedWidth(212)
        self._targets: dict[int, tuple[int, object]] = {}
        self._project_buttons: dict[str, RailButton] = {}
        self._projects: list[ProjectInfo] = []

        logo = QLabel()
        logo.setPixmap(app_icon().pixmap(26, 26))
        title = QLabel("Task Tracker")
        title.setObjectName("RailTitle")
        brand = QHBoxLayout()
        brand.setContentsMargins(8, 4, 4, 4)
        brand.setSpacing(9)
        brand.addWidget(logo)
        brand.addWidget(title)
        brand.addStretch(1)

        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.group.idToggled.connect(self._on_toggled)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 14, 10, 12)
        lay.setSpacing(2)
        lay.addLayout(brand)
        lay.addSpacing(14)

        self.all_button = self._add_button(lay, "All tasks", "tasks", 0, (TASKS, None))
        self.inbox_button = self._add_button(lay, "Inbox", "inbox", 1, (TASKS, ""))
        self.inbox_button.enable_task_drops()
        self.inbox_button.taskDropped.connect(lambda paths: self.tasksDropped.emit(paths, ""))
        self.daily_button = self._add_button(lay, "Daily notes", "daily", 2, (DAILY, None))
        self.notes_button = self._add_button(lay, "Notes", "notes", 3, (NOTES, None))
        self.search_button = self._add_button(lay, "Search", "search", 4, (SEARCH, None))
        self._section_buttons = {
            TASKS: self.all_button,
            DAILY: self.daily_button,
            NOTES: self.notes_button,
            SEARCH: self.search_button,
        }

        # ---- projects
        head = QHBoxLayout()
        head.setContentsMargins(10, 16, 2, 4)
        label = QLabel("PROJECTS")
        label.setObjectName("RailSection")
        self.new_project_button = QToolButton()
        self.new_project_button.setObjectName("IconButton")
        self.new_project_button.setToolTip("New project")
        self.new_project_button.setIconSize(QSize(14, 14))
        self.new_project_button.clicked.connect(self.newProjectRequested)
        head.addWidget(label)
        head.addStretch(1)
        head.addWidget(self.new_project_button)
        lay.addLayout(head)

        self.projects_box = QWidget()
        self.projects_box.setObjectName("RailProjects")
        self.projects_layout = QVBoxLayout(self.projects_box)
        self.projects_layout.setContentsMargins(0, 0, 0, 0)
        self.projects_layout.setSpacing(2)
        self.projects_layout.addStretch(1)
        self.empty_projects = QLabel("No projects yet")
        self.empty_projects.setObjectName("RailFooter")
        self.empty_projects.setContentsMargins(12, 2, 0, 0)
        self.projects_layout.insertWidget(0, self.empty_projects)
        # collapsible "Archived" section below the active projects
        self.archived_toggle = QToolButton()
        self.archived_toggle.setObjectName("Disclosure")
        self.archived_toggle.setCheckable(True)
        self.archived_toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.archived_toggle.setIconSize(QSize(12, 12))
        self.archived_toggle.toggled.connect(self._toggle_archived)
        self.archived_box = QWidget()
        self.archived_layout = QVBoxLayout(self.archived_box)
        self.archived_layout.setContentsMargins(0, 0, 0, 0)
        self.archived_layout.setSpacing(2)
        self.projects_layout.insertWidget(self.projects_layout.count() - 1, self.archived_toggle)
        self.projects_layout.insertWidget(self.projects_layout.count() - 1, self.archived_box)
        self.archived_toggle.hide()
        self.archived_box.hide()
        scroll = QScrollArea()
        scroll.setObjectName("RailScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(self.projects_box)
        lay.addWidget(scroll, 1)

        self.theme_button = RailButton("Dark mode", "moon")
        self.theme_button.setToolTip("Toggle light/dark (Ctrl+Shift+L)")
        self.theme_button.clicked.connect(self.themeToggleRequested)
        lay.addWidget(self.theme_button)
        self.footer = QLabel()
        self.footer.setObjectName("RailFooter")
        self.footer.setContentsMargins(10, 6, 4, 0)
        lay.addWidget(self.footer)

    def _add_button(self, lay, text, icon_name, bid, target) -> RailButton:
        b = RailButton(text, icon_name)
        b.setCheckable(True)
        self.group.addButton(b, bid)
        self._targets[bid] = target
        lay.addWidget(b)
        return b

    # ------------------------------------------------------------------ navigation
    def _on_toggled(self, bid: int, checked: bool) -> None:
        if checked and bid in self._targets:
            self.navigated.emit(*self._targets[bid])

    def current(self) -> tuple[int, object]:
        return self._targets.get(self.group.checkedId(), (-1, None))

    def currentRow(self) -> int:  # noqa: N802 (kept from the QListWidget days)
        return self.current()[0]

    def select(self, section: int, scope=None) -> None:
        """Check the button for (section, scope) and emit `navigated` if it changed."""
        if section == TASKS:
            if scope is None:
                button = self.all_button
            elif scope == "":
                button = self.inbox_button
            else:
                button = self._project_buttons.get(scope, self.all_button)
                if button.property("archived"):
                    self.archived_toggle.setChecked(True)
        else:
            button = self._section_buttons.get(section)
        if button is not None:
            button.setChecked(True)

    def setCurrentRow(self, section: int) -> None:  # noqa: N802
        self.select(section)

    # ------------------------------------------------------------------ badges
    def set_badge(self, section: int, n: int) -> None:
        self._section_buttons[section].set_badge(n)
        self._section_buttons[section].setToolTip(f"{n} overdue" if n else "")

    def badge(self, section: int) -> int:
        return self._section_buttons[section].badge

    def set_inbox_count(self, open_count: int, overdue: int) -> None:
        if overdue:
            self.inbox_button.set_badge(overdue, danger=True)
        else:
            self.inbox_button.set_badge(open_count, danger=False)

    # ------------------------------------------------------------------ projects
    def project_names(self) -> list[str]:
        return [p.name for p in self._projects]

    def _toggle_archived(self, on: bool) -> None:
        self.archived_box.setVisible(on)
        self.archived_toggle.setIcon(
            icon("chevron-down" if on else "chevron-right", theme.current().faint, 12)
        )

    def set_projects(self, projects: list[ProjectInfo]) -> None:
        selected = self.current()
        key = [(p.name, p.archived) for p in projects]
        if key != [(p.name, p.archived) for p in self._projects]:
            self.group.blockSignals(True)
            for b in self._project_buttons.values():
                self.group.removeButton(b)
                self._targets.pop(self.group.id(b), None)
                b.deleteLater()
            self._project_buttons.clear()
            for k in [k for k in self._targets if k >= 100]:
                del self._targets[k]
            for i, info in enumerate(projects):
                b = RailButton(info.name, None)
                b.setCheckable(True)
                b.setIcon(dot_icon(project_color(info.name)))
                b.setIconSize(QSize(14, 14))
                b.enable_task_drops()
                b.taskDropped.connect(
                    lambda paths, name=info.name: self.tasksDropped.emit(paths, name)
                )
                b.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
                b.customContextMenuRequested.connect(
                    lambda pos, name=info.name, btn=b: self._project_menu(name, btn, pos)
                )
                self.group.addButton(b, 100 + i)
                self._targets[100 + i] = (TASKS, info.name)
                self._project_buttons[info.name] = b
                if info.archived:
                    b.setProperty("archived", True)
                    self.archived_layout.addWidget(b)
                else:
                    # active projects go above the "Archived" toggle
                    idx = self.projects_layout.indexOf(self.archived_toggle)
                    self.projects_layout.insertWidget(idx, b)
            # restore the checked project, if it still exists
            if selected[0] == TASKS and isinstance(selected[1], str) and selected[1]:
                if (btn := self._project_buttons.get(selected[1])) is not None:
                    btn.setChecked(True)
            self.group.blockSignals(False)
        self._projects = list(projects)
        active = [p for p in projects if not p.archived]
        archived = [p for p in projects if p.archived]
        self.empty_projects.setVisible(not active)
        self.archived_toggle.setVisible(bool(archived))
        self.archived_toggle.setText(f"ARCHIVED  {len(archived)}")
        self._toggle_archived(self.archived_toggle.isChecked())
        for info in projects:
            b = self._project_buttons[info.name]
            if info.archived:
                b.set_badge(0)
            elif info.overdue:
                b.set_badge(info.overdue, danger=True)
            else:
                b.set_badge(info.open, danger=False)
            b.setToolTip(
                f"{info.name}: {info.open} open"
                + (f", {info.overdue} overdue" if info.overdue else "")
                + "\nRight-click to rename or delete"
            )

    def _project_menu(self, name: str, button: QToolButton, pos: QPoint) -> None:
        menu = QMenu(self)
        archived = next((p.archived for p in self._projects if p.name == name), False)
        menu.addAction("Unarchive project" if archived else "Archive project").triggered.connect(
            lambda: self.archiveProjectRequested.emit(name, not archived)
        )
        menu.addAction("Rename project…").triggered.connect(
            lambda: self.renameProjectRequested.emit(name)
        )
        menu.addAction("Delete project…").triggered.connect(
            lambda: self.deleteProjectRequested.emit(name)
        )
        menu.exec(button.mapToGlobal(pos))

    # ------------------------------------------------------------------ misc
    def set_vault_name(self, name: str) -> None:
        self.footer.setText(f"Vault: {name}")

    def apply_theme(self) -> None:
        dark = theme.current().dark
        for b in (
            self.all_button,
            self.inbox_button,
            self.daily_button,
            self.notes_button,
            self.search_button,
        ):
            b.apply_theme()
        self.new_project_button.setIcon(icon("plus", theme.current().muted, 14))
        self.theme_button.icon_name = "sun" if dark else "moon"
        self.theme_button.setText("Light mode" if dark else "Dark mode")
        self.theme_button.apply_theme()
        for b in self._project_buttons.values():
            b.update()
