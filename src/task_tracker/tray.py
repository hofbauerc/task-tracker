"""Top-bar (system tray / AppIndicator) icon with a quick task overview."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date

from PySide6.QtCore import QObject, QRectF, Qt
from PySide6.QtGui import QAction, QColor, QFont, QIcon, QPainter
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from . import tasks as T
from .icons import app_icon, status_icon
from .vault import Item

MAX_PER_GROUP = 6


def badge_icon(count: int) -> QIcon:
    """App icon with a red count in the corner (plain icon when count is 0)."""
    base = app_icon()
    if not count:
        return base
    size = 64
    pm = base.pixmap(size, size)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    text = str(count) if count < 100 else "99+"
    d = 34 if len(text) == 1 else 40
    r = QRectF(size - d, 0, d, 30)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#e5484d"))
    p.drawRoundedRect(r, 15, 15)
    f = QFont()
    f.setBold(True)
    f.setPixelSize(22)
    p.setFont(f)
    p.setPen(QColor("white"))
    p.drawText(r, Qt.AlignmentFlag.AlignCenter, text)
    p.end()
    return QIcon(pm)


class TrayController(QObject):
    """Owns the tray icon and its menu. The menu is built even when no tray exists
    (e.g. in the devcontainer) so it can be tested."""

    def __init__(
        self,
        parent,
        open_task: Callable[[Item], None],
        show_window: Callable[[], None],
        quick_add: Callable[[], None],
        quit_app: Callable[[], None],
    ):
        super().__init__(parent)
        self.open_task = open_task
        self.show_window = show_window
        self.quick_add = quick_add
        self.quit_app = quit_app
        self.menu = QMenu()
        self.summary = ""
        self.tray: QSystemTrayIcon | None = None
        if QSystemTrayIcon.isSystemTrayAvailable():
            self.tray = QSystemTrayIcon(app_icon(), parent)
            self.tray.setContextMenu(self.menu)
            self.tray.activated.connect(self._activated)
            self.tray.show()

    @property
    def available(self) -> bool:
        return self.tray is not None

    def _activated(self, reason) -> None:
        # Most AppIndicator hosts open the menu on click; others send Trigger.
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self.show_window()

    def notify(self, title: str, text: str) -> None:
        if self.tray is not None:
            self.tray.showMessage(title, text, app_icon(), 4000)

    def update(self, tasks: list[Item], today: date) -> None:
        open_tasks = [t for t in tasks if T.is_open(t) and t.status != "waiting"]
        urgent = sorted(
            (t for t in open_tasks if t.urgent),
            key=lambda t: (t.deadline or date.max, t.title.lower()),
        )
        overdue_all = [t for t in open_tasks if T.is_overdue(t, today)]
        open_tasks = [t for t in open_tasks if not t.urgent]  # listed once, under Urgent
        overdue = sorted(
            (t for t in open_tasks if T.is_overdue(t, today)), key=lambda t: t.deadline
        )
        due_today = [t for t in open_tasks if t.deadline == today]
        week_end = T.end_of_week(today)
        this_week = sorted(
            (t for t in open_tasks if t.deadline and today < t.deadline <= week_end),
            key=lambda t: t.deadline,
        )

        parts = []
        if urgent:
            parts.append(f"{len(urgent)} urgent")
        if overdue_all:
            parts.append(f"{len(overdue_all)} overdue")
        if due_today:
            parts.append(f"{len(due_today)} due today")
        self.summary = " · ".join(parts) or "Nothing due today"

        m = self.menu
        m.clear()
        head = m.addAction(self.summary)
        head.setEnabled(False)
        sections = (
            ("Urgent", urgent),
            ("Overdue", overdue),
            ("Today", due_today),
            ("This week", this_week),
        )
        for label, group in sections:
            if not group:
                continue
            m.addSection(label)
            for task in group[:MAX_PER_GROUP]:
                when = (
                    "" if task.deadline in (None, today) else f"   {task.deadline:%a %m-%d}"
                )
                proj = f"   · {task.project}" if task.project else ""
                act = QAction(status_icon(task.status), f"{task.title}{when}{proj}", m)
                act.triggered.connect(lambda _=False, t=task: self.open_task(t))
                m.addAction(act)
            if len(group) > MAX_PER_GROUP:
                more = m.addAction(f"… {len(group) - MAX_PER_GROUP} more")
                more.triggered.connect(self.show_window)
        m.addSeparator()
        m.addAction("Quick add task…").triggered.connect(self.quick_add)
        m.addAction("Open Task Tracker").triggered.connect(self.show_window)
        m.addSeparator()
        m.addAction("Quit Task Tracker").triggered.connect(self.quit_app)

        if self.tray is not None:
            self.tray.setIcon(badge_icon(len(overdue_all)))
            self.tray.setToolTip(f"Task Tracker — {self.summary}")
