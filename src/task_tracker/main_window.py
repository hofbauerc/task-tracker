"""Main window: rail | list | detail."""

from __future__ import annotations

from datetime import date
from pathlib import Path

from PySide6.QtCore import QFileSystemWatcher, QRectF, QSettings, QSize, Qt, QTimer
from PySide6.QtGui import (
    QAction,
    QActionGroup,
    QColor,
    QFont,
    QGuiApplication,
    QKeySequence,
    QPainter,
)
from PySide6.QtWidgets import (
    QFileDialog,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QSplitter,
    QStackedWidget,
    QStyledItemDelegate,
)

from . import __version__, theme
from .detail import DetailPane
from .icons import app_icon
from .lists import DailyList, NotesList, SearchView, TaskList
from .switcher import QuickSwitcher
from .tasks import add_update_section, overdue_count
from .vault import DAILY_DIR, NOTES_DIR, TASKS_DIR, Item, Kind, Vault

TASKS, DAILY, NOTES, SEARCH = range(4)
SECTION_FOR_KIND = {Kind.TASK: TASKS, Kind.DAILY: DAILY, Kind.PAGE: NOTES}
DEFAULT_TITLES = {Kind.TASK: "New task", Kind.DAILY: "New note", Kind.PAGE: "New page"}
BADGE_ROLE = Qt.ItemDataRole.UserRole + 10


class RailDelegate(QStyledItemDelegate):
    """Draws a red count badge (overdue tasks) on rail items."""

    def paint(self, painter, option, index):
        super().paint(painter, option, index)
        count = index.data(BADGE_ROLE)
        if not count:
            return
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        text = str(count)
        font = QFont(option.font)
        font.setBold(True)
        font.setPointSizeF(font.pointSizeF() * 0.8)
        painter.setFont(font)
        w = max(18, painter.fontMetrics().horizontalAdvance(text) + 10)
        r = option.rect
        badge = QRectF(r.right() - w - 6, r.center().y() - 9, w, 18)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#cf222e"))
        painter.drawRoundedRect(badge, 9, 9)
        painter.setPen(QColor("white"))
        painter.drawText(badge, Qt.AlignmentFlag.AlignCenter, text)
        painter.restore()


class MainWindow(QMainWindow):
    def __init__(self, vault: Vault, settings: QSettings | None = None):
        super().__init__()
        self.settings = settings or QSettings()
        self.today = date.today
        self.vault = vault
        self.current: Item | None = None
        self._back: list[Item] = []
        self._fwd: list[Item] = []
        self._docs: dict[int, Item] = {}
        self._dirty: set[Item] = set()
        self._titles_sent: list[dict] | None = None
        self._close_ready = False
        self._last_day = self.today()

        self.setWindowIcon(app_icon())
        self.resize(1300, 820)

        # ---- rail
        self.rail = QListWidget()
        self.rail.setItemDelegate(RailDelegate(self.rail))
        self.rail.setFixedWidth(130)
        self.rail.setFrameShape(QListWidget.Shape.NoFrame)
        for label in ("☑  Tasks", "📅  Daily", "📝  Notes", "🔍  Search"):
            it = QListWidgetItem(label)
            it.setSizeHint(QSize(120, 38))
            self.rail.addItem(it)
        self.rail.currentRowChanged.connect(self._on_section)

        # ---- lists
        self.task_list = TaskList()
        self.task_list.today_fn = lambda: self.today()
        self.daily_list = DailyList()
        self.notes_list = NotesList()
        self.search_view = SearchView()
        self.stack = QStackedWidget()
        for w in (self.task_list, self.daily_list, self.notes_list, self.search_view):
            self.stack.addWidget(w)
        for lst in (self.task_list, self.daily_list, self.notes_list):
            lst.itemActivated.connect(lambda item: self.open_item(item))
        self.task_list.newRequested.connect(lambda: self.new_item(Kind.TASK))
        self.daily_list.newRequested.connect(lambda: self.new_item(Kind.DAILY))
        self.notes_list.newRequested.connect(lambda: self.new_item(Kind.PAGE))
        self.search_view.hitActivated.connect(self._open_hit)

        # ---- detail
        self.detail = DetailPane()
        self.editor = self.detail.editor
        self.editor.textEdited.connect(self._on_text)
        self.editor.linkActivated.connect(self._on_link)
        self.detail.metaChanged.connect(self._on_meta)
        self.detail.titleEditFinished.connect(self._on_title_finished)
        self.detail.deleteRequested.connect(self.delete_item)
        self.detail.addUpdateRequested.connect(self.add_update)
        self.detail.openItemRequested.connect(lambda item: self.open_item(item))

        self.splitter = QSplitter()
        self.splitter.addWidget(self.rail)
        self.splitter.addWidget(self.stack)
        self.splitter.addWidget(self.detail)
        self.splitter.setStretchFactor(1, 0)
        self.splitter.setStretchFactor(2, 1)
        self.splitter.setSizes([130, 380, 790])
        self.splitter.setCollapsible(0, False)
        self.setCentralWidget(self.splitter)

        # ---- timers
        self._save_timer = QTimer(self, singleShot=True, interval=1000)
        self._save_timer.timeout.connect(self.save_dirty)
        self._fs_timer = QTimer(self, singleShot=True, interval=400)
        self._fs_timer.timeout.connect(self._process_fs_changes)
        self._day_timer = QTimer(self, interval=5 * 60 * 1000)
        self._day_timer.timeout.connect(self._check_day_change)
        self._day_timer.start()

        self.watcher = QFileSystemWatcher(self)
        self.watcher.directoryChanged.connect(lambda _: self._fs_timer.start())
        self.watcher.fileChanged.connect(lambda _: self._fs_timer.start())

        self._build_menus()
        QGuiApplication.styleHints().colorSchemeChanged.connect(lambda *_: self.apply_theme())
        self.apply_theme()

        self.load_vault(vault)
        self._restore_settings()

    # ================================================================== setup
    def _build_menus(self) -> None:
        mb = self.menuBar()

        def act(menu, text, slot, shortcut=None):
            a = QAction(text, self)
            if shortcut:
                a.setShortcut(QKeySequence(shortcut))
                a.setShortcutContext(Qt.ShortcutContext.WindowShortcut)
            a.triggered.connect(slot)
            menu.addAction(a)
            self.addAction(a)
            return a

        f = mb.addMenu("&File")
        act(f, "New &task", lambda: self.new_item(Kind.TASK), "Ctrl+T")
        act(f, "New &daily note", lambda: self.new_item(Kind.DAILY), "Ctrl+Shift+D")
        act(f, "New &note", lambda: self.new_item(Kind.PAGE), "Ctrl+Shift+N")
        act(f, "New item in current section", self.new_in_section, "Ctrl+N")
        f.addSeparator()
        act(f, "&Open vault…", self.choose_vault)
        act(f, "Show vault folder", self._show_vault_folder)
        f.addSeparator()
        act(f, "&Quit", self.close, "Ctrl+Q")

        e = mb.addMenu("&Edit")
        act(e, "Add &update to task", self.add_update, "Ctrl+U")
        act(e, "Rename (focus title)", lambda: self.current and self.detail.focus_title(), "F2")
        act(e, "Move to trash", lambda: self.current and self.delete_item(self.current))

        g = mb.addMenu("&Go")
        act(g, "&Tasks", lambda: self.set_section(TASKS), "Ctrl+1")
        act(g, "&Daily notes", lambda: self.set_section(DAILY), "Ctrl+2")
        act(g, "&Notes", lambda: self.set_section(NOTES), "Ctrl+3")
        g.addSeparator()
        act(g, "Quick switcher…", self.quick_switch, "Ctrl+P")
        act(g, "&Search…", self.focus_search, "Ctrl+Shift+F")
        g.addSeparator()
        act(g, "&Back", self.go_back, "Alt+Left")
        act(g, "&Forward", self.go_forward, "Alt+Right")

        v = mb.addMenu("&View")
        theme_menu = v.addMenu("&Theme")
        group = QActionGroup(self)
        current = self.theme_mode()
        for mode in theme.MODES:
            a = QAction(mode.capitalize(), self, checkable=True)
            a.setChecked(mode == current)
            a.triggered.connect(lambda _=False, m=mode: self.set_theme_mode(m))
            group.addAction(a)
            theme_menu.addAction(a)

        h = mb.addMenu("&Help")
        act(h, "&About", self._about)

    def load_vault(self, vault: Vault) -> None:
        self.vault = vault
        vault.ensure_structure()
        vault.scan()
        self.editor.vault = vault
        for w in (self.task_list, self.daily_list, self.notes_list, self.search_view):
            w.set_vault(vault)
        self.current = None
        self._back.clear()
        self._fwd.clear()
        self._dirty.clear()
        self._docs.clear()
        self.detail.show_empty()
        self.setWindowTitle(f"Task Tracker — {vault.root.name}")
        self.refresh_views()
        self._reset_watches()
        if self.rail.currentRow() < 0:
            self.set_section(TASKS)

    def _restore_settings(self) -> None:
        geo = self.settings.value("window/geometry")
        if geo is not None:
            self.restoreGeometry(geo)
        state = self.settings.value("window/splitter")
        if state is not None:
            self.splitter.restoreState(state)
        self.set_section(int(self.settings.value("window/section", TASKS)))

    # ================================================================== theme
    def theme_mode(self) -> str:
        mode = str(self.settings.value("theme", "system"))
        return mode if mode in theme.MODES else "system"

    def set_theme_mode(self, mode: str) -> None:
        self.settings.setValue("theme", mode)
        self.apply_theme()

    def apply_theme(self) -> None:
        dark = theme.is_dark(self.theme_mode())
        theme.apply(dark)
        self.editor.set_dark(dark)
        if hasattr(self, "task_list"):
            self.refresh_views()

    # ================================================================== sections
    def set_section(self, index: int) -> None:
        self.rail.setCurrentRow(index)
        if index == SEARCH:
            self.search_view.focus_query()

    def _on_section(self, index: int) -> None:
        if index >= 0:
            self.stack.setCurrentIndex(index)

    def focus_search(self) -> None:
        self.set_section(SEARCH)

    # ================================================================== refresh
    def refresh_views(self) -> None:
        self.task_list.refresh()
        self.daily_list.refresh()
        self.notes_list.refresh()
        n = overdue_count(self.vault.of_kind(Kind.TASK), self.today())
        self.rail.item(TASKS).setData(BADGE_ROLE, n)
        self.rail.item(TASKS).setToolTip(f"{n} overdue" if n else "")
        titles = sorted(
            ({"title": i.title, "kind": i.kind.value} for i in self.vault.all_items()),
            key=lambda d: d["title"].lower(),
        )
        if titles != self._titles_sent:
            self._titles_sent = titles
            self.editor.set_titles(titles)
        if self.current is not None:
            self.detail.refresh_fields(self.vault.projects())
            self.detail.set_backlinks(self.vault.backlinks(self.current))

    def _check_day_change(self) -> None:
        if self.today() != self._last_day:
            self._last_day = self.today()
            self.refresh_views()

    # ================================================================== open / navigate
    def open_item(
        self,
        item: Item,
        cursor: int | None = None,
        select: tuple[int, int] | None = None,
        push: bool = True,
        focus: bool = False,
    ) -> None:
        if item is self.current:
            if select:
                self.editor.select_range(*select)
            elif cursor is not None:
                self.editor.select_range(cursor, 0)
            return
        if push and self.current is not None:
            self._back.append(self.current)
            self._fwd.clear()
        self.current = item
        self.detail.show_item(item, self.vault.projects())
        doc = self.editor.set_document(item.path, item.body, cursor, focus)
        self._docs[doc] = item
        for old in sorted(self._docs)[:-8]:
            del self._docs[old]
        if select:
            self.editor.select_range(*select)
        if self.rail.currentRow() != SEARCH:
            self.set_section(SECTION_FOR_KIND[item.kind])
        for lst in (self.task_list, self.daily_list, self.notes_list):
            lst.set_current(item)
        self.detail.set_backlinks(self.vault.backlinks(item))

    def _alive(self, item: Item) -> bool:
        return self.vault.items.get(item.path) is item

    def go_back(self) -> None:
        while self._back:
            item = self._back.pop()
            if self._alive(item):
                if self.current is not None:
                    self._fwd.append(self.current)
                self.open_item(item, push=False)
                return

    def go_forward(self) -> None:
        while self._fwd:
            item = self._fwd.pop()
            if self._alive(item):
                if self.current is not None:
                    self._back.append(self.current)
                self.open_item(item, push=False)
                return

    def _open_hit(self, item: Item, offset: int, length: int) -> None:
        if offset >= 0:
            self.open_item(item, select=(offset, length))
        else:
            self.open_item(item)

    def quick_switch(self) -> None:
        dlg = QuickSwitcher(self.vault, self)
        if dlg.exec() and dlg.chosen is not None:
            self.open_item(dlg.chosen, focus=True)

    # ================================================================== create / delete
    def new_item(self, kind: Kind, title: str | None = None) -> Item:
        item = self.vault.create(kind, title or DEFAULT_TITLES[kind])
        self.refresh_views()
        self.open_item(item)
        if title is None:
            self.detail.focus_title()
        else:
            self.editor.focus_editor()
        return item

    def new_in_section(self) -> None:
        section = self.rail.currentRow()
        kind = {TASKS: Kind.TASK, NOTES: Kind.PAGE}.get(section, Kind.DAILY)
        self.new_item(kind)

    def delete_item(self, item: Item) -> None:
        answer = QMessageBox.question(
            self,
            "Move to trash",
            f"Move “{item.title}” to the vault's .trash folder?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self._dirty.discard(item)
        self.vault.delete(item)
        self._back = [i for i in self._back if i is not item]
        self._fwd = [i for i in self._fwd if i is not item]
        if item is self.current:
            self.current = None
            self.editor.set_document(None, "")
            self.detail.show_empty()
        self.refresh_views()

    # ================================================================== editing / saving
    def _on_text(self, doc_id: int, text: str) -> None:
        item = self._docs.get(doc_id)
        if item is None or not self._alive(item) or item.body == text:
            return
        item.body = text
        self._mark_dirty(item)

    def _on_meta(self, item: Item) -> None:
        self._dirty.add(item)
        if self.detail.title.hasFocus() or self.detail.project.hasFocus():
            self._save_timer.start()
        else:
            self.save_dirty()

    def _mark_dirty(self, item: Item) -> None:
        self._dirty.add(item)
        self._save_timer.start()

    def save_dirty(self) -> None:
        self._save_timer.stop()
        for item in list(self._dirty):
            if not self._alive(item):
                continue
            self.vault.save(item)
            if item is self.current:
                self.editor.update_path(item.path)
        self._dirty.clear()
        self.refresh_views()
        self._reset_watches()

    def _on_title_finished(self, item: Item, old_title: str) -> None:
        self.save_dirty()
        n = self.vault.count_links_to(old_title, exclude=item)
        if not n:
            return
        answer = QMessageBox.question(
            self,
            "Update links?",
            f"{n} item{'s' if n != 1 else ''} link to “{old_title}”.\n"
            f"Update those links to “{item.title}”?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self.vault.rename_links(old_title, item.title, exclude=item)
            self.refresh_views()

    def add_update(self) -> None:
        item = self.current
        if item is None or item.kind is not Kind.TASK:
            return

        def apply(text):
            if self.current is not item or text is None:
                return
            body, cursor = add_update_section(text, self.today())
            if body != text:
                self.editor.replace_text(body, cursor)
            else:
                self.editor.select_range(cursor, 0)

        if self.editor.is_ready:
            self.editor.page().runJavaScript("window.editorApi.getText()", 0, apply)

    def _on_link(self, title: str) -> None:
        target = self.vault.resolve(title)
        if target is not None:
            self.open_item(target)
            return
        box = QMessageBox(self)
        box.setWindowTitle("Create item?")
        box.setText(f"“{title}” does not exist yet. Create it?")
        task_btn = box.addButton("Create task", QMessageBox.ButtonRole.AcceptRole)
        page_btn = box.addButton("Create note", QMessageBox.ButtonRole.AcceptRole)
        box.addButton(QMessageBox.StandardButton.Cancel)
        box.exec()
        if box.clickedButton() is task_btn:
            self.new_item(Kind.TASK, title)
        elif box.clickedButton() is page_btn:
            self.new_item(Kind.PAGE, title)

    # ================================================================== file watching
    def _reset_watches(self) -> None:
        root = self.vault.root
        dirs = [root / TASKS_DIR, root / NOTES_DIR, root / DAILY_DIR]
        dirs += [p for p in (root / DAILY_DIR).iterdir() if p.is_dir()] if dirs[2].is_dir() else []
        wanted = {str(p) for p in dirs if p.is_dir()} | {str(p) for p in self.vault.items}
        have = set(self.watcher.directories()) | set(self.watcher.files())
        if remove := have - wanted:
            self.watcher.removePaths(list(remove))
        if add := wanted - have:
            self.watcher.addPaths(list(add))

    def _disk_files(self) -> set[Path]:
        out = set()
        for sub in (TASKS_DIR, DAILY_DIR, NOTES_DIR):
            base = self.vault.root / sub
            if base.is_dir():
                out |= {p.resolve() for p in base.rglob("*.md") if self.vault.kind_for_path(p)}
        return out

    def _process_fs_changes(self) -> None:
        on_disk = self._disk_files()
        known = set(self.vault.items)
        changed = False
        for path in on_disk - known:
            self.vault.load_file(path)
            changed = True
        for path in known - on_disk:
            item = self.vault.items[path]
            self.vault.forget(path)
            changed = True
            if item is self.current:
                self.current = None
                self.detail.show_empty()
                self.statusBar().showMessage(f"“{item.title}” was removed outside the app", 6000)
        for path in on_disk & known:
            item = self.vault.items[path]
            try:
                mtime = path.stat().st_mtime
            except OSError:
                continue
            if mtime == item.mtime:
                continue
            changed = True
            if item is self.current and item in self._dirty:
                answer = QMessageBox.question(
                    self,
                    "File changed on disk",
                    f"“{item.title}” was changed outside the app while you were editing.\n\n"
                    "Reload it from disk (discarding your unsaved changes)?\n"
                    "Choose No to keep your version and overwrite the file.",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                )
                if answer == QMessageBox.StandardButton.No:
                    self.save_dirty()
                    continue
                self._dirty.discard(item)
            self.vault.load_file(path)
            if item is self.current:
                doc = self.editor.set_document(item.path, item.body)
                self._docs[doc] = item
        if changed:
            self.refresh_views()
        self._reset_watches()

    # ================================================================== vault switching
    def choose_vault(self) -> None:
        path = QFileDialog.getExistingDirectory(
            self, "Choose or create a vault folder", str(self.vault.root.parent)
        )
        if not path:
            return
        self.save_dirty()
        self.settings.setValue("vault", path)
        self.load_vault(Vault(path))

    def _show_vault_folder(self) -> None:
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices

        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.vault.root)))

    def _about(self) -> None:
        QMessageBox.about(
            self,
            "About Task Tracker",
            f"<b>Task Tracker</b> {__version__}<br>"
            f"Vault: <code>{self.vault.root}</code><br><br>"
            "Tasks, daily notes and pages as Markdown files.",
        )

    # ================================================================== closing
    def closeEvent(self, event):  # noqa: N802
        if not self._close_ready and self.editor.is_ready and self.current is not None:
            event.ignore()
            item = self.current

            def finish(text):
                if isinstance(text, str) and self._alive(item) and text != item.body:
                    item.body = text
                    self._dirty.add(item)
                self._close_ready = True
                self.close()

            self.editor.page().runJavaScript("window.editorApi.getText()", 0, finish)
            return
        self.save_dirty()
        self.settings.setValue("window/geometry", self.saveGeometry())
        self.settings.setValue("window/splitter", self.splitter.saveState())
        self.settings.setValue("window/section", max(0, self.rail.currentRow()))
        super().closeEvent(event)
