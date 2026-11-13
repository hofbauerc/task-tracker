"""Start the editor from the staged tree and check the CodeMirror page comes up."""

import sys
import tempfile

from PySide6.QtCore import QCoreApplication, Qt, QTimer
from PySide6.QtWidgets import QApplication

QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
app = QApplication(["task-tracker"])

from PySide6.QtCore import QSettings  # noqa: E402

from task_tracker.main_window import MainWindow  # noqa: E402
from task_tracker.vault import Kind, Vault  # noqa: E402

tmp = tempfile.mkdtemp()
win = MainWindow(Vault(tmp), QSettings(f"{tmp}/s.ini", QSettings.Format.IniFormat))
win.show()
result = {"ok": False}


def check():
    if not win.editor.is_ready:
        return
    item = win.vault.create(Kind.PAGE, "Smoke")
    win.open_item(item)
    win.editor.page().runJavaScript(
        "typeof window.editorApi.setDocument", 0, lambda r: finish(r == "function")
    )
    timer.stop()


def finish(ok):
    result["ok"] = ok
    print(f"  editor page loaded: {ok}")
    win._close_ready = True
    app.quit()


timer = QTimer(interval=100, timeout=check)
timer.start()
QTimer.singleShot(30000, lambda: (print("  timeout waiting for editor"), app.quit()))
app.exec()
sys.exit(0 if result["ok"] else 1)
