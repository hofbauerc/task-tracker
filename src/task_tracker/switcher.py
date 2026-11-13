"""Ctrl+P quick switcher: fuzzy search over all titles."""

from __future__ import annotations

from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import QDialog, QLineEdit, QListWidget, QListWidgetItem, QVBoxLayout

from .icons import status_icon
from .lists import ITEM_ROLE, KIND_NAMES
from .search import quick_switch
from .vault import Item, Kind, Vault


class QuickSwitcher(QDialog):
    def __init__(self, vault: Vault, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Go to…")
        self.setModal(True)
        self.resize(560, 420)
        self.vault = vault
        self.chosen: Item | None = None

        self.input = QLineEdit()
        self.input.setPlaceholderText("Type to search titles…")
        self.list = QListWidget()
        lay = QVBoxLayout(self)
        lay.addWidget(self.input)
        lay.addWidget(self.list)

        self.input.textChanged.connect(self._update)
        self.input.installEventFilter(self)
        self.input.returnPressed.connect(self._accept_current)
        self.list.itemActivated.connect(self._accept_item)
        self._update("")

    def _update(self, text: str) -> None:
        self.list.clear()
        for item in quick_switch(self.vault.all_items(), text):
            label = item.title
            if item.kind is Kind.DAILY:
                label += f"   ·  {item.created:%Y-%m-%d}"
            row = QListWidgetItem(f"{label}   [{KIND_NAMES[item.kind]}]")
            row.setData(ITEM_ROLE, item)
            if item.kind is Kind.TASK:
                row.setIcon(status_icon(item.status))
            self.list.addItem(row)
        if self.list.count():
            self.list.setCurrentRow(0)

    def eventFilter(self, obj, event):  # noqa: N802
        if obj is self.input and event.type() == QEvent.Type.KeyPress:
            key = event.key()
            if key in (Qt.Key.Key_Down, Qt.Key.Key_Up, Qt.Key.Key_PageDown, Qt.Key.Key_PageUp):
                self.list.keyPressEvent(event)
                return True
        return super().eventFilter(obj, event)

    def _accept_current(self) -> None:
        row = self.list.currentItem()
        if row is not None:
            self._accept_item(row)

    def _accept_item(self, row: QListWidgetItem) -> None:
        self.chosen = row.data(ITEM_ROLE)
        self.accept()
