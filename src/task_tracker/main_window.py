"""Main window: rail | list | detail."""

from __future__ import annotations

from datetime import date, datetime
from pathlib import Path

from PySide6.QtCore import QFileSystemWatcher, QSettings, Qt, QTimer
from PySide6.QtGui import QAction, QActionGroup, QGuiApplication, QKeySequence
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QMainWindow,
    QMessageBox,
    QSplitter,
    QStackedWidget,
    QWidget,
)

from . import __version__, theme
from .detail import DetailPane
from .icons import app_icon
from .lists import DailyList, NotesList, SearchView, TaskList
from .quickadd import ParsedTask, QuickAddDialog
from .rail import ProjectInfo, Rail
from .switcher import QuickSwitcher
from .tasks import add_update_section, is_open, is_overdue, overdue_count
from .toast import Toast
from .tray import TrayController
from .vault import (
    DAILY_DIR,
    ITEM_DIRS,
    PROJECTS_DIR,
    Item,
    Kind,
    Vault,
    render_template,
)

TASKS, DAILY, NOTES, SEARCH = range(4)
SECTION_FOR_KIND = {Kind.TASK: TASKS, Kind.DAILY: DAILY, Kind.PAGE: NOTES, Kind.TEMPLATE: DAILY}
DEFAULT_TITLES = {
    Kind.TASK: "New task",
    Kind.DAILY: "New note",
    Kind.PAGE: "New page",
    Kind.TEMPLATE: "New template",
}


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
        self.rail = Rail()
        self.rail.navigated.connect(self._on_nav)
        self.rail.themeToggleRequested.connect(self.toggle_theme)
        self.rail.newProjectRequested.connect(self.new_project)
        self.rail.renameProjectRequested.connect(self.rename_project)
        self.rail.deleteProjectRequested.connect(self.delete_project)
        self.rail.tasksDropped.connect(self.move_tasks)
        self.rail.archiveProjectRequested.connect(self.archive_project)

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
        self.task_list.newNoteRequested.connect(lambda: self.new_item(Kind.PAGE))
        self.daily_list.newRequested.connect(lambda: self.new_item(Kind.DAILY))
        self.daily_list.newFromTemplate.connect(self.new_daily)
        self.daily_list.editTemplate.connect(lambda tpl: self.open_item(tpl))
        self.daily_list.newTemplate.connect(lambda: self.new_item(Kind.TEMPLATE))
        self.notes_list.newRequested.connect(lambda: self.new_item(Kind.PAGE))
        self.search_view.hitActivated.connect(self._open_hit)

        # ---- detail
        self.detail = DetailPane()
        self.detail.deadline.today_fn = lambda: self.today()
        self.editor = self.detail.editor
        self.editor.textEdited.connect(self._on_text)
        self.editor.linkActivated.connect(self._on_link)
        self.detail.metaChanged.connect(self._on_meta)
        self.detail.titleEditFinished.connect(self._on_title_finished)
        self.detail.defaultTemplateToggled.connect(self._on_default_template)
        self.detail.archiveToggled.connect(lambda item, on: self.archive_tasks([item], on))
        self.detail.urgentToggled.connect(self.set_urgent)
        self.task_list.archiveDoneRequested.connect(lambda tasks: self.archive_tasks(tasks, True))
        self.detail.deleteRequested.connect(lambda item: self.delete_item(item, confirm=False))
        self.detail.addUpdateRequested.connect(self.add_update)
        self.detail.openItemRequested.connect(lambda item: self.open_item(item))

        self.splitter = QSplitter()
        self.splitter.setHandleWidth(1)
        self.splitter.addWidget(self.stack)
        self.splitter.addWidget(self.detail)
        self.splitter.setStretchFactor(0, 0)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setSizes([380, 820])
        self.splitter.setCollapsible(0, False)
        self.splitter.setCollapsible(1, False)
        central = QWidget()
        row = QHBoxLayout(central)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        row.addWidget(self.rail)
        row.addWidget(self.splitter, 1)
        self.setCentralWidget(central)
        self.toast = Toast(central)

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

        self._quitting = False
        self.tray = TrayController(
            self,
            open_task=self._open_from_tray,
            show_window=self.show_and_raise,
            quick_add=self.quick_add,
            quit_app=self.quit_app,
        )
        if self.tray.available:
            # closing dialogs while the window is hidden must not end the app
            QApplication.instance().setQuitOnLastWindowClosed(False)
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
        act(f, "&Quick add task…", self.quick_add, "Ctrl+Space")
        act(f, "New &daily note", lambda: self.new_item(Kind.DAILY), "Ctrl+Shift+D")
        act(f, "New &note", lambda: self.new_item(Kind.PAGE), "Ctrl+Shift+N")
        act(f, "New item in current section", self.new_in_section, "Ctrl+N")
        act(f, "New &project…", self.new_project)
        f.addSeparator()
        act(f, "&Open vault…", self.choose_vault)
        act(f, "Show vault folder", self._show_vault_folder)
        f.addSeparator()
        act(f, "&Quit", self.quit_app, "Ctrl+Q")

        e = mb.addMenu("&Edit")
        act(e, "Add &update to task", self.add_update, "Ctrl+U")
        act(e, "&Archive / unarchive task", self._toggle_archive_current, "Ctrl+E")
        act(e, "Mark task &urgent / not urgent", self._toggle_urgent_current, "Ctrl+Shift+U")
        act(e, "Rename (focus title)", lambda: self.current and self.detail.focus_title(), "F2")
        act(e, "Move to trash", lambda: self.current and self.delete_item(self.current))

        g = mb.addMenu("&Go")
        act(g, "&All tasks", lambda: self.rail.select(TASKS, None), "Ctrl+1")
        act(g, "&Inbox", lambda: self.rail.select(TASKS, ""))
        act(g, "&Daily notes", lambda: self.set_section(DAILY), "Ctrl+2")
        act(g, "&Notes", lambda: self.set_section(NOTES), "Ctrl+3")
        g.addSeparator()
        act(g, "Quick switcher…", self.quick_switch, "Ctrl+P")
        act(g, "&Search…", self.focus_search, "Ctrl+Shift+F")
        g.addSeparator()
        act(g, "&Back", self.go_back, "Alt+Left")
        act(g, "&Forward", self.go_forward, "Alt+Right")

        v = mb.addMenu("&View")
        act(v, "Toggle &dark mode", self.toggle_theme, "Ctrl+Shift+L")
        keep = QAction("Keep running in the top bar when closed", self, checkable=True)
        keep.setChecked(self.close_to_tray())
        keep.setEnabled(self.tray.available)
        if not self.tray.available:
            keep.setToolTip("No top-bar/tray area available in this session")
        keep.toggled.connect(lambda on: self.settings.setValue("tray/close_to_tray", on))
        v.addAction(keep)
        theme_menu = v.addMenu("&Theme")
        group = QActionGroup(self)
        current = self.theme_mode()
        self._theme_actions: dict[str, QAction] = {}
        for mode in theme.MODES:
            a = QAction(mode.capitalize(), self, checkable=True)
            a.setChecked(mode == current)
            a.triggered.connect(lambda _=False, m=mode: self.set_theme_mode(m))
            group.addAction(a)
            theme_menu.addAction(a)
            self._theme_actions[mode] = a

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
        self.rail.set_vault_name(vault.root.name)
        self.refresh_views()
        self._reset_watches()
        if self.rail.currentRow() < 0:
            self.set_section(TASKS)

    def _restore_settings(self) -> None:
        geo = self.settings.value("window/geometry")
        if geo is not None:
            self.restoreGeometry(geo)
        state = self.settings.value("window/splitter2")
        if state is not None:
            self.splitter.restoreState(state)
        section = int(self.settings.value("window/section", TASKS))
        scope = self.settings.value("window/scope", "\x00")
        scope = None if scope == "\x00" else str(scope)
        if section == TASKS:
            self.rail.select(TASKS, scope)
        else:
            self.set_section(section)

    # ================================================================== tray
    def close_to_tray(self) -> bool:
        return str(self.settings.value("tray/close_to_tray", "true")).lower() == "true"

    def show_and_raise(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def _open_from_tray(self, task: Item) -> None:
        self.show_and_raise()
        if self._alive(task):
            self.open_item(task)

    def quit_app(self) -> None:
        self._quitting = True
        self.close()

    def _flush_editor(self, then) -> None:
        """Pull the editor's latest text, save everything, then call `then()`."""
        item = self.current
        if not self.editor.is_ready or item is None:
            self.save_dirty()
            then()
            return

        def finish(text):
            if isinstance(text, str) and self._alive(item) and text != item.body:
                item.body = text
                self._dirty.add(item)
            self.save_dirty()
            then()

        self.editor.page().runJavaScript("window.editorApi.getText()", 0, finish)

    # ================================================================== theme
    def theme_mode(self) -> str:
        mode = str(self.settings.value("theme", "system"))
        return mode if mode in theme.MODES else "system"

    def set_theme_mode(self, mode: str) -> None:
        self.settings.setValue("theme", mode)
        if action := getattr(self, "_theme_actions", {}).get(mode):
            action.setChecked(True)
        self.apply_theme()

    def toggle_theme(self) -> None:
        self.set_theme_mode("light" if theme.current().dark else "dark")

    def apply_theme(self) -> None:
        theme.apply(theme.is_dark(self.theme_mode()))
        self.rail.apply_theme()
        for w in (self.task_list, self.daily_list, self.notes_list, self.search_view, self.detail):
            w.apply_theme()
        if getattr(self, "vault", None) is not None and self.vault.items is not None:
            self.refresh_views()
        for w in (self.task_list.tree, self.daily_list.tree, self.notes_list.list):
            w.viewport().update()

    # ================================================================== sections
    def set_section(self, index: int) -> None:
        if index == TASKS:
            self.rail.select(TASKS, self.task_list.scope)
        else:
            self.rail.select(index)
        if index == SEARCH:
            self.search_view.focus_query()

    def _on_nav(self, section: int, scope) -> None:
        if section < 0:
            return
        self.stack.setCurrentIndex(section)
        if section == TASKS:
            self.task_list.set_scope(scope)
            self.task_list.set_current(self.current)

    def focus_search(self) -> None:
        self.set_section(SEARCH)

    # ================================================================== refresh
    def refresh_views(self) -> None:
        today = self.today()
        tasks = self.vault.of_kind(Kind.TASK)
        infos = []
        for name in self.vault.projects():
            ts = [t for t in tasks if t.project == name]
            infos.append(
                ProjectInfo(
                    name,
                    sum(is_open(t) for t in ts),
                    sum(is_overdue(t, today) for t in ts),
                    self.vault.is_project_archived(name),
                )
            )
        self.rail.set_projects(infos)
        inbox = [t for t in tasks if not t.project]
        self.rail.set_inbox_count(
            sum(is_open(t) for t in inbox), sum(is_overdue(t, today) for t in inbox)
        )
        scope = self.task_list.scope
        if scope and scope not in self.vault.projects():
            self.rail.select(TASKS, None)  # its project disappeared
        elif self.rail.currentRow() < 0:
            self.rail.select(TASKS, None)
        self.task_list.refresh()
        self.daily_list.refresh()
        self.notes_list.refresh()
        self.rail.set_badge(TASKS, overdue_count(self.vault.visible_tasks(None), self.today()))
        if hasattr(self, "tray"):
            self.tray.update(self.vault.visible_tasks(None), self.today())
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
            scope = self.task_list.scope
            if item.kind is Kind.TASK and scope is not None and item.project != scope:
                self.rail.select(TASKS, item.project)  # its project (or Inbox)
            elif (
                item.kind is Kind.PAGE
                and self.rail.currentRow() == TASKS
                and scope
                and item.project == scope
            ):
                pass  # a note of the open project: stay in the project view
            else:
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
    def new_daily(self, template: Item | None = None) -> Item:
        """New daily note, optionally filled from a template."""
        if template is None:
            return self._new_item(Kind.DAILY, None)
        now = datetime.now()
        title, _ = render_template(str(template.meta.get("note_title") or template.title), now)
        body, cursor = render_template(template.body, now)
        item = self.vault.create(Kind.DAILY, title.strip() or "New note", now=now)
        item.body = body
        self.vault.save(item)
        self.refresh_views()
        self._reset_watches()
        self.open_item(item, cursor=cursor if cursor is not None else len(body))
        self.detail.focus_title()  # Enter jumps into the text at {{cursor}}
        return item

    def _on_default_template(self, template: Item, on: bool) -> None:
        self.vault.set_default_template(template if on else None)
        self.refresh_views()

    def new_item(self, kind: Kind, title: str | None = None) -> Item:
        if kind is Kind.DAILY and title is None:
            return self.new_daily(self.vault.default_template())
        return self._new_item(kind, title)

    def _new_item(self, kind: Kind, title: str | None = None) -> Item:
        meta = {}
        scope = self.task_list.scope
        if kind is Kind.TASK and scope:
            meta["project"] = scope  # new task lands in the open project
        elif kind is Kind.PAGE and scope and self.rail.currentRow() == TASKS:
            meta["project"] = scope  # so does a note created from a project view
        item = self.vault.create(kind, title or DEFAULT_TITLES[kind], **meta)
        self.refresh_views()
        self.open_item(item)
        if title is None:
            self.detail.focus_title()
        else:
            self.editor.focus_editor()
        return item

    # ================================================================== projects
    def new_project(self) -> None:
        name, ok = QInputDialog.getText(self, "New project", "Project name:")
        if not ok or not name.strip():
            return
        name = self.vault.create_project(name)
        self.refresh_views()
        self.rail.select(TASKS, name)

    def rename_project(self, old: str) -> None:
        new, ok = QInputDialog.getText(self, "Rename project", "New name:", text=old)
        new = new.strip()
        if not ok or not new or new == old:
            return
        self.save_dirty()
        self.vault.rename_project(old, new)
        new = next((p for p in self.vault.projects() if p.lower() == new.lower()), new)
        was_open = self.task_list.scope == old
        self.refresh_views()
        if was_open:
            self.rail.select(TASKS, new)

    def delete_project(self, name: str) -> None:
        n = len(self.vault.tasks_in(name))
        m = len(self.vault.notes_in(name))
        details = []
        if n:
            details.append(f"Its {n} task{'s' if n != 1 else ''} will move to the Inbox.")
        if m:
            details.append(
                f"Its {m} note{'s' if m != 1 else ''} will keep existing without a project."
            )
        answer = QMessageBox.question(
            self,
            "Delete project",
            f"Delete the project “{name}”?\n\n"
            + ("\n".join(details) or "It has no tasks or notes."),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self.save_dirty()
        self.vault.delete_project(name)
        if self.task_list.scope == name:
            self.rail.select(TASKS, None)
        self.refresh_views()

    def quick_add(self) -> None:
        scope = self.task_list.scope if self.rail.currentRow() == TASKS else None
        dlg = QuickAddDialog(self.vault.projects(), self.today(), scope or None, self)
        dlg.submitted.connect(self.add_parsed_task)
        self._quick_add_dialog = dlg  # keep a reference (tests, tray)
        dlg.exec()

    def add_parsed_task(self, p: ParsedTask, open_after: bool = False) -> Item:
        meta = {}
        if p.project:
            meta["project"] = self.vault.create_project(p.project) if p.new_project else p.project
        if p.deadline:
            meta["deadline"] = p.deadline
        if p.urgent:
            meta["urgent"] = True
        item = self.vault.create(Kind.TASK, p.title, **meta)
        self.refresh_views()
        self._reset_watches()
        if open_after:
            self.open_item(item, focus=True)
        else:
            where = meta.get("project") or "Inbox"
            self.toast.show_message(
                f"Added “{item.title}” to {where}", "Open", lambda: self.open_item(item)
            )
        return item

    # ================================================================== archive
    def archive_tasks(self, tasks: list[Item], archived: bool, undo: bool = True) -> None:
        changed = [t for t in tasks if self._alive(t) and t.archived != archived]
        for t in changed:
            t.meta["archived"] = True if archived else None
            self.vault.save(t)
        if not changed:
            return
        self.refresh_views()
        what = f"“{changed[0].title}”" if len(changed) == 1 else f"{len(changed)} tasks"
        if undo:
            self.toast.show_message(
                f"{'Archived' if archived else 'Unarchived'} {what}",
                "Undo",
                lambda: self.archive_tasks(changed, not archived, undo=False),
            )

    def _toggle_archive_current(self) -> None:
        if self.current is not None and self.current.kind is Kind.TASK:
            self.archive_tasks([self.current], not self.current.archived)

    # ================================================================== urgent
    def set_urgent(self, task: Item, urgent: bool) -> None:
        if not self._alive(task) or task.urgent == urgent:
            return
        task.meta["urgent"] = True if urgent else None
        self.vault.save(task)
        self.refresh_views()

    def _toggle_urgent_current(self) -> None:
        if self.current is not None and self.current.kind is Kind.TASK:
            self.set_urgent(self.current, not self.current.urgent)

    def archive_project(self, name: str, archived: bool) -> None:
        self.vault.set_project_archived(name, archived)
        self.refresh_views()
        self.toast.show_message(
            f"{'Archived' if archived else 'Unarchived'} project “{name}”",
            "Undo",
            lambda: (self.vault.set_project_archived(name, not archived), self.refresh_views()),
        )

    def move_tasks(self, paths: list[str], project: str, undo: bool = True) -> None:
        """Move tasks or notes to `project` ("" = Inbox / no project), e.g. after a drag
        onto the sidebar."""
        moved: list[tuple[Item, str]] = []
        for raw in paths:
            task = self.vault.items.get(Path(raw).resolve())
            if task is None or task.kind not in (Kind.TASK, Kind.PAGE) or task.project == project:
                continue
            moved.append((task, task.project))
            task.meta["project"] = project or None
            self.vault.save(task)
        if not moved:
            return
        self.refresh_views()
        if self.current is not None:
            self.detail.refresh_fields(self.vault.projects())
        what = f"“{moved[0][0].title}”" if len(moved) == 1 else f"{len(moved)} items"
        if not project and all(t.kind is Kind.PAGE for t, _ in moved):
            where = "no project"
        else:
            where = project or "Inbox"
        if undo:

            def restore():
                for task, old in moved:
                    if self._alive(task):
                        task.meta["project"] = old or None
                        self.vault.save(task)
                self.refresh_views()

            self.toast.show_message(f"Moved {what} to {where}", "Undo", restore)

    def new_in_section(self) -> None:
        section = self.rail.currentRow()
        kind = {TASKS: Kind.TASK, NOTES: Kind.PAGE}.get(section, Kind.DAILY)
        self.new_item(kind)

    def delete_item(self, item: Item, confirm: bool = True) -> None:
        """Move an item to .trash. The detail pane's hold-to-delete button skips `confirm`."""
        if confirm:
            answer = QMessageBox.question(
                self,
                "Move to trash",
                f"Move “{item.title}” to the vault's .trash folder?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        self._dirty.discard(item)
        original = item.path
        was_current = item is self.current
        trashed = self.vault.delete(item)
        self._back = [i for i in self._back if i is not item]
        self._fwd = [i for i in self._fwd if i is not item]
        if item is self.current:
            self.current = None
            self.editor.set_document(None, "")
            self.detail.show_empty()
        self.refresh_views()
        self.toast.show_message(
            f"Moved “{item.title}” to trash",
            "Undo",
            lambda: self.undo_delete(trashed, original, was_current),
        )

    def undo_delete(self, trashed: Path, original: Path, reopen: bool = True) -> Item | None:
        item = self.vault.restore(trashed, original)
        if item is None:
            self.toast.show_message("Could not restore: the file is no longer in .trash")
            return None
        self.refresh_views()
        self._reset_watches()
        if reopen:
            self.open_item(item)
        self.toast.show_message(f"Restored “{item.title}”", ms=3000)
        return item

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
        dirs = [root / d for d in ITEM_DIRS] + [root / PROJECTS_DIR]
        if (root / DAILY_DIR).is_dir():
            dirs += [p for p in (root / DAILY_DIR).iterdir() if p.is_dir()]
        wanted = {str(p) for p in dirs if p.is_dir()} | {str(p) for p in self.vault.items}
        have = set(self.watcher.directories()) | set(self.watcher.files())
        if remove := have - wanted:
            self.watcher.removePaths(list(remove))
        if add := wanted - have:
            self.watcher.addPaths(list(add))

    def _disk_files(self) -> set[Path]:
        out = set()
        for sub in ITEM_DIRS:
            base = self.vault.root / sub
            if base.is_dir():
                out |= {p.resolve() for p in base.rglob("*.md") if self.vault.kind_for_path(p)}
        return out

    def _process_fs_changes(self) -> None:
        on_disk = self._disk_files()
        known = set(self.vault.items)
        before_projects = dict(self.vault.project_files)
        self.vault.scan_projects()
        changed = self.vault.project_files != before_projects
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
                self.toast.show_message(f"“{item.title}” was removed outside the app")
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
        if self.tray.available and self.close_to_tray() and not self._quitting:
            # keep running in the top bar
            event.ignore()
            self._flush_editor(self.hide)
            if not self.settings.value("tray/notified"):
                self.settings.setValue("tray/notified", True)
                self.tray.notify(
                    "Task Tracker is still running",
                    "Find it in the top bar. Use Quit there (or Ctrl+Q) to exit.",
                )
            return
        if not self._close_ready and self.editor.is_ready and self.current is not None:
            event.ignore()

            def done():
                self._close_ready = True
                self.close()

            self._flush_editor(done)
            return
        self.save_dirty()
        self.settings.setValue("window/geometry", self.saveGeometry())
        self.settings.setValue("window/splitter2", self.splitter.saveState())
        self.settings.setValue("window/section", max(0, self.rail.currentRow()))
        scope = self.task_list.scope
        self.settings.setValue("window/scope", "\x00" if scope is None else scope)
        super().closeEvent(event)
        if self.tray.available:
            QTimer.singleShot(0, QApplication.instance().quit)
