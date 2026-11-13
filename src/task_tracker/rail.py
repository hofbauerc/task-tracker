"""Left sidebar: brand, section navigation with badges, theme toggle."""

from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QIcon, QPainter
from PySide6.QtWidgets import QButtonGroup, QHBoxLayout, QLabel, QToolButton, QVBoxLayout, QWidget

from . import theme
from .icons import app_icon, icon

SECTIONS = (("tasks", "Tasks"), ("daily", "Daily notes"), ("notes", "Notes"), ("search", "Search"))


class RailButton(QToolButton):
    def __init__(self, text: str, icon_name: str, parent=None):
        super().__init__(parent)
        self.setObjectName("RailButton")
        self.setText(text)
        self.icon_name = icon_name
        self.badge = 0
        self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.setIconSize(QSize(18, 18))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumHeight(36)
        self.setSizePolicy(
            self.sizePolicy().horizontalPolicy().Expanding, self.sizePolicy().verticalPolicy()
        )

    def apply_theme(self) -> None:
        t = theme.current()
        ic = QIcon()
        ic.addPixmap(
            icon(self.icon_name, t.muted).pixmap(36, 36), QIcon.Mode.Normal, QIcon.State.Off
        )
        ic.addPixmap(
            icon(self.icon_name, t.accent_text).pixmap(36, 36), QIcon.Mode.Normal, QIcon.State.On
        )
        self.setIcon(ic)

    def set_badge(self, n: int) -> None:
        if n != self.badge:
            self.badge = n
            self.update()

    def paintEvent(self, event):  # noqa: N802
        super().paintEvent(event)
        if not self.badge:
            return
        t = theme.current()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        f = QFont(self.font())
        f.setPointSizeF(f.pointSizeF() * 0.78)
        f.setWeight(QFont.Weight.Bold)
        text = str(self.badge)
        w = max(18, QFontMetrics(f).horizontalAdvance(text) + 10)
        r = QRectF(self.width() - w - 8, self.height() / 2 - 9, w, 18)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(t.danger))
        p.drawRoundedRect(r, 9, 9)
        p.setFont(f)
        p.setPen(QColor("#ffffff"))
        p.drawText(r, Qt.AlignmentFlag.AlignCenter, text)
        p.end()


class Rail(QWidget):
    sectionChanged = Signal(int)
    themeToggleRequested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Rail")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setFixedWidth(196)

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
        self.buttons: list[RailButton] = []
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 14, 10, 12)
        lay.setSpacing(2)
        lay.addLayout(brand)
        lay.addSpacing(14)
        for i, (name, label) in enumerate(SECTIONS):
            b = RailButton(label, name)
            b.setCheckable(True)
            self.group.addButton(b, i)
            self.buttons.append(b)
            lay.addWidget(b)
        self.group.idToggled.connect(self._on_toggled)
        lay.addStretch(1)

        self.theme_button = RailButton("Dark mode", "moon")
        self.theme_button.setToolTip("Toggle light/dark (Ctrl+Shift+L)")
        self.theme_button.clicked.connect(self.themeToggleRequested)
        lay.addWidget(self.theme_button)
        self.footer = QLabel()
        self.footer.setObjectName("RailFooter")
        self.footer.setContentsMargins(10, 6, 4, 0)
        lay.addWidget(self.footer)

    def _on_toggled(self, idx: int, checked: bool) -> None:
        if checked:
            self.sectionChanged.emit(idx)

    def currentRow(self) -> int:  # noqa: N802 (mirrors QListWidget API)
        return self.group.checkedId()

    def setCurrentRow(self, idx: int) -> None:  # noqa: N802
        if 0 <= idx < len(self.buttons):
            self.buttons[idx].setChecked(True)

    def set_badge(self, idx: int, n: int) -> None:
        self.buttons[idx].set_badge(n)
        self.buttons[idx].setToolTip(f"{n} overdue" if n else "")

    def badge(self, idx: int) -> int:
        return self.buttons[idx].badge

    def set_vault_name(self, name: str) -> None:
        self.footer.setText(f"Vault: {name}")

    def apply_theme(self) -> None:
        dark = theme.current().dark
        for b in self.buttons:
            b.apply_theme()
        self.theme_button.icon_name = "sun" if dark else "moon"
        self.theme_button.setText("Light mode" if dark else "Dark mode")
        self.theme_button.apply_theme()
