import time
from datetime import date, datetime

import pytest
from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import QMessageBox

from task_tracker import lists
from task_tracker import main_window as mw
from task_tracker.main_window import DAILY, NOTES, TASKS, MainWindow
from task_tracker.vault import Kind, Vault, parse_front_matter

TODAY = date(2026, 11, 13)


def run_js(qtbot, editor, script):
    result = {}
    editor.page().runJavaScript(script, 0, lambda r: result.setdefault("v", r))
    qtbot.waitUntil(lambda: "v" in result, timeout=5000)
    return result["v"]


@pytest.fixture
def window(qtbot, tmp_path, monkeypatch):
    settings = QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)
    vault_dir = tmp_path / "vault"
    vault_dir.mkdir()
    w = MainWindow(Vault(vault_dir), settings)
    w.today = lambda: TODAY
    w.task_list.today_fn = lambda: TODAY
    qtbot.addWidget(w)
    w.show()
    w.activateWindow()
    qtbot.waitActive(w)
    qtbot.waitUntil(lambda: w.editor.is_ready, timeout=20000)
    monkeypatch.setattr(
        QMessageBox, "question", staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes)
    )
    yield w
    w._close_ready = True


def test_vault_structure_created(window):
    for d in ("tasks", "daily", "notes", "attachments"):
        assert (window.vault.root / d).is_dir()


def test_new_task_title_rename_and_body_save(qtbot, window):
    item = window.new_item(Kind.TASK)
    assert window.rail.currentRow() == TASKS
    assert window.detail.title.hasFocus()
    assert item.path.name == "new-task.md"

    qtbot.keyClicks(window.detail.title, "Fix calibration export")
    window.detail.title.editingFinished.emit()
    qtbot.waitUntil(lambda: item.path.name == "fix-calibration-export.md", timeout=3000)
    assert window.task_list.visible_titles() == ["Fix calibration export"]

    run_js(qtbot, window.editor, "window.editorApi.replaceText('## 2026-11-13\\nhello', 99); 1")
    qtbot.waitUntil(lambda: "hello" in item.path.read_text(), timeout=4000)


def test_status_and_deadline_save_immediately(qtbot, window):
    item = window.new_item(Kind.TASK, "Write report")
    window.detail.deadline.set_date(date(2026, 11, 12), emit=True)
    meta, _ = parse_front_matter(item.path.read_text())
    assert meta["deadline"] == date(2026, 11, 12)
    assert window.rail.badge(TASKS) == 1  # overdue

    window.detail.status.setCurrentIndex(3)
    window.detail.status.activated.emit(3)
    meta, _ = parse_front_matter(item.path.read_text())
    assert meta["status"] == "done" and "completed" in meta
    assert window.rail.badge(TASKS) == 0


def test_add_update_inserts_today_heading(qtbot, window):
    item = window.new_item(Kind.TASK, "T")
    item.body = "## 2026-11-10\nold\n"
    window.vault.save(item)
    window.current = None
    window.open_item(item)
    window.add_update()
    qtbot.waitUntil(lambda: "## 2026-11-13" in item.body, timeout=4000)
    assert item.body.startswith("## 2026-11-10\nold\n\n## 2026-11-13\n")


def test_wikilinks_backlinks_and_follow(qtbot, window):
    task = window.new_item(Kind.TASK, "Fix export")
    note = window.new_item(Kind.DAILY, "Standup")
    assert window.rail.currentRow() == DAILY
    run_js(
        qtbot, window.editor, "window.editorApi.replaceText('Discussed [[Fix export]] today', 0); 1"
    )
    qtbot.waitUntil(lambda: "[[Fix export]]" in note.body, timeout=3000)
    window.save_dirty()

    window.editor.linkActivated.emit("fix export")
    assert window.current is task
    assert window.detail.backlinks.count() == 1
    assert "Standup" in window.detail.backlinks.item(0).text()

    window.go_back()
    assert window.current is note
    window.go_forward()
    assert window.current is task


def test_title_rename_updates_links(qtbot, window):
    task = window.new_item(Kind.TASK, "Old name")
    note = window.new_item(Kind.PAGE, "Page")
    note.body = "see [[Old name]]\n"
    window.vault.save(note)
    window.open_item(task)
    window.detail.title.setFocus()
    window.detail.title.selectAll()
    qtbot.keyClicks(window.detail.title, "New name")
    window.detail.title.editingFinished.emit()
    assert note.body == "see [[New name]]\n"
    assert "[[New name]]" in note.path.read_text()


def test_delete_moves_to_trash(qtbot, window):
    item = window.new_item(Kind.PAGE, "Scratch")
    window.delete_item(item)
    assert window.current is None
    assert (window.vault.root / ".trash/notes/scratch.md").exists()
    assert window.notes_list.list.count() == 0


def test_external_file_is_picked_up(qtbot, window):
    path = window.vault.root / "notes" / "external.md"
    path.write_text("---\ntitle: From outside\n---\nhi\n")
    qtbot.waitUntil(lambda: window.vault.resolve("From outside") is not None, timeout=5000)
    assert window.notes_list.list.count() == 1


def test_external_edit_reloads_open_item(qtbot, window):
    item = window.new_item(Kind.PAGE, "Live")
    window.editor.focus_editor()
    item.path.write_text("---\ntitle: Live\n---\nchanged outside\n")
    qtbot.waitUntil(lambda: item.body == "changed outside\n", timeout=5000)
    qtbot.waitUntil(
        lambda: run_js(qtbot, window.editor, "window.editorApi.getText()") == "changed outside\n",
        timeout=5000,
    )


def test_daily_list_groups_by_day(qtbot, window):
    v = window.vault
    v.create(Kind.DAILY, "Standup", now=datetime(2026, 11, 13, 9, 0))
    v.create(Kind.DAILY, "Sync", now=datetime(2026, 11, 13, 14, 0))
    v.create(Kind.DAILY, "Ideas", now=datetime(2026, 11, 12, 10, 0))
    window.refresh_views()
    tree = window.daily_list.tree
    assert tree.topLevelItem(0).text(0) == "Fri 2026-11-13"
    assert [tree.topLevelItem(0).child(i).text(0) for i in range(2)] == [
        "09:00   Standup",
        "14:00   Sync",
    ]


def test_search_opens_hit(qtbot, window):
    item = window.new_item(Kind.PAGE, "Commands")
    item.body = "line one\nuse rsync -avz for copies\n"
    window.vault.save(item)
    window.current = None
    window.set_section(mw.SEARCH)
    window.search_view.query.setText("rsync")
    window.search_view.run()
    assert window.search_view.results.count() == 1
    window.search_view._open(window.search_view.results.item(0))
    assert window.current is item
    assert window.rail.currentRow() == mw.SEARCH


def test_shortcut_works_while_editor_focused(qtbot, window):
    window.new_item(Kind.PAGE, "Focus test")
    window.editor.focus_editor()
    qtbot.wait(200)
    focus = window.focusWidget() or window
    qtbot.keyClick(focus, Qt.Key.Key_T, Qt.KeyboardModifier.ControlModifier)
    assert window.current.kind is Kind.TASK
    assert window.rail.currentRow() == TASKS


def test_notes_pinned_first(qtbot, window):
    a = window.new_item(Kind.PAGE, "Alpha")
    window.new_item(Kind.PAGE, "Beta")
    a.meta["pinned"] = True
    window.vault.save(a)
    window.refresh_views()
    assert window.notes_list.list.item(0).text() == "Alpha"
    assert window.rail.currentRow() == NOTES


def test_ctrl_v_screenshot_end_to_end(qtbot, window):
    from PySide6.QtGui import QColor, QGuiApplication, QImage

    note = window.new_item(Kind.DAILY, "Paste test")
    window.editor.focus_editor()
    qtbot.wait(300)
    img = QImage(30, 20, QImage.Format.Format_RGB32)
    img.fill(QColor("green"))
    QGuiApplication.clipboard().setImage(img)
    target = window.focusWidget()
    assert target is not None and window.editor.isAncestorOf(target)
    qtbot.keyClick(target, Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier)
    qtbot.waitUntil(lambda: "![](../../attachments/" in note.body, timeout=5000)
    rel = note.body.strip()[4:-1]
    assert (note.path.parent / rel).resolve().is_file()
    qtbot.waitUntil(
        lambda: (
            run_js(
                qtbot,
                window.editor,
                "(() => { const i = document.querySelector('.cm-images img');"
                " return i && i.complete && i.naturalWidth; })()",
            )
            == 30
        ),
        timeout=5000,
    )


def test_theme_toggle(qtbot, window):
    from task_tracker import theme

    window.set_theme_mode("light")
    assert not theme.current().dark
    window.toggle_theme()
    assert theme.current().dark
    assert window.settings.value("theme") == "dark"
    assert window.rail.theme_button.text() == "Light mode"
    qtbot.waitUntil(
        lambda: run_js(qtbot, window.editor, "document.documentElement.dataset.theme") == "dark",
        timeout=3000,
    )
    bg = run_js(
        qtbot,
        window.editor,
        "getComputedStyle(document.documentElement).getPropertyValue('--base').trim()",
    )
    assert bg == theme.DARK.base
    window.toggle_theme()
    assert not theme.current().dark


# ------------------------------------------------------------------ projects


def test_projects_in_sidebar_and_scoped_new_task(qtbot, window, monkeypatch):
    from PySide6.QtWidgets import QInputDialog

    monkeypatch.setattr(
        QInputDialog, "getText", staticmethod(lambda *a, **k: ("Calibration", True))
    )
    window.new_project()
    assert window.rail.project_names() == ["Calibration"]
    assert window.task_list.scope == "Calibration"
    assert window.task_list.header.title_label.text() == "Calibration"

    task = window.new_item(Kind.TASK, "Check intrinsics")
    assert task.project == "Calibration"
    assert window.task_list.visible_titles() == ["Check intrinsics"]

    window.rail.select(TASKS, "")  # Inbox
    assert window.task_list.scope == ""
    assert window.task_list.visible_titles() == []
    inbox_task = window.new_item(Kind.TASK, "Loose end")
    assert inbox_task.project == ""

    window.rail.select(TASKS, None)
    assert sorted(window.task_list.visible_titles()) == ["Check intrinsics", "Loose end"]


def test_opening_task_switches_to_its_project(qtbot, window):
    window.vault.create_project("SLAM")
    t = window.vault.create(Kind.TASK, "Plan eval", project="SLAM")
    window.refresh_views()
    window.rail.select(TASKS, "")  # looking at Inbox
    window.open_item(t)
    assert window.task_list.scope == "SLAM"
    assert window.rail.current() == (TASKS, "SLAM")


def test_notes_in_project_view(qtbot, window):
    window.vault.create_project("Calibration")
    task = window.vault.create(Kind.TASK, "Check intrinsics", project="Calibration")
    note = window.vault.create(Kind.PAGE, "Sensor specs", project="Calibration")
    window.vault.create(Kind.PAGE, "Elsewhere")
    window.refresh_views()

    window.rail.select(TASKS, "Calibration")
    tree = window.task_list.tree
    assert tree.topLevelItem(0).text(0) == lists.NOTES_GROUP
    assert window.task_list.visible_titles() == ["Sensor specs", "Check intrinsics"]
    assert window.task_list.new_note_action.isVisible()

    # opening the note keeps the project view and shows the project chip
    window.open_item(note)
    assert window.rail.current() == (TASKS, "Calibration")
    assert window.task_list.tree.selectedItems()[0].data(0, lists.ITEM_ROLE) is note
    assert not window.detail.project.isHidden()
    assert window.detail.project.currentText() == "Calibration"

    # a new note from the project view lands in the project and stays in view
    created = window.new_item(Kind.PAGE, "Meeting log")
    assert created.project == "Calibration"
    assert "project: Calibration" in created.path.read_text()
    assert window.rail.current() == (TASKS, "Calibration")
    assert "Meeting log" in window.task_list.visible_titles()

    # All tasks and Inbox show no notes group
    window.rail.select(TASKS, None)
    assert window.task_list.visible_titles() == ["Check intrinsics"]
    assert not window.task_list.new_note_action.isVisible()
    window.rail.select(TASKS, "")
    assert window.task_list.visible_titles() == []

    # a note created from the Notes section has no project
    window.set_section(NOTES)
    loose = window.new_item(Kind.PAGE, "Scratch")
    assert loose.project == ""

    # changing a note's project via the chip moves it out of the project view
    window.open_item(note)
    window.detail.project.setCurrentText("")
    assert note.project == ""
    assert "project:" not in note.path.read_text()
    window.rail.select(TASKS, "Calibration")
    assert "Sensor specs" not in window.task_list.visible_titles()
    assert task.project == "Calibration"


def test_drag_note_onto_project(qtbot, window):
    window.vault.create_project("Calibration")
    note = window.vault.create(Kind.PAGE, "Sensor specs")
    window.refresh_views()
    window.move_tasks([str(note.path)], "Calibration", undo=False)
    assert note.project == "Calibration"
    window.move_tasks([str(note.path)], "")
    assert note.project == ""
    assert "no project" in window.toast.label.text()


def test_rename_and_delete_project(qtbot, window, monkeypatch):
    from PySide6.QtWidgets import QInputDialog

    window.vault.create_project("Calib")
    t = window.vault.create(Kind.TASK, "A", project="Calib")
    window.refresh_views()
    window.rail.select(TASKS, "Calib")
    monkeypatch.setattr(
        QInputDialog, "getText", staticmethod(lambda *a, **k: ("Calibration", True))
    )
    window.rename_project("Calib")
    assert t.project == "Calibration"
    assert window.rail.project_names() == ["Calibration"]
    assert window.task_list.scope == "Calibration"

    window.delete_project("Calibration")  # QMessageBox.question patched to Yes
    assert t.project == ""
    assert window.rail.project_names() == []
    assert window.task_list.scope is None


def test_project_badges(qtbot, window):
    window.vault.create_project("P")
    window.vault.create(Kind.TASK, "late", project="P", deadline=date(2026, 11, 1))
    window.vault.create(Kind.TASK, "open", project="P")
    window.refresh_views()
    button = window.rail._project_buttons["P"]
    assert (button.badge, button.badge_danger) == (1, True)  # overdue wins


# ------------------------------------------------------------------ hold to delete


def test_hold_to_delete(qtbot, window, monkeypatch):
    from task_tracker.detail import HoldToDeleteButton

    monkeypatch.setattr(HoldToDeleteButton, "HOLD_MS", 300)
    asked = []
    monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *a, **k: asked.append(1)))
    item = window.new_item(Kind.PAGE, "Hold me")
    btn = window.detail.delete_btn

    # short press: released early -> nothing deleted, ring rewinds
    qtbot.mousePress(btn, Qt.MouseButton.LeftButton)
    qtbot.wait(100)
    qtbot.mouseRelease(btn, Qt.MouseButton.LeftButton)
    qtbot.waitUntil(lambda: btn.progress == 0.0, timeout=2000)
    assert item.path.exists()

    # partial hold, release, re-press while the ring rewinds: the hold must start over
    monkeypatch.setattr(HoldToDeleteButton, "HOLD_MS", 5000)
    qtbot.mousePress(btn, Qt.MouseButton.LeftButton)
    qtbot.waitUntil(lambda: btn.progress >= 0.05, timeout=4000)
    qtbot.mouseRelease(btn, Qt.MouseButton.LeftButton)
    assert btn.progress > 0
    qtbot.mousePress(btn, Qt.MouseButton.LeftButton)
    assert btn.progress == 0.0
    qtbot.wait(100)
    assert item.path.exists() and 0 < btn.progress < 0.5
    qtbot.mouseRelease(btn, Qt.MouseButton.LeftButton)
    monkeypatch.setattr(HoldToDeleteButton, "HOLD_MS", 300)
    qtbot.waitUntil(lambda: btn.progress == 0.0, timeout=2000)
    assert item.path.exists()

    # full hold -> moved to trash after the whole hold time, no dialog
    start = time.monotonic()
    qtbot.mousePress(btn, Qt.MouseButton.LeftButton)
    qtbot.waitUntil(lambda: not item.path.exists(), timeout=3000)
    assert time.monotonic() - start >= 0.25
    qtbot.mouseRelease(btn, Qt.MouseButton.LeftButton)
    assert (window.vault.root / ".trash/notes/hold-me.md").exists()
    assert window.current is None
    assert asked == []


def test_undo_delete(qtbot, window):
    item = window.new_item(Kind.TASK, "Oops")
    item.body = "keep me\n"
    window.vault.save(item)
    window.delete_item(item, confirm=False)
    assert window.toast.isVisible() and window.toast.action.text() == "Undo"
    assert not (window.vault.root / "tasks/oops.md").exists()
    window.toast.action.click()
    restored = window.vault.resolve("Oops")
    assert restored is not None and restored.body == "keep me\n"
    assert (window.vault.root / "tasks/oops.md").exists()
    assert window.current is restored


def test_drag_task_onto_project(qtbot, window):
    from PySide6.QtCore import QMimeData, QPointF
    from PySide6.QtGui import QDropEvent

    from task_tracker.lists import TASK_MIME

    window.vault.create_project("Calibration")
    task = window.vault.create(Kind.TASK, "Loose")
    window.refresh_views()
    tree = window.task_list.tree
    row = tree.topLevelItem(0).child(0)
    mime = tree.mimeData([row])
    assert mime.hasFormat(TASK_MIME)

    target = window.rail._project_buttons["Calibration"]
    drop = QDropEvent(
        QPointF(5, 5),
        Qt.DropAction.MoveAction,
        mime,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    target.dropEvent(drop)
    assert task.project == "Calibration"
    assert "project: Calibration" in task.path.read_text()
    window.toast.action.click()  # undo
    assert task.project == ""
    # dropping on Inbox clears the project
    window.move_tasks([str(task.path)], "Calibration", undo=False)
    empty = QMimeData()
    empty.setData(TASK_MIME, str(task.path).encode())
    window.rail.inbox_button.dropEvent(
        QDropEvent(
            QPointF(5, 5),
            Qt.DropAction.MoveAction,
            empty,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
    )
    assert task.project == ""


def test_quick_add_creates_task(qtbot, window):
    from task_tracker.quickadd import QuickAddDialog

    window.vault.create_project("Calibration")
    window.refresh_views()
    dlg = QuickAddDialog(window.vault.projects(), TODAY, None, window)
    dlg.submitted.connect(window.add_parsed_task)
    qtbot.keyClicks(dlg.input, "Order mount #calibration !20.11.")
    assert "Calibration" in dlg.preview.text() and "2026-11-20" in dlg.preview.text()
    qtbot.keyClick(dlg.input, Qt.Key.Key_Return)
    task = window.vault.resolve("Order mount")
    assert task.project == "Calibration" and task.deadline == date(2026, 11, 20)
    assert dlg.input.text() == ""  # stays open for the next one
    qtbot.keyClicks(dlg.input, "Thesis outline #Thesis")
    qtbot.keyClick(dlg.input, Qt.Key.Key_Return, Qt.KeyboardModifier.ControlModifier)
    t2 = window.vault.resolve("Thesis outline")
    assert t2.project == "Thesis" and "Thesis" in window.vault.project_files
    assert window.current is t2


def test_daily_from_template(qtbot, window):
    standup = next(t for t in window.vault.templates() if t.title == "Standup")
    note = window.new_daily(standup)
    assert note.kind is Kind.DAILY and note.title == "Standup"
    assert note.body.startswith("## Yesterday\n- \n\n## Today")
    assert "{{" not in note.body
    # default template drives Ctrl+Shift+D / "+"
    window._on_default_template(standup, True)
    second = window.new_item(Kind.DAILY)
    assert second.title.startswith("Standup") and "## Blockers" in second.body
    window._on_default_template(standup, False)
    blank = window.new_item(Kind.DAILY)
    assert blank.body == ""
    labels = [a.text() for a in window.daily_list.template_menu.actions() if a.text()]
    assert labels[:3] == ["Blank note   (default)", "Meeting", "Standup"]


# ------------------------------------------------------------------ archive


def test_archive_task_and_done_tasks(qtbot, window):
    a = window.vault.create(Kind.TASK, "Finished", status="done", completed=TODAY)
    b = window.vault.create(Kind.TASK, "Also done", status="done", completed=TODAY)
    c = window.vault.create(Kind.TASK, "Open one", deadline=date(2026, 11, 1))
    window.refresh_views()
    assert window.rail.badge(TASKS) == 1
    window.task_list.archive_done_action.trigger()
    assert a.archived and b.archived and "archived: true" in a.path.read_text()
    groups = [
        window.task_list.tree.topLevelItem(i).data(0, lists.GROUP_ROLE)
        for i in range(window.task_list.tree.topLevelItemCount())
    ]
    assert groups[-1] == "Archived" and "Done" not in groups

    window.open_item(c)
    window.detail.archive_btn.click()
    assert c.archived and window.rail.badge(TASKS) == 0  # archived tasks don't count
    assert "ARCHIVED" in window.detail.kind_label.text()
    window.toast.action.click()  # undo
    assert not c.archived and window.rail.badge(TASKS) == 1


def test_mark_task_urgent(qtbot, window):
    window.vault.create(Kind.TASK, "Due today", deadline=TODAY)
    t = window.vault.create(Kind.TASK, "Someday")
    window.refresh_views()
    assert window.task_list.visible_titles() == ["Due today", "Someday"]

    window.open_item(t)
    assert window.detail.urgent_btn.isVisible() and not window.detail.urgent_btn.isChecked()
    window.detail.urgent_btn.click()
    assert t.urgent and "urgent: true" in t.path.read_text()
    assert "URGENT" in window.detail.kind_label.text()
    tree = window.task_list.tree
    assert tree.topLevelItem(0).data(0, lists.GROUP_ROLE) == "Urgent"
    assert window.task_list.visible_titles() == ["Someday", "Due today"]

    window._toggle_urgent_current()  # Ctrl+Shift+U
    assert not t.urgent and "urgent" not in t.path.read_text()
    assert not window.detail.urgent_btn.isChecked()
    assert window.task_list.visible_titles() == ["Due today", "Someday"]


def test_archive_project(qtbot, window):
    window.vault.create_project("Old")
    t = window.vault.create(Kind.TASK, "legacy", project="Old")
    window.refresh_views()
    window.archive_project("Old", True)
    assert window.vault.is_project_archived("Old")
    assert window.rail.archived_toggle.isVisible() or window.rail.archived_toggle.text()
    assert "legacy" not in window.task_list.visible_titles()  # hidden from All tasks
    window.rail.select(TASKS, "Old")
    assert window.task_list.visible_titles() == ["legacy"]
    assert "(archived)" in window.task_list.header.title_label.text()
    assert t.project == "Old"
    window.archive_project("Old", False)
    assert not window.vault.is_project_archived("Old")


# ------------------------------------------------------------------ tray


def test_tray_menu_lists_due_tasks(qtbot, window):
    window.vault.create(Kind.TASK, "Late report", deadline=date(2026, 11, 10))
    window.vault.create(Kind.TASK, "Review MR", deadline=TODAY, project="Admin")
    window.vault.create(Kind.TASK, "Plan week", deadline=date(2026, 11, 15))
    window.vault.create(Kind.TASK, "Someday")
    window.vault.create(Kind.TASK, "Old", deadline=date(2026, 11, 1), archived=True)
    window.refresh_views()
    tray = window.tray
    assert tray.summary == "1 overdue · 1 due today"
    texts = [a.text() for a in tray.menu.actions()]
    assert texts[0] == "1 overdue · 1 due today"
    assert any(t.startswith("Late report") for t in texts)
    assert "Review MR   · Admin" in texts
    assert any(t.startswith("Plan week") for t in texts)
    assert not any("Someday" in t or t.startswith("Old") for t in texts)
    assert texts[-4:] == ["Quick add task…", "Open Task Tracker", "", "Quit Task Tracker"]
    # clicking a task opens it
    action = next(a for a in tray.menu.actions() if a.text().startswith("Late report"))
    action.trigger()
    assert window.current.title == "Late report"


def test_tray_menu_lists_urgent_first(qtbot, window):
    window.vault.create(Kind.TASK, "Late report", deadline=date(2026, 11, 10))
    window.vault.create(Kind.TASK, "Fire", urgent=True, deadline=date(2026, 11, 10))
    window.vault.create(Kind.TASK, "Hotfix", urgent=True)
    window.refresh_views()
    tray = window.tray
    assert tray.summary == "2 urgent · 2 overdue"
    texts = [a.text() for a in tray.menu.actions()]
    assert texts[1:4] == ["Urgent", "Fire   Tue 11-10", "Hotfix"]
    assert sum(t.startswith("Fire") for t in texts) == 1  # not repeated under Overdue


def test_badge_icon():
    from task_tracker.tray import badge_icon

    assert not badge_icon(0).isNull() and not badge_icon(3).isNull()
